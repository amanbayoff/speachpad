"""Downloadable parts: the model for the processor and the model for an NVIDIA card. One of them is enough."""

import logging
import os
import shutil
import sys
import tarfile
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from speechpad import net
from speechpad.i18n import tr
from speechpad.paths import cuda_folder, models_folder

log = logging.getLogger(__name__)

_COMMIT = "39b9977f675ece233cb98c6a6aad03262bc47165"
_HF = f"https://huggingface.co/istupakov/gigaam-multilingual-v2-onnx/resolve/{_COMMIT}/"
_GH = "https://github.com/amanbayoff/speachpad/releases/download/models-v1/"
_PYPI = "https://files.pythonhosted.org/packages/"
_M = "multilingual_v2_rnnt"


@dataclass(frozen=True)
class Item:
    """One file to download. For an archive (wheel or tar) `members` are extracted and the archive is deleted."""

    name: str
    size: int
    sha256: str
    urls: tuple[str, ...] = ()
    members: tuple[str, ...] = ()


@dataclass(frozen=True)
class Pack:
    """A set of files that is useful only as a whole."""

    key: str
    revision: str
    title: str
    items: tuple[Item, ...] = field(repr=False)
    folder: str = "cuda"  # Where the members of its archives go, inside the folder of the models.

    @property
    def size(self) -> int:
        """Bytes to download."""
        return sum(i.size for i in self.items)


def _model(name: str, size: int, checksum: str) -> Item:
    return Item(name, size, checksum, (_GH + name, _HF + name))


# Vocabularies and the tiny text heads. They run on the processor with both models, so both packs need them.
_SHARED = (
    _model("config.json", 747, "4fcfd475591690a69ac45701efe44d12f435f7db12fef2200a80d88dc0699bdb"),
    _model(f"{_M}_vocab.txt", 19337, "8e05edeb24ce4146c7d922dc99897acc46f31be5e869206c6af85bafdc5f4577"),
    _model(f"{_M}_e2e_vocab.txt", 40401, "0d6873073f5ba056dcd2ecd57654f27ff84c2474c7b399b6d39a9dfecdf533f1"),
    _model(f"{_M}_decoder.int8.onnx", 3439257, "48a0f5a4f59e8e3d1fbc906d67fcab1199e569359ed65857e25023da5800af07"),
    _model(f"{_M}_joint.int8.onnx", 1116240, "b2ba3af535d66f78ad18ef1177b873760d2c2a83e4835f17b0ca8ea4e53a90f4"),
    _model(f"{_M}_e2e_decoder.int8.onnx", 5999257, "962c905310387da180527fc46c5ede8b603faf8877a30a7f5e1a60236dfdb52e"),
    _model(f"{_M}_e2e_joint.int8.onnx", 1775018, "67cbbafbd22625012f25bce351add925f62cff7bfb7b73238676a5a57374cd92"),
)
BASE = Pack(
    "base",
    "1",
    "Модель для процессора",
    (
        *_SHARED,
        _model(
            f"{_M}_encoder.int8.onnx", 796124069, "dc27136594f12c6584ce9f71e24a09c915056586fb4fdcf124044fd237e3b5cf"
        ),
    ),
)


# The same model with weights in 4 bits, made by scripts/make_lite_model.py. The weights are a file of their own that
# Windows maps into memory, so they can leave it at any time.
LITE = Pack(
    "lite",
    "1",
    "Лёгкая модель для процессора",
    (
        *_SHARED,
        Item(
            f"{_M}_encoder.int4.onnx",
            9718280,
            "69c8f82deeb811e175bcdda9ca6a9ab4d2c2b31b3e8793bbad569f1a259b8b03",
            (f"{_GH}{_M}_encoder.int4.onnx",),
        ),
        Item(
            f"{_M}_encoder.int4.data",
            504254464,
            "6ab220afacfc86818d84db8b36f607d89b7de12a045901ed8e916dc890ce0c3a",
            (f"{_GH}{_M}_encoder.int4.data",),
        ),
    ),
)
LOW_MEMORY = 3.5 * 2**30  # Below this the light model is recommended.


def recommended() -> Pack:
    """The model for the processor that suits the memory of this computer."""
    import psutil

    return LITE if psutil.virtual_memory().total < LOW_MEMORY else BASE


def _wheel(name: str, size: int, checksum: str, folder: str, *files: str) -> Item:
    path, wheel = name.rsplit("/", 1)
    return Item(wheel, size, checksum, (f"{_PYPI}{path}/{wheel}",), tuple(f"{folder}/{f}" for f in files))


