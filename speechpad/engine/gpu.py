"""NVIDIA GPU information through NVML (ships with the driver) and CUDA library loading."""

import ctypes
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from speechpad.i18n import tr

# FP16 weights take about 1.5 GB; the rest is working memory. To be confirmed on real cards.
REQUIRED_VRAM = 2_600 * 2**20
REQUIRED_CUDA = 12_000


@dataclass
class GpuInfo:
    """State of the first NVIDIA GPU."""

    name: str
    total: int
    used: int
    free: int
    cuda: int


class _Memory(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


_nvml = None


def _library():
    global _nvml
    if _nvml is None:
        try:
            if sys.platform == "win32":  # Only the file of the driver in System32 (0x800), never one lying elsewhere.
                library = ctypes.CDLL("nvml.dll", winmode=0x800)
            else:
                library = ctypes.CDLL("libnvidia-ml.so.1")
            _nvml = library if library.nvmlInit_v2() == 0 else False
        except OSError:
            _nvml = False
    return _nvml


def gpu_info() -> GpuInfo | None:
    """Return the first NVIDIA GPU or `None` when there is none."""
    library = _library()
    if not library:
        return None
    handle, memory = ctypes.c_void_p(), _Memory()
    name, cuda = ctypes.create_string_buffer(96), ctypes.c_int()
    if library.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)):
        return None
    if library.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(memory)):
        return None
    library.nvmlDeviceGetName(handle, name, 96)
    library.nvmlSystemGetCudaDriverVersion_v2(ctypes.byref(cuda))
    return GpuInfo(name.value.decode(errors="replace"), memory.total, memory.used, memory.free, cuda.value)


def gpu_problem(info: GpuInfo | None) -> str | None:
    """Explain in Russian why the GPU cannot be used, or return `None` when it can."""
    if info is None:
        return tr("Видеокарта NVIDIA не найдена")
    if info.cuda < REQUIRED_CUDA:
        return tr("Драйвер NVIDIA устарел, обновите его")
    if info.free < REQUIRED_VRAM:
        return tr("Недостаточно свободной видеопамяти")
    return None


def preload_cuda() -> None:
    """Load the CUDA libraries that were downloaded with the GPU pack."""
    import onnxruntime as ort

    from speechpad.paths import cuda_folder

    folder = cuda_folder()
    if sys.platform != "win32" or not folder.is_dir():
        ort.preload_dlls()
        return
    # ONNX Runtime looks for its CUDA part only next to itself.
    name = "onnxruntime_providers_cuda.dll"
    source, target = folder / name, Path(ort.__file__).parent / "capi" / name
    if source.exists() and not (target.exists() and target.stat().st_size == source.stat().st_size):
        target.unlink(missing_ok=True)
        try:
            os.link(source, target)
        except OSError:  # Another disk or a file system without links.
            shutil.copyfile(source, target)
    os.add_dll_directory(str(folder))
    os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ['PATH']}"
    ort.preload_dlls(directory=str(folder))
