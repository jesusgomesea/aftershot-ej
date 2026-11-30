"""PickShot entry point."""
import multiprocessing
import os
import sys


def create_app():
    from PySide6.QtGui import QColor, QIcon, QPalette
    from PySide6.QtWidgets import QApplication

    from pickshot.analyzer import resource_path

    app = QApplication(sys.argv)
    app.setApplicationName("PickShot")
    app.setOrganizationName("PickShot")
    app.setStyle("Fusion")

    pal = QPalette()
    for role, color in {
        QPalette.Window: "#202124", QPalette.WindowText: "#e6e8eb", QPalette.Base: "#1b1c1f",
        QPalette.AlternateBase: "#26282c", QPalette.Text: "#e6e8eb", QPalette.Button: "#2c2f34",
        QPalette.ButtonText: "#e6e8eb", QPalette.Highlight: "#4f8cff", QPalette.HighlightedText: "#ffffff",
        QPalette.ToolTipBase: "#2c2f34", QPalette.ToolTipText: "#e6e8eb", QPalette.PlaceholderText: "#8a8f98",
    }.items():
        pal.setColor(role, QColor(color))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#6b7078"))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#6b7078"))
    app.setPalette(pal)
    app.setStyleSheet("""
        QToolBar { background:#26282c; border:none; padding:4px; spacing:4px; }
        QToolButton { padding:6px 10px; border-radius:6px; color:#e6e8eb; }
        QToolButton:hover { background:#34373d; }
        QToolButton:disabled { color:#6b7078; }
        QPushButton { padding:6px 12px; border-radius:6px; border:1px solid #3a3d43; }
        QGroupBox { border:1px solid #33363b; border-radius:8px; margin-top:14px; padding-top:6px; }
        QGroupBox::title { subcontrol-origin: margin; left:10px; color:#9aa0a8; }
        QCheckBox::indicator, QRadioButton::indicator { width:14px; height:14px;
            border:1px solid #6b7078; background:#1b1c1f; }
        QCheckBox::indicator { border-radius:3px; }
        QRadioButton::indicator { border-radius:8px; }
        QCheckBox::indicator:checked, QRadioButton::indicator:checked { background:#4f8cff; border-color:#4f8cff; }
    """)

    icon = resource_path("assets", "pickshot.ico")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    return app


def selftest(folder: str, out: str) -> int:
    """Headless check used after packaging: analyse a folder and write a JSON summary."""
    import json
    import time
    from concurrent.futures import ProcessPoolExecutor

    from pickshot.analyzer import analyze_safe
    from pickshot.project import Project
    from pickshot.scoring import AutoSelectOptions, auto_select

    t = time.time()
    p = Project(folder)
    jobs = [(p.path(f), p.thumb(f)) for f in p.pending()]
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as ex:
        for r in ex.map(analyze_safe, jobs):
            p.add_record(r)
    p.rescore()
    chosen = auto_select(list(p.records.values()), AutoSelectOptions(mode="percent", percent=50), set())
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"files": len(p.files), "analysed": len(jobs), "seconds": round(time.time() - t, 1),
                   "errors": [r for r in p.records.values() if "error" in r],
                   "faces": sum(1 for r in p.records.values() if r.get("faces")),
                   "chosen": sorted(chosen)}, f, indent=1)
    return 0


def main() -> int:
    multiprocessing.freeze_support()  # required for the analysis process pool in the frozen .exe
    if len(sys.argv) == 4 and sys.argv[1] == "--selftest":
        return selftest(sys.argv[2], sys.argv[3])
    if sys.platform == "win32":
        import ctypes
        try:  # own taskbar icon instead of python's
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PickShot.PickShot")
        except Exception:
            pass
    app = create_app()
    from pickshot.ui import MainWindow

    w = MainWindow()
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