# The official packages of ONNX Runtime and NVIDIA. CUDA 12 also supports older cards than CUDA 13.
GPU = Pack(
    "gpu",
    "1",
    "Модель для видеокарты NVIDIA",
    (
        *_SHARED,
        _model(
            f"{_M}_encoder.fp16.onnx", 1543353534, "0da500223a3413d37dd16dd17312b95b7aad0637c50adce2922e0715a242d662"
        ),
        _wheel(
            "a4/e4/9b378a5466ea0bed65e5beb8e09254973c580a6522810a38afbcc45e5105/onnxruntime_gpu-1.26.0-cp312-cp312-win_amd64.whl",
            226548963,
            "5f49c44689894650990e4c8a857d2edafc276fbd79bba57ceb224bd18d25d491",
            "onnxruntime/capi",
            "onnxruntime_providers_cuda.dll",
        ),
        _wheel(
            "20/e2/fc9a0e985249d873150276d5afb02e39a66817fedbf1a385724393e505ed/nvidia_cublas_cu12-12.9.2.10-py3-none-win_amd64.whl",
            553162896,
            "623f43027d40d44ceadf0043f002bd25cf353e8f13ce90b9a87057019f560661",
            "nvidia/cublas/bin",
            "cublas64_12.dll",
            "cublasLt64_12.dll",
        ),
        _wheel(
            "3e/fe/ed733d2337cdde5af83f6520778c90d5fe6bd5e5cbca16e368e8392ae5f8/nvidia_cudnn_cu12-9.29.0.40-py3-none-win_amd64.whl",
            698319054,
            "69e3b98a4307d9981cdb9503e252a9c7d1d760ded838b5728db98b714ba97088",
            "nvidia/cudnn/bin",
            "cudnn64_9.dll",
            "cudnn_adv64_9.dll",
            "cudnn_cnn64_9.dll",
            "cudnn_engines_precompiled64_9.dll",
            "cudnn_engines_runtime_compiled64_9.dll",
            "cudnn_engines_tensor_ir64_9.dll",
            "cudnn_ext64_9.dll",
            "cudnn_graph64_9.dll",
            "cudnn_heuristic64_9.dll",
            "cudnn_ops64_9.dll",
        ),
        _wheel(
            "20/ee/29955203338515b940bd4f60ffdbc073428f25ef9bfbce44c9a066aedc5c/nvidia_cufft_cu12-11.4.1.4-py3-none-win_amd64.whl",
            200067309,
            "8e5bfaac795e93f80611f807d42844e8e27e340e0cde270dcb6c65386d795b80",
            "nvidia/cufft/bin",
            "cufft64_11.dll",
        ),
        _wheel(
            "59/df/e7c3a360be4f7b93cee39271b792669baeb3846c58a4df6dfcf187a7ffab/nvidia_cuda_runtime_cu12-12.9.79-py3-none-win_amd64.whl",
            3591604,
            "8e018af8fa02363876860388bd10ccb89eb9ab8fb0aa749aaf58430a9f7c4891",
            "nvidia/cuda_runtime/bin",
            "cudart64_12.dll",
        ),
        _wheel(
            "52/de/823919be3b9d0ccbf1f784035423c5f18f4267fb0123558d58b813c6ec86/nvidia_cuda_nvrtc_cu12-12.9.86-py3-none-win_amd64.whl",
            76408187,
            "72972ebdcf504d69462d3bcd67e7b81edd25d0fb85a2c46d3ea3517666636349",
            "nvidia/cuda_nvrtc/bin",
            "nvrtc64_120_0.dll",
            "nvrtc-builtins64_129.dll",
        ),
    ),
)
_KWS = "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
_PART = "epoch-12-avg-2-chunk-16-left-64"
# English keyword spotting model of the sherpa-onnx project (Apache 2.0), only for the wake phrase.
WAKE = Pack(
    "wake",
    "1",
    "Модель слова пробуждения",
    (
        Item(
            f"{_KWS}.tar.bz2",
            17626723,
            "f170013b4716e41b62b9bfd809687c207cef798ef9bc6534d524e17af9b6561a",
            (f"https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/{_KWS}.tar.bz2",),
            tuple(
                f"{_KWS}/{name}"
                for name in (
                    f"encoder-{_PART}.int8.onnx",
                    f"decoder-{_PART}.onnx",
                    f"joiner-{_PART}.int8.onnx",
                    "tokens.txt",
                    "bpe.model",
                )
            ),
        ),
    ),
    folder="wake",
)
# The offline formatting: Qwen3.5-2B of Alibaba Cloud (Apache 2.0), made smaller by scripts/make_format_model.py, and the engine built by .github/workflows/format.yml
# from llama.cpp (MIT). Both work on the processor and on a video card.
SMART = Pack(
    "smart",
    "1",
    "Модель форматирования",
    (
        Item(
            "format-qwen3.5-2b-1.gguf",
            1096198208,
            "b422670eb338ddcf188c351470c5aac70a1299ef46b9b401a7b44be6c9bc1ea4",
            (f"{_GH}format-qwen3.5-2b-1.gguf",),
        ),
        Item(
            "speechpad-format-win-x64-1.zip",
            19522969,
            "8290dc9bac9dc311eacccba23a5deb9b0af7928024cd7c51e7be00062931f529",
            (f"{_GH}speechpad-format-win-x64-1.zip",),
            (
                "LICENSES.txt",
                "format-vulkan.dll",
                "ggml-base.dll",
                "ggml-cpu-alderlake.dll",
                "ggml-cpu-cannonlake.dll",
                "ggml-cpu-cascadelake.dll",
                "ggml-cpu-haswell.dll",
                "ggml-cpu-icelake.dll",
                "ggml-cpu-sandybridge.dll",
                "ggml-cpu-skylakex.dll",
                "ggml-cpu-sse42.dll",
                "ggml-cpu-x64.dll",
                "ggml.dll",
                "llama.dll",
                "msvcp140.dll",
                "speechpad-format.exe",
                "vcruntime140.dll",
                "vcruntime140_1.dll",
            ),
        ),
    ),
    folder="smart",
)
PACKS = {p.key: p for p in (BASE, LITE, GPU, WAKE, SMART)}


