"""The engine process. It owns the model; when it ends, Windows takes back all RAM and VRAM."""

import logging
import sys
import time
from collections import deque
from pathlib import Path

import numpy as np

from speechpad.paths import assets

log = logging.getLogger("engine")


def threads_for_this_cpu() -> int:
    """Physical cores without one for the rest of the system, 8 at most: more does not help this model."""
    import psutil

    cores = psutil.cpu_count(logical=False) or psutil.cpu_count() or 2
    return max(1, min(8, cores - 1 if cores > 4 else cores))


class Worker:
    """Handles requests from the app one by one. Dictation goes ahead of file transcription."""

    def __init__(self, conn, models: str):
        self._conn = conn
        self._models = Path(models)
        self._recognizer = None
        self._segmenter = None
        self._waiting: deque[tuple] = deque()
        self._cancelled: set[int] = set()

    def run(self, device: str) -> None:
        """Load the model, then serve until the app closes the pipe or asks to quit."""
        from speechpad.engine.asr import GpuError, Recognizer
        from speechpad.engine.vad import Segmenter

        try:
            self._recognizer = Recognizer(self._models, device, threads_for_this_cpu())
            warm = self._recognizer.warm_up()
            self._segmenter = Segmenter(assets() / "silero_vad.onnx")
            self._conn.send(("loaded", device, self._recognizer.load_seconds, warm))
            while True:
                request = self._waiting.popleft() if self._waiting else self._conn.recv()
                if request[0] == "quit":
                    return
                self._handle(request)
        except GpuError as error:
            log.warning("GPU failed: %s", error)
            self._conn.send(("gpu_failed", str(error)))
        except (EOFError, BrokenPipeError, ConnectionError):
            return

    def _handle(self, request: tuple) -> None:
        from speechpad.engine.asr import GpuError

        kind, job = request[0], request[1]
        if kind == "cancel":
            self._cancelled.add(job)
            return
        try:
            getattr(self, f"_{kind}")(*request[1:])
        except (GpuError, EOFError, BrokenPipeError, ConnectionError):
            raise
        except Exception as error:
            log.exception("Request %s failed", kind)
            self._conn.send(("error", job, str(error)))

    def _dictate(self, job: int, samples: bytes, language: str, e2e: bool, audio_path: str | None) -> None:
        pcm = np.frombuffer(samples, dtype=np.int16)
        started = time.perf_counter()
        audio = pcm.astype(np.float32) / 32768
        pieces = self._segmenter.split([audio])
        texts = [" ".join(w.text for w in self._recognizer.recognize(p, language, e2e)) for _, p in pieces]
        text = " ".join(t for t in texts if t)
        self._conn.send(("result", job, text, len(pcm) / 16000, time.perf_counter() - started))
        if audio_path and text:
            try:
                from speechpad.engine.media import save_opus

                save_opus(audio_path, pcm)
            except Exception:
                log.exception("Recording was not saved")

    def _preview(self, job: int, samples: bytes, language: str, e2e: bool) -> None:
        """Recognise the end of a recording that still goes on. The result of the dictation never uses this."""
        started = time.perf_counter()
        audio = np.frombuffer(samples, dtype=np.int16).astype(np.float32) / 32768
        words = [
            (w.text, start + w.start, start + w.end)
            for start, piece in self._segmenter.split([audio])
            for w in self._recognizer.recognize(piece, language, e2e)
        ]
        self._conn.send(("partial", job, words, time.perf_counter() - started))

    def _file(self, job: int, path: str, language: str, e2e: bool) -> None:
        from speechpad.engine import media

        total, position = media.duration(path), 0.0

        def blocks():
            nonlocal position
            for block in media.decode(path):
                position += len(block) / media.RATE
                yield block

        reported = 0.0
        words: list[tuple[str, float, float]] = []

        def counted():
            nonlocal reported
            for block in blocks():
                if position - reported >= 5:  # Also shows progress through long silence.
                    reported = position
                    self._conn.send(("progress", job, position, total, ""))
                    self._listen()
                if job in self._cancelled:
                    return
                yield block

        for start, piece in self._segmenter.split(counted()):
            found = self._recognizer.recognize(piece, language, e2e)
            words += [(w.text, start + w.start, start + w.end) for w in found]
            self._conn.send(("progress", job, position, total, " ".join(w.text for w in found)))
            self._listen()
            if job in self._cancelled:
                break
        if job in self._cancelled:
            self._cancelled.discard(job)
            self._conn.send(("cancelled", job))
        else:
            self._conn.send(("file_done", job, words, position))

    def _listen(self) -> None:
        """Between two pieces of a file: serve dictation at once, keep other requests for later."""
        while self._conn.poll():
            request = self._conn.recv()
            if request[0] in ("dictate", "cancel"):
                self._handle(request)
            else:
                self._waiting.append(request)
                if request[0] == "quit":
                    raise EOFError

    def _bench(self, job: int) -> None:
        """Recognise the bundled sample and report the speed and the memory."""
        import psutil

        from speechpad.engine.media import decode

        sample = np.concatenate(list(decode(str(assets() / "sample.ogg"))))
        started = time.perf_counter()
        self._recognizer.recognize(sample, "auto", True)
        seconds = time.perf_counter() - started
        rss = psutil.Process().memory_info().rss
        self._conn.send(("bench", job, len(sample) / 16000, seconds, self._recognizer.device, rss))


def main(conn, models: str, device: str, log_path: str | None) -> None:
    """Entry point of the engine process."""
    if log_path:
        logging.basicConfig(
            filename=log_path,
            encoding="utf-8",
            level=logging.INFO,
            format="%(asctime)s %(levelname)s engine: %(message)s",
        )
    if sys.stdout is None:  # Windowed app: libraries must have somewhere to print.
        import os

        sys.stdout = sys.stderr = open(os.devnull, "w")  # noqa: SIM115
    try:
        Worker(conn, models).run(device)
    except Exception as error:
        log.exception("Engine stopped")
        try:
            conn.send(("fatal", str(error)))
        except OSError:
            pass
