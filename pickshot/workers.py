"""Background jobs (analysis, export) driven from Qt threads."""
from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor, as_completed

from PySide6.QtCore import QThread, Signal

from .analyzer import analyze_safe


class AnalysisWorker(QThread):
    progress = Signal(int, int)      # done, total
    record = Signal(dict)
    done = Signal(bool)              # True if finished, False if cancelled

    def __init__(self, jobs: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self.jobs = jobs
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        total = len(self.jobs)
        workers = max(1, (os.cpu_count() or 2) - 1)
        finished = 0
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futures = [ex.submit(analyze_safe, j) for j in self.jobs]
            for fut in as_completed(futures):
                if self._cancel:
                    for f in futures:
                        f.cancel()
                    break
                self.record.emit(fut.result())
                finished += 1
                self.progress.emit(finished, total)
        self.done.emit(not self._cancel)


class ExportWorker(QThread):
    progress = Signal(int, int)
    done = Signal(int, str)          # copied count, error message ("" if ok)

    def __init__(self, project, names: list[str], dest: str, parent=None):
        super().__init__(parent)
        self.project, self.names, self.dest = project, names, dest

    def run(self) -> None:
        try:
            n = self.project.export(self.names, self.dest, lambda i, t: self.progress.emit(i, t))
            self.done.emit(n, "")
        except Exception as e:
            self.done.emit(0, str(e))