def _unpacked_folder(pack: Pack) -> Path:
    return cuda_folder() if pack.folder == "cuda" else models_folder() / pack.folder


def _members(pack: Pack) -> list[Path]:
    """Return where the files taken from archives are."""
    return [_unpacked_folder(pack) / m.rsplit("/", 1)[-1] for i in pack.items for m in i.members]


FRESH_SECONDS = 5.0  # After that a file somebody else deleted is noticed.
_known: dict[tuple, tuple[float, bool]] = {}  # When each pack was looked at, and what was found.


def installed(pack: Pack) -> bool:
    """Whether the pack was downloaded completely. The disk is not asked every time: the windows ask often."""
    # `models_folder()` itself asks the disk, so the variables it depends on stand for it.
    place = os.environ.get("SPEECHPAD_MODELS"), os.environ.get("SPEECHPAD_DATA")
    key, now = (*place, pack.key, pack.revision), time.monotonic()
    seen = _known.get(key)
    if seen is None or now - seen[0] > FRESH_SECONDS:
        seen = _known[key] = (now, _complete(pack))
    return seen[1]


def _complete(pack: Pack) -> bool:
    folder = models_folder()
    try:
        # A model file that was deleted or cut later (disk cleaning, antivirus) must be noticed too.
        return (
            (folder / f"{pack.key}.ok").read_text() == pack.revision
            and all((folder / i.name).stat().st_size == i.size for i in pack.items if not i.members)
            and (pack.folder == "cuda" or all(path.exists() for path in _members(pack)))
        )
    except OSError:
        return False


def remaining(pack: Pack) -> int:
    """Bytes that still have to be downloaded: a file the other pack already brought is not needed again."""
    folder, unpacked = models_folder(), _was_unpacked(pack)
    return sum(
        i.size
        for i in pack.items
        if not (unpacked if i.members else (folder / i.name).exists() and (folder / i.name).stat().st_size == i.size)
    )


def _was_unpacked(pack: Pack) -> bool:
    """Whether the libraries of an earlier complete installation are still there."""
    try:
        done = (models_folder() / f"{pack.key}.ok").read_text() == pack.revision
    except OSError:
        return False
    return done and all(path.exists() for path in _members(pack))


def remove(pack: Pack) -> None:
    """Delete the files of a pack, but not those another installed pack needs too."""
    folder = models_folder()
    keep = {i.name for other in PACKS.values() if other != pack and _complete(other) for i in other.items}
    (folder / f"{pack.key}.ok").unlink(missing_ok=True)
    _known.clear()
    for item in pack.items:
        if item.name in keep:
            continue
        for name in (item.name, item.name + ".part", item.name + ".mapped"):  # The last one: engine/mapped.py.
            (folder / name).unlink(missing_ok=True)
    if pack in (GPU, WAKE, SMART):
        shutil.rmtree(_unpacked_folder(pack), ignore_errors=True)


