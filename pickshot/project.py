"""A 'project' = one photo folder: cached analysis, thumbnails and the user's decisions.

Everything is stored under %LOCALAPPDATA%\\PickShot\\projects\\<hash>, never in the photo folder.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile

from .analyzer import IMAGE_EXTS
from .scoring import group_bursts, natural_key, score_batch

APPROVED, REJECTED, NONE = "approved", "rejected", ""


def app_data_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "PickShot")
    os.makedirs(d, exist_ok=True)
    return d


def _atomic_write_json(path: str, data) -> None:
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


class Project:
    def __init__(self, folder: str):
        self.folder = os.path.normpath(os.path.abspath(folder))
        key = hashlib.sha1(self.folder.lower().encode("utf-8")).hexdigest()[:16]
        self.dir = os.path.join(app_data_dir(), "projects", key)
        self.thumb_dir = os.path.join(self.dir, "thumbs")
        os.makedirs(self.thumb_dir, exist_ok=True)
        self._analysis_path = os.path.join(self.dir, "analysis.json")
        self._decisions_path = os.path.join(self.dir, "decisions.json")

        self.files: list[str] = sorted(
            (f for f in os.listdir(self.folder)
             if os.path.splitext(f)[1].lower() in IMAGE_EXTS and os.path.isfile(os.path.join(self.folder, f))),
            key=natural_key,
        )
        self.records: dict[str, dict] = {}
        self.decisions: dict[str, dict] = {}   # file -> {"status", "stars", "manual"}
        self._load()

    # ---------- persistence ----------
    def _load(self) -> None:
        try:
            with open(self._analysis_path, encoding="utf-8") as f:
                cached = {r["file"]: r for r in json.load(f).get("records", [])}
        except (OSError, ValueError):
            cached = {}
        for name in self.files:
            r = cached.get(name)
            if r and "error" not in r:
                st = os.stat(self.path(name))
                if r.get("mtime") == st.st_mtime and r.get("size") == st.st_size and os.path.exists(self.thumb(name)):
                    self.records[name] = r
        try:
            with open(self._decisions_path, encoding="utf-8") as f:
                self.decisions = json.load(f)
        except (OSError, ValueError):
            self.decisions = {}
        self.decisions = {k: v for k, v in self.decisions.items() if k in set(self.files)}
        if self.records:
            self.rescore()

    def save_analysis(self) -> None:
        _atomic_write_json(self._analysis_path, {"folder": self.folder, "records": list(self.records.values())})

    def save_decisions(self) -> None:
        _atomic_write_json(self._decisions_path, self.decisions)

    # ---------- paths ----------
    def path(self, name: str) -> str:
        return os.path.join(self.folder, name)

    def thumb(self, name: str) -> str:
        return os.path.join(self.thumb_dir, os.path.splitext(name)[0] + ".jpg")

    # ---------- analysis ----------
    def pending(self) -> list[str]:
        return [f for f in self.files if f not in self.records]

    def add_record(self, rec: dict) -> None:
        self.records[rec["file"]] = rec

    def rescore(self) -> None:
        recs = list(self.records.values())
        score_batch(recs)
        group_bursts(recs)

    @property
    def analysed(self) -> bool:
        return bool(self.files) and not self.pending()

    # ---------- decisions ----------
    def status(self, name: str) -> str:
        return self.decisions.get(name, {}).get("status", NONE)

    def stars(self, name: str) -> int:
        return int(self.decisions.get(name, {}).get("stars", 0))

    def is_manual(self, name: str) -> bool:
        return bool(self.decisions.get(name, {}).get("manual"))

    def set_status(self, name: str, status: str, manual: bool = True) -> None:
        d = self.decisions.setdefault(name, {})
        d["status"] = status
        d["manual"] = manual and status != NONE
        if not status and not d.get("stars"):
            self.decisions.pop(name, None)

    def set_stars(self, name: str, stars: int) -> None:
        d = self.decisions.setdefault(name, {})
        d["stars"] = stars
        if not stars and not d.get("status"):
            self.decisions.pop(name, None)

    def apply_auto(self, approved: set[str]) -> None:
        for name in self.files:
            if self.is_manual(name):
                continue
            self.set_status(name, APPROVED if name in approved else REJECTED, manual=False)
        self.save_decisions()

    def clear_auto(self) -> None:
        for name in list(self.decisions):
            if not self.is_manual(name):
                self.set_status(name, NONE, manual=False)
        self.save_decisions()

    def counts(self) -> dict[str, int]:
        c = {APPROVED: 0, REJECTED: 0, NONE: 0}
        for f in self.files:
            c[self.status(f)] += 1
        return c

    def export(self, names: list[str], dest: str, progress=None) -> int:
        os.makedirs(dest, exist_ok=True)
        n = 0
        for i, name in enumerate(names):
            target = os.path.join(dest, name)
            if os.path.abspath(target) != os.path.abspath(self.path(name)):
                shutil.copy2(self.path(name), target)
                n += 1
            if progress:
                progress(i + 1, len(names))
        return n
