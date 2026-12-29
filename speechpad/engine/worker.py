"""The engine process. It owns the model; when it ends, Windows takes back all RAM and VRAM."""

import logging
import queue
import sys
import threading
import time
from collections import deque
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from speechpad.computer import cores, little_memory
from speechpad.paths import assets

log = logging.getLogger("engine")
BLOCK = 32 * 512  # About a second, whole frames of the voice detector.


def threads_for_this_cpu() -> int:
    """Physical cores without one for the rest of the system, 8 at most: more does not help this model."""
    count = cores()
    return max(1, min(8, count - 1 if count > 4 else count))


def sound(pcm: np.ndarray) -> Iterator[np.ndarray]:
    """Yield int16 samples as numbers from -1 to 1, a second at a time: an hour at once would take 230 MB."""
    for begin in range(0, len(pcm), BLOCK):
        yield pcm[begin : begin + BLOCK].astype(np.float32) / 32768


class Saver:
    """Writes recordings in its own thread, so the next dictation does not wait: ten minutes of speech take seconds."""

    def __init__(self, done):
        self._done = done
        self._waiting: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None

    def save(self, path: str, pcm: np.ndarray) -> None:
        """Take a recording. `done` gets its path when it is on the disk, or cannot be written."""
        self._waiting.put((path, pcm))
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def wait(self) -> None:
        """Return when everything is written."""
        self._waiting.join()

    def _run(self) -> None:
        while True:
            path, pcm = self._waiting.get()
            try:
                from speechpad.engine.media import save_opus

                save_opus(path, pcm)
            except Exception:
                log.exception("Recording was not saved")
            del pcm  # Not kept until the next one comes.
            try:
                self._done(path)
            except OSError:
                pass  # The app is gone; the main thread notices it too.
            self._waiting.task_done()


class Worker:
    """Handles requests from the app one by one. Dictation goes ahead of file transcription."""

    def __init__(self, conn, models: str):
        self._conn = conn
        self._sending = threading.Lock()  # The saver answers from its own thread.
        self._saver = Saver(lambda path: self._send(("saved", path)))
        self._models = Path(models)
        self._recognizer = None
        self._segmenter = None
        self._waiting: deque[tuple] = deque()
        self._cancelled: set[int] = set()

    def _send(self, message: tuple) -> None:
        with self._sending:
            self._conn.send(message)

    def run(self, device: str, light: bool = False) -> None:
        """Load the model, then serve until the app closes the pipe or asks to quit."""
        from speechpad.engine.asr import GpuError, Recognizer
        from speechpad.engine.vad import LIGHT_MAX_SECONDS, Segmenter

        try:
            self._recognizer = Recognizer(self._models, device, threads_for_this_cpu(), light)
            warm = self._recognizer.warm_up()
            self._segmenter = Segmenter(assets() / "silero_vad.onnx")
            if light or little_memory():
                self._segmenter.max_seconds = LIGHT_MAX_SECONDS
            self._send(("loaded", device, self._recognizer.load_seconds, warm))
            while True:
                request = self._waiting.popleft() if self._waiting else self._conn.recv()
                if request[0] == "quit":
                    return
                self._handle(request)
        except GpuError as error:
            log.warning("GPU failed: %s", error)
            self._send(("gpu_failed", str(error)))
        except (EOFError, BrokenPipeError, ConnectionError):
            return
        finally:
            self._recognizer = self._segmenter = None  # Writing a recording needs no model: give the memory back now.
            self._saver.wait()  # A recording must not stay half written.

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
            self._send(("error", job, str(error)))

    def _dictate(self, job: int, samples: bytes, language: str, e2e: bool, audio_path: str | None) -> None:
        pcm = np.frombuffer(samples, dtype=np.int16)
        started = time.perf_counter()
        pieces = self._segmenter.split(sound(pcm))
        texts = []
        for _, piece in pieces:
            if texts:
                self._send(("alive",))  # A long recording is not a hung engine.
            texts.append(" ".join(w.text for w in self._recognizer.recognize(piece, language, e2e)))
        text = " ".join(t for t in texts if t)
        self._send(("result", job, text, len(pcm) / 16000, time.perf_counter() - started))
        if audio_path and text:
            self._saver.save(audio_path, pcm)

    def _preview(self, job: int, samples: bytes, language: str, e2e: bool) -> None:
        """Recognise the end of a recording that still goes on. The result of the dictation never uses this."""
        started = time.perf_counter()
        pcm = np.frombuffer(samples, dtype=np.int16)
        words = [
            (w.text, start + w.start, start + w.end)
            for start, piece in self._segmenter.split(sound(pcm))
            for w in self._recognizer.recognize(piece, language, e2e)
        ]
        self._send(("partial", job, words, time.perf_counter() - started))

    def _file(self, job: int, path: str, language: str, e2e: bool) -> None:
        from speechpad.engine import media

        self._saver.wait()  # It may be the recording of a moment ago.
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
                    self._send(("progress", job, position, total, ""))
                    self._listen()
                if job in self._cancelled:
                    return
                yield block

        for start, piece in self._segmenter.split(counted()):
            found = self._recognizer.recognize(piece, language, e2e)
            words += [(w.text, start + w.start, start + w.end) for w in found]
            self._send(("progress", job, position, total, " ".join(w.text for w in found)))
            self._listen()
            if job in self._cancelled:
                break
        if job in self._cancelled:
            self._cancelled.discard(job)
            self._send(("cancelled", job))
        else:
            self._send(("file_done", job, words, position))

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
        self._send(("bench", job, len(sample) / 16000, seconds, self._recognizer.device, rss))


def main(conn, models: str, device: str, log_path: str | None, light: bool = False) -> None:
    """Entry point of the engine process."""
    if log_path:
        from speechpad.watch import crash_log, start_log

        start_log(log_path, "engine")
        crash_log()
    if sys.stdout is None:  # Windowed app: libraries must have somewhere to print.
        import os

        sys.stdout = sys.stderr = open(os.devnull, "w")  # noqa: SIM115
    try:
        Worker(conn, models).run(device, light)
    except Exception as error:
        log.exception("Engine stopped")
        try:
            conn.send(("fatal", str(error)))
        except OSError:
            pass
