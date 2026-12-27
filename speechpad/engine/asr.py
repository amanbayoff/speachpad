"""GigaAM Multilingual v2 on ONNX Runtime: one shared encoder, raw and e2e text heads."""

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import onnxruntime as ort
from onnx_asr.models.gigaam import GigaamMultilingualV2Rnnt
from onnx_asr.preprocessors.numpy_preprocessor import create_numpy_preprocessor

from speechpad.computer import spare_memory, total_memory

log = logging.getLogger("engine")
SAMPLE_RATE = 16_000
# With 8 GB or less the model takes 220 MB less and is about 25 % slower.
SMALL_RAM = 8.5 * 2**30
PREFIX = "multilingual_v2_rnnt"


class GpuError(RuntimeError):
    """The model could not be loaded or run on the GPU."""


@dataclass
class Word:
    """A recognised word with its position in seconds."""

    text: str
    start: float
    end: float


def cpu_options(threads: int, small: bool | None = None) -> ort.SessionOptions:
    """Session options tuned for a desktop app; `small` saves memory, by default only where there is little."""
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    # Threads wait actively inside a request (about 15 % faster) and sleep right after it.
    options.add_session_config_entry("session.force_spinning_stop", "1")
    # The arena keeps the largest buffer it ever needed; without it memory falls back after long audio.
    options.enable_cpu_mem_arena = False
    # Weights that are not rearranged stay in the mapped file of the light model, outside of our own memory.
    if small or small is None and total_memory() < SMALL_RAM:
        options.add_session_config_entry("session.disable_prepacking", "1")
    return options


class _Head(GigaamMultilingualV2Rnnt):
    """One text head. The encoder session is created once and shared."""

    def __init__(self, folder: Path, config: dict, encoder, e2e: bool):
        self.config = config
        self.clamp_encoder_out_lens = True
        self._preprocessor = create_numpy_preprocessor("gigaam_v4")
        part = f"{PREFIX}_e2e" if e2e else PREFIX
        lines = (folder / f"{part}_vocab.txt").read_text(encoding="utf-8").splitlines()
        self._vocab = {int(i): t.replace("\u2581", " ") for t, i in (line.split(" ") for line in lines if line)}
        self._vocab_size = len(self._vocab)
        self._blank_idx = next(i for i, t in self._vocab.items() if t == "<blk>")
        self._encoder = encoder
        # One token at a time: the CPU with a single thread is the fastest place for these tiny networks.
        small = cpu_options(1)
        self._decoder = ort.InferenceSession(folder / f"{part}_decoder.int8.onnx", small, ["CPUExecutionProvider"])
        self._joiner = ort.InferenceSession(folder / f"{part}_joint.int8.onnx", small, ["CPUExecutionProvider"])
        vectors = np.eye(self.LANGUAGE_VECTOR_SIZE, dtype=np.float32)
        self._language_vectors = {code: vectors[slot] for code, slot in config["language_slots"].items()}
        self._default_language = "auto"


class Recognizer:
    """Loads the model on one device and turns 16 kHz mono audio into words."""

    def __init__(self, folder: str | Path, device: str = "cpu", threads: int = 4, light: bool = False):
        """Load the model.

        Args:
            folder: Directory with the ONNX files.
            device: `cpu` (int8 encoder) or `gpu` (FP16 encoder on CUDA).
            threads: CPU threads for the encoder.
            light: Use the 4-bit encoder on the CPU: half the size, a third of the memory, slower.

        """
        folder = Path(folder)
        self.device = device
        started = time.perf_counter()
        config = json.loads((folder / "config.json").read_text(encoding="utf-8"))
        if device == "gpu":
            encoder = self._gpu_encoder(folder)
        else:
            name = f"{PREFIX}_encoder.{'int4' if light else 'int8'}.onnx"
            # The light model already comes in two files. Rearranged weights make it twice as fast, but they are a
            # copy of 0.5 GB that belongs to us alone: only for a computer that does not miss it.
            small = not spare_memory() if light else None
            encoder = (None if light else self._mapped_encoder(folder / name, threads)) or ort.InferenceSession(
                folder / name, cpu_options(threads, small), ["CPUExecutionProvider"]
            )
        self._new_head = lambda e2e: _Head(folder, config, encoder, e2e)
        self._heads: dict[bool, _Head] = {}  # Most people use only one of the two.
        self.load_seconds = time.perf_counter() - started

    @staticmethod
    def _mapped_encoder(path: Path, threads: int) -> ort.InferenceSession | None:
        """Load the encoder so that its weights stay in the file: a fifth of the memory, a little slower."""
        from speechpad.engine.mapped import mapped

        file = mapped(path)
        if file is None:
            return None
        try:
            return ort.InferenceSession(file, cpu_options(threads, small=True), ["CPUExecutionProvider"])
        except Exception:  # A damaged file must not stop the recognition; it is written anew the next time.
            log.exception("The mapped model does not load")
            try:
                file.unlink(missing_ok=True)
            except OSError:  # A folder where nothing may be written.
                log.info("The mapped model cannot be deleted")
            return None

    @staticmethod
    def _gpu_encoder(folder: Path):
        from speechpad.engine.gpu import preload_cuda

        try:
            preload_cuda()
            options = ort.SessionOptions()
            options.log_severity_level = 3
            session = ort.InferenceSession(
                folder / f"{PREFIX}_encoder.fp16.onnx",
                options,
                [
                    (
                        "CUDAExecutionProvider",
                        # Grow only by what is needed and skip the exhaustive search, which wants extra VRAM.
                        {"arena_extend_strategy": "kSameAsRequested", "cudnn_conv_algo_search": "HEURISTIC"},
                    ),
                    "CPUExecutionProvider",
                ],
            )
        except Exception as error:
            raise GpuError(str(error)) from error
        if session.get_providers()[0] != "CUDAExecutionProvider":  # ONNX Runtime falls back without an error.
            raise GpuError("CUDA provider is not available")
        return session

    def warm_up(self) -> float:
        """Run one short silent request so the first real one is fast. Returns seconds."""
        started = time.perf_counter()
        self.recognize(np.zeros(SAMPLE_RATE, dtype=np.float32), "auto", e2e=True)
        return time.perf_counter() - started

    def recognize(self, audio: np.ndarray, language: str, e2e: bool) -> list[Word]:
        """Recognise up to about 30 seconds of audio."""
        if len(audio) < SAMPLE_RATE // 5:
            audio = np.pad(audio, (0, SAMPLE_RATE // 5 - len(audio)))
        if e2e not in self._heads:
            self._heads[e2e] = self._new_head(e2e)
        waves = np.asarray(audio, dtype=np.float32)[None]
        lengths = np.array([len(audio)], dtype=np.int64)
        try:
            result = next(self._heads[e2e].recognize_batch(waves, lengths, language=language))
        except Exception as error:
            if self.device == "gpu":
                raise GpuError(str(error)) from error
            raise
        return _words(result.tokens or [], result.timestamps or [], result.end_timestamps or [])


def _words(tokens: list[str], starts: list[float], ends: list[float]) -> list[Word]:
    words: list[Word] = []
    for token, start, end in zip(tokens, starts, ends, strict=True):
        if token.startswith(" ") or not words:
            words.append(Word(token.strip(), start, end))
        else:
            words[-1].text += token
            words[-1].end = end
    return [w for w in words if w.text]
