# PyInstaller spec.  Default: one-folder build (fast start-up, recommended).
# Set PIT_ONEFILE=1 for a single-file EXE (slower start: it unpacks ~300 MB to a temp folder on every launch).
import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules
onefile = os.environ.get("PIT_ONEFILE") == "1"
NAME = "PDF_Image_Toolbox_Professional"

EXCLUDES = ["PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DInput", "PySide6.Qt3DLogic", "PySide6.Qt3DAnimation",
            "PySide6.Qt3DExtras", "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs", "PySide6.QtMultimedia",
            "PySide6.QtMultimediaWidgets", "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtSensors", "PySide6.QtSerialPort",
            "PySide6.QtSerialBus", "PySide6.QtRemoteObjects", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner",
            "PySide6.QtHelp", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSpatialAudio", "PySide6.QtTextToSpeech",
            "PySide6.QtLocation", "PySide6.QtScxml", "PySide6.QtStateMachine", "PySide6.QtHttpServer", "PySide6.QtQuick3D",
            "onnxruntime", "pymupdf_layout", "pymupdf4llm", "tkinter", "matplotlib", "scipy", "pandas", "IPython", "pytest"]

a = Analysis(["run_app.py"], pathex=["."], datas=[("app/web", "web")] + collect_data_files("docx") + collect_data_files("pdf2docx"),
             hiddenimports=["PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtPrintSupport", "cv2", "numpy", "pymupdf", "docx", "fontTools"] + collect_submodules("pdf2docx"),
             excludes=EXCLUDES, noarchive=False)

# ---- trim unused Qt parts (keeps QtWebEngine's own dependencies: Quick, Qml, WebChannel, Positioning, Network, OpenGL)
DROP = ("Qt63D", "Qt6Charts", "Qt6DataVisualization", "Qt6Graphs", "Qt6Multimedia", "Qt6Location", "Qt6Pdf", "Qt6Sensors",
        "Qt6Bluetooth", "Qt6Nfc", "Qt6Quick3D", "Qt6SerialPort", "Qt6SerialBus", "Qt6RemoteObjects", "Qt6Sql", "Qt6Test",
        "Qt6Designer", "Qt6Help", "Qt6TextToSpeech", "Qt6Scxml", "Qt6StateMachine", "Qt6HttpServer", "Qt6SpatialAudio", "Qt6Labs")


def keep(entry):
    dest = entry[0].replace("\\", "/")
    base = dest.split("/")[-1]
    if any(x in base for x in DROP):
        return False
    if "qtwebengine_locales" in dest and not base.startswith("en-US"):
        return False
    if "/translations/" in dest and base.endswith(".qm"):
        return False
    return True


a.binaries = [x for x in a.binaries if keep(x)]
a.datas = [x for x in a.datas if keep(x)]
pyz = PYZ(a.pure)
if onefile:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name=NAME, console=False, upx=False, icon="assets/icon.ico")
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=NAME, console=False, upx=False, icon="assets/icon.ico")
    coll = COLLECT(exe, a.binaries, a.datas, upx=False, name=NAME)
