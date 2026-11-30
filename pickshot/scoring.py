"""Batch-level scoring, burst grouping and automatic culling.

Raw measurements from analyzer.py are only meaningful relative to the rest of the shoot
(sharpness depends on lens, ISO, resolution...), so scores are computed per batch.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np

WEIGHTS = {
    "sharp": 0.40,     # subject in focus
    "exposure": 0.20,  # brightness / clipping
    "subject": 0.20,   # a person, reasonably big in frame
    "eyes": 0.05,      # eyes look open (weak signal: sunglasses confuse it)
    "tone": 0.15,      # contrast / colour
}

LABELS = {
    "sharp": "Foco",
    "exposure": "Exposição",
    "subject": "Pessoa / enquadramento",
    "eyes": "Olhos",
    "tone": "Contraste e cor",
}

FLAG_TEXT = {
    "blur": "Desfocada",
    "dark": "Escura",
    "bright": "Estourada",
    "eyes": "Olhos possivelmente fechados",
    "noface": "Sem pessoa detectada",
    "error": "Erro ao ler arquivo",
}


def natural_key(name: str):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", name)]


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _pct_rank(values: np.ndarray) -> np.ndarray:
    if len(values) <= 1:
        return np.ones(len(values))
    return values.argsort().argsort() / (len(values) - 1)


def score_batch(records: list[dict]) -> None:
    """Adds 'score' (0-100), 'parts' (0-1 each) and 'flags' to every record, in place."""
    ok = [r for r in records if "error" not in r]
    for r in records:
        if "error" in r:
            r.update(score=0.0, parts={}, flags=["error"])
    if not ok:
        return

    def subject_sharp(r):
        f = r["faces"][0] if r["faces"] else None
        # a reasonably sized face is the best focus probe; otherwise sharpest zones
        if f and f["px"] >= 40:
            return max(f["sharp"], 0.5 * r["sharp_peak"])
        return r["sharp_peak"]

    ss = np.array([math.log1p(subject_sharp(r)) for r in ok])
    sharp_rank = _pct_rank(ss)
    median = float(np.median(ss))

    for r, srank, s in zip(ok, sharp_rank, ss):
        flags = []
        # Focus: blend of rank in batch and distance from median (log scale)
        sharp = _clamp(0.6 * srank + 0.4 * _clamp(0.5 + (s - median) / 2.0))
        if s < median - 1.4:
            flags.append("blur")

        mean, hi, lo = r["mean"], r["clip_hi"], r["clip_lo"]
        exposure = 1.0 - _clamp(abs(mean - 0.42) / 0.38)
        exposure -= _clamp((hi - 0.01) * 8) * 0.6 + _clamp((lo - 0.08) * 3) * 0.4
        exposure = _clamp(exposure)
        if mean < 0.16 or lo > 0.35:
            flags.append("dark")
        if mean > 0.75 or hi > 0.08:
            flags.append("bright")

        faces = r["faces"]
        if faces:
            f = faces[0]
            size = _clamp(f["box"][2] / 0.10)   # face width ~10% of frame = great
            cx = f["box"][0] + f["box"][2] / 2
            centred = 1.0 - _clamp(abs(cx - 0.5) / 0.5) * 0.4
            subject = _clamp(0.35 + 0.65 * size) * centred
        else:
            subject = 0.25
            flags.append("noface")

        eyes = 0.7  # unknown -> neutral
        if faces and faces[0]["eyes"] is not None:
            e = faces[0]["eyes"]
            eyes = _clamp((e - 0.12) / 0.30)
            if e < 0.10 and faces[0]["px"] >= 100:
                flags.append("eyes")

        tone = _clamp(0.6 * _clamp((r["contrast"] - 0.12) / 0.14) + 0.4 * _clamp((r["colorful"] - 0.06) / 0.14))

        parts = {"sharp": sharp, "exposure": exposure, "subject": subject, "eyes": eyes, "tone": tone}
        score = 100.0 * sum(WEIGHTS[k] * v for k, v in parts.items())
        if "blur" in flags:
            score *= 0.75
        r["parts"] = {k: round(v, 3) for k, v in parts.items()}
        r["score"] = round(float(score), 1)
        r["flags"] = flags


def group_bursts(records: list[dict], max_gap_s: float = 2.5, max_ham: int = 16) -> None:
    """Assigns 'group' ids to consecutive near-identical frames and marks the best one."""
    seq = sorted(records, key=lambda r: (r.get("time") or 0.0, natural_key(r["file"])))
    gid = 0
    prev = None
    for r in seq:
        if "error" in r:
            gid += 1
            r["group"] = gid
            prev = None
            continue
        same = False
        if prev is not None:
            ham = _hamming(int(r["dhash"]), int(prev["dhash"]))
            t1, t0 = r.get("time"), prev.get("time")
            if t1 and t0:
                same = (t1 - t0) <= max_gap_s and ham <= max_ham
            else:
                same = ham <= max_ham - 6
        if not same:
            gid += 1
        r["group"] = gid
        prev = r

    by_group: dict[int, list[dict]] = {}
    for r in records:
        by_group.setdefault(r["group"], []).append(r)
    for members in by_group.values():
        members.sort(key=lambda r: r.get("score", 0), reverse=True)
        for k, r in enumerate(members):
            r["group_rank"] = k + 1
            r["group_size"] = len(members)


@dataclass
class AutoSelectOptions:
    mode: str = "count"          # "count" | "percent" | "score"
    count: int = 400
    percent: float = 50.0
    min_score: float = 60.0
    max_per_group: int = 2
    skip_flags: set[str] = field(default_factory=lambda: {"blur", "error"})


def auto_select(records: list[dict], opt: AutoSelectOptions, locked: set[str]) -> set[str]:
    """Returns the set of filenames to approve. Files in `locked` (manual decisions) are not
    considered here; the caller keeps their status."""
    pool = [r for r in records if r["file"] not in locked and "error" not in r]
    pool.sort(key=lambda r: r.get("score", 0), reverse=True)

    if opt.mode == "percent":
        target = round(len(records) * opt.percent / 100.0)
    elif opt.mode == "score":
        target = len(pool)
    else:
        target = opt.count

    chosen: set[str] = set()
    per_group: dict[int, int] = {}
    for r in pool:
        if len(chosen) >= target:
            break
        if opt.mode == "score" and r["score"] < opt.min_score:
            break
        if set(r.get("flags", [])) & opt.skip_flags:
            continue
        g = r["group"]
        if opt.max_per_group and per_group.get(g, 0) >= opt.max_per_group:
            continue
        chosen.add(r["file"])
        per_group[g] = per_group.get(g, 0) + 1

    # Not enough after the per-group cap: fill with the next best regardless of group
    if opt.mode != "score" and len(chosen) < target:
        for r in pool:
            if len(chosen) >= target:
                break
            if r["file"] in chosen or set(r.get("flags", [])) & opt.skip_flags:
                continue
            chosen.add(r["file"])
    return chosen
