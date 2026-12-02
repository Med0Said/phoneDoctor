# PyInstaller spec: pyinstaller phonedoctor.spec  ->  dist/PhoneDoctor/
# Put Google's platform-tools in ./platform-tools before building to bundle adb
# (build.ps1 -BundleAdb does that). Without it the app finds adb on the PC or
# offers to download it on first run.
import os
import sys

block_cipher = None
datas = [
    ("phonedoctor/helper_web", "phonedoctor/helper_web"),
    ("phonedoctor/report/templates", "phonedoctor/report/templates"),
    ("phonedoctor/core/data", "phonedoctor/core/data"),
    ("assets/phonedoctor.ico", "assets"),
]
if os.path.isdir("platform-tools"):
    datas.append(("platform-tools", "platform-tools"))

a = Analysis(
    ["run.py"],
    pathex=["."],
    datas=datas,
    hiddenimports=["PySide6.QtWebEngineCore", "PySide6.QtSvg", "PySide6.QtPdf"],
    excludes=["tkinter", "pytest", "PySide6.QtQuick3D", "PySide6.Qt3DCore", "PySide6.QtCharts",
              "PySide6.QtDataVisualization", "PySide6.QtMultimedia", "PySide6.QtBluetooth"],
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="PhoneDoctor",
    icon="assets/phonedoctor.ico",
    version="version_info.txt",
    console=False,          # GUI app; the CLI flags still work (output goes to the log file)
    disable_windowed_traceback=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="PhoneDoctor")

if sys.platform == "darwin":
    app = BUNDLE(coll, name="PhoneDoctor.app", icon=None, bundle_identifier="app.phonedoctor")
