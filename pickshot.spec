# PyInstaller spec — build with:  python -m PyInstaller pickshot.spec --noconfirm
a = Analysis(
    ["main.py"],
    pathex=["."],
    datas=[("pickshot/models", "pickshot/models"), ("pickshot/assets", "pickshot/assets")],
    hiddenimports=[],
    excludes=["tkinter", "matplotlib", "scipy", "pandas", "torch", "IPython",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick",
              "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtCharts", "PySide6.QtDataVisualization",
              "PySide6.QtPdf", "PySide6.QtSql", "PySide6.QtNetwork", "PySide6.QtOpenGL"],
    noarchive=False,
)
# drop pieces we never use: video codecs (OpenCV) and the software OpenGL fallback (Qt)
a.binaries = [b for b in a.binaries
              if "opencv_videoio_ffmpeg" not in b[0] and "opengl32sw" not in b[0]
              and not any(m in b[0] for m in ("Qt6Quick", "Qt6Qml", "Qt6Pdf", "Qt6Network", "Qt6OpenGL", "Qt6VirtualKeyboard"))]
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="PickShot",
    icon="pickshot/assets/pickshot.ico",
    console=False,
    upx=False,
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="PickShot", upx=False)
