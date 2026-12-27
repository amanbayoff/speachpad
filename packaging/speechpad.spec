# PyInstaller recipe. Run from the root of the repository.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata
from PyInstaller.utils.win32 import versioninfo as v

root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from speechpad import APP_NAME, VERSION  # noqa: E402

numbers = (*map(int, VERSION.split(".")), 0)
texts = {"FileDescription": APP_NAME, "ProductName": APP_NAME, "FileVersion": VERSION, "ProductVersion": VERSION}
info = v.VSVersionInfo(
    ffi=v.FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        v.StringFileInfo([v.StringTable("040904B0", [v.StringStruct(*t) for t in texts.items()])]),
        v.VarFileInfo([v.VarStruct("Translation", [1033, 1200])]),
    ],
)

a = Analysis(
    [str(root / "packaging/start.py")],
    pathex=[str(root)],
    binaries=collect_dynamic_libs("sherpa_onnx"),  # The keyword model brings its own ONNX Runtime.
    datas=[
        (str(root / "speechpad/assets"), "speechpad/assets"),
        (str(root / "speechpad/ui/icons"), "speechpad/ui/icons"),
        (str(root / "speechpad/changelog.json"), "speechpad"),
        (str(root / "speechpad/translations.json"), "speechpad"),
        *collect_data_files("onnx_asr", includes=["**/fbanks.npz"]),
        *copy_metadata("onnx-asr"),
        *copy_metadata("onnxruntime-gpu"),
    ],
    hiddenimports=["onnx_asr.models.gigaam", "onnx_asr.preprocessors.numpy_preprocessor", "speechpad.engine.media",
                   "speechpad.engine.listener",
                   "speechpad.engine.worker", "sherpa_onnx"],
    excludes=[
        "tkinter", "unittest", "pydoc", "doctest", "lib2to3", "PIL", "setuptools", "pip", "onnx", "huggingface_hub",
        "onnxruntime.transformers", "onnxruntime.quantization", "onnxruntime.tools", "onnxruntime.datasets",
        "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtOpenGL", "PySide6.QtPrintSupport", "PySide6.QtSql",
        "PySide6.QtTest", "PySide6.QtDBus", "PySide6.QtXml", "PySide6.QtConcurrent", "sherpa_onnx.cli",
        "win32api", "win32evtlog", "win32evtlogutil", "pywintypes",  # Only the tests need them.
    ],
)  # fmt: skip

# CUDA is downloaded by the user when it is wanted; software OpenGL, extra plugins and languages are never used.
DROP = (
    "onnxruntime_providers_cuda", "onnxruntime_providers_tensorrt", "opengl32sw", "d3dcompiler", "qt6quick", "qt6qml",
    "qt6pdf", "qt6virtualkeyboard", "qt6opengl", "plugins/imageformats/qtiff", "plugins/imageformats/qwebp",
    "plugins/imageformats/qtga", "plugins/imageformats/qwbmp", "plugins/imageformats/qicns", "plugins/imageformats/qpdf",
    "plugins/platforms/qminimal", "plugins/platforms/qoffscreen", "plugins/platforms/qdirect2d",
    "plugins/platforminputcontexts", "plugins/generic", "plugins/networkinformation", "plugins/tls",
    "plugins/styles/", "sherpa-onnx-c-api", "sherpa-onnx-cxx-api",  # The Python module of sherpa-onnx has its own copy.
    "libcrypto-3-x64", "libssl-3-x64",  # Of the TLS plugin that is dropped above. Python brings libcrypto-3.dll.
    "libportaudio32bit", "libportaudioarm64", "libportaudio64bit-asio", "libportaudio.dylib",
    "silero_vad.jit", "firered", "_conv.onnx", "resample_", "kaldi", "nemo", "whisper", "gigaam_v2",
)  # fmt: skip


def wanted(entry) -> bool:
    name = entry[0].replace("\\", "/").lower()
    if "/translations/" in name:
        return name.endswith("qtbase_ru.qm")
    return not any(part in name for part in DROP)


a.binaries = [b for b in a.binaries if wanted(b)]
a.datas = [d for d in a.datas if wanted(d)]
exe = EXE(
    PYZ(a.pure),
    a.scripts,
    exclude_binaries=True,
    name=APP_NAME,
    icon=str(root / "packaging/icon.ico"),
    version=info,
    console=False,
    upx=False,
)
COLLECT(exe, a.binaries, a.datas, name=APP_NAME, upx=False)