def needed_space(pack: Pack) -> int:
    """Free disk space required, including unpacked libraries."""
    return pack.size + (1800 << 20 if pack is GPU else 100 << 20)


def install(pack: Pack, progress=lambda done, total: None, stop: threading.Event | None = None) -> None:
    """Download and check a pack. Raises `net.DownloadError` or `net.Cancelled`."""
    folder = models_folder()
    folder.mkdir(parents=True, exist_ok=True)
    have = sum((folder / (i.name + s)).stat().st_size for i in pack.items for s in ("", ".part")
               if (folder / (i.name + s)).exists())  # fmt: skip
    if shutil.disk_usage(folder).free < needed_space(pack) - have:
        gigabytes = needed_space(pack) / 2**30
        raise net.DownloadError(tr("Недостаточно места на диске: нужно {gigabytes:.1f} ГБ", gigabytes=gigabytes))
    before, unpacked = 0, _was_unpacked(pack)
    for item in pack.items:
        archive = folder / item.name
        ready = archive.with_name(archive.name + ".ok")
        if not (item.members and (unpacked or ready.exists())):
            net.fetch(
                list(item.urls), archive, item.sha256, item.size, lambda n, b=before: progress(b + n, pack.size), stop
            )
            if item.members:
                _unpack(archive, item.members, _unpacked_folder(pack))
                ready.touch()
                archive.unlink()
        before += item.size
        progress(before, pack.size)
    for item in pack.items:
        (folder / f"{item.name}.ok").unlink(missing_ok=True)
    (folder / f"{pack.key}.ok").write_text(pack.revision)
    _known.clear()


def _unpack(archive: Path, members: tuple[str, ...], target: Path) -> None:
    """Take the named files out of an archive. Only their last names are used: nothing lands elsewhere."""
    target.mkdir(exist_ok=True)
    if archive.name.endswith(".tar.bz2"):
        with tarfile.open(archive, "r:bz2") as tar:
            for member in members:
                source = tar.extractfile(member)  # Reads the content; links are never followed to the disk.
                if source is None:
                    raise net.DownloadError(tr("Файл повреждён при загрузке"))
                with source, (target / member.rsplit("/", 1)[-1]).open("wb") as file:
                    shutil.copyfileobj(source, file, 1 << 20)
        return
    with zipfile.ZipFile(archive) as wheel:
        for member in members:
            with wheel.open(member) as source, (target / member.rsplit("/", 1)[-1]).open("wb") as file:
                shutil.copyfileobj(source, file, 1 << 20)


class Installer(QObject):
    """Runs one download in the background."""

    progress = Signal(str, float, float)
    finished = Signal(str)
    failed = Signal(str, str)

    def __init__(self):
        super().__init__()
        self._stop = threading.Event()
        self.current: str | None = None
        self.finished.connect(self._done)
        self.failed.connect(self._done)

    def start(self, pack: Pack) -> bool:
        """Start a download unless one is running."""
        if self.current:
            return False
        self.current = pack.key
        self._stop.clear()
        threading.Thread(target=self._run, args=(pack,), daemon=True).start()
        return True

    def cancel(self) -> None:
        """Stop; what was received is kept for the next time."""
        self._stop.set()

    def _run(self, pack: Pack) -> None:
        shown = -1

        def report(done: int, total: int) -> None:
            nonlocal shown
            if done * 500 // total != shown:  # Enough steps for a smooth bar.
                shown = done * 500 // total
                self.progress.emit(pack.key, float(done), float(total))

        try:
            install(pack, report, self._stop)
        except net.Cancelled:
            self.failed.emit(pack.key, "")
        except Exception as error:
            log.exception("Pack %s was not installed", pack.key)
            message = (
                str(error) if isinstance(error, net.DownloadError) else tr("Ошибка загрузки: {error}", error=error)
            )
            self.failed.emit(pack.key, message)
        else:
            self.finished.emit(pack.key)

    def _done(self, *_args) -> None:
        _known.clear()  # A window may have looked at the disk just before the last file was ready.
        self.current = None


def supported_gpu() -> bool:
    """Whether the GPU pack makes sense on this computer."""
    from speechpad.engine.gpu import REQUIRED_CUDA, gpu_info

    info = gpu_info()
    return sys.platform == "win32" and info is not None and info.cuda >= REQUIRED_CUDA
