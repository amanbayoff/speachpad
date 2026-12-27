"""The app side of the engine: starts and stops the process and keeps requests through a restart."""

import itertools
import logging
import multiprocessing as mp
import queue
import threading

from PySide6.QtCore import QObject, Signal

from speechpad import packs, trouble
from speechpad.engine import start
from speechpad.engine.gpu import gpu_info, gpu_problem
from speechpad.i18n import tr

log = logging.getLogger(__name__)
SAVE_SECONDS = 60  # The longest time to wait for a recording that is being written. An hour of speech takes 30.

UNLOADED, LOADING, READY = "unloaded", "loading", "ready"


class Engine(QObject):
    """Loads the model on demand. All signals arrive in the thread of the app."""

    state_changed = Signal(str)
    result = Signal(int, str, float, float)
    partial = Signal(int, object, float)
    progress = Signal(int, float, float, str)
    file_done = Signal(int, object, float)
    cancelled = Signal(int)
    failed = Signal(int, str)
    bench = Signal(float, float, str, float)
    fallback = Signal(str)
    broken = Signal(str)  # The only installed model does not start.
    _message = Signal(int, object)

    def __init__(self, models: str, log_path: str | None = None):
        super().__init__()
        self._models, self._log_path = models, log_path
        self._context = mp.get_context("spawn")
        self._process = self._conn = None
        # A pipe blocks while the engine is busy loading, so sending has its own thread.
        self._outbox: queue.SimpleQueue = queue.SimpleQueue()
        self._generation = 0  # Messages of an engine that was already stopped are ignored.
        self._jobs: dict[int, tuple] = {}
        self._retried: set[int] = set()
        self._unsaved = 0  # Recordings the engine is still writing after it gave the text.
        self._ending: list[threading.Thread] = []  # Wait for the end of old processes.
        self._ids = itertools.count(1)
        self.state = UNLOADED
        self.device = ""
        self.wanted_device = "auto"
        self.wanted_model = packs.BASE.key  # For the processor.
        self.light = False  # Whether the running engine has the light model.
        self.avoid_gpu = False
        self._gpu_error: str | None = None
        self.load_seconds = 0.0
        self._message.connect(self._on_message)

    @property
    def busy(self) -> bool:
        """Whether a request is waiting for its answer."""
        return bool(self._jobs)

    @property
    def ending(self) -> bool:
        """Whether a stopped process still writes a recording."""
        return any(thread.is_alive() for thread in self._ending)

    @property
    def pid(self) -> int | None:
        """Process id of the engine, if it runs."""
        return self._process.pid if self._process else None

    @property
    def cpu_pack(self) -> packs.Pack | None:
        """The model for the processor: the chosen one, or the other when only that is downloaded."""
        choice = sorted((packs.BASE, packs.LITE), key=lambda pack: pack.key != self.wanted_model)
        return next((pack for pack in choice if packs.installed(pack)), None)

    @property
    def gpu_only(self) -> bool:
        """Whether the video card must do the work because the model for the processor was never downloaded."""
        return self.wanted_device != "cpu" and packs.installed(packs.GPU) and self.cpu_pack is None

    @property
    def model_ready(self) -> bool:
        """Whether a model that fits the chosen device is downloaded."""
        return self.cpu_pack is not None or self.gpu_only

    def set_device(self, wanted: str) -> None:
        """Choose `auto`, `cpu` or `gpu`; the model moves with the next request."""
        self.wanted_device, self._gpu_error = wanted, None
        if self.state != UNLOADED and self.device != self._choose(quiet=True) and not self.busy:
            self.unload()

    def set_model(self, wanted: str) -> None:
        """Choose `base` or `lite` for the processor; it is loaded with the next request."""
        self.wanted_model = wanted
        if self._outdated and not self.busy:
            self.unload()

    @property
    def _outdated(self) -> bool:
        pack = self.cpu_pack
        running = self.state != UNLOADED and self.device == "cpu"
        return running and pack is not None and self.light != (pack is packs.LITE)

    def _choose(self, quiet: bool = False) -> str:
        if self.gpu_only:  # Nothing to fall back to, so try the card even in a game or with little free memory.
            return "gpu"
        if self.wanted_device == "cpu" or self.avoid_gpu:
            return "cpu"
        if not packs.installed(packs.GPU):
            if self.wanted_device == "gpu" and not quiet:
                self.fallback.emit(tr("Не загружен пакет для видеокарты"))
            return "cpu"
        info = gpu_info()
        problem = self._gpu_error or gpu_problem(info)
        if problem is None:
            return "gpu"
        # Without an NVIDIA card "auto" simply means the CPU: that is not worth a message.
        if not quiet and (self.wanted_device == "gpu" or info is not None) and not self._gpu_error:
            self.fallback.emit(problem)
        return "cpu"

    def load(self) -> None:
        """Start loading the model unless it is already there."""
        if self.state == READY and self._outdated and not self._jobs:
            self.unload()
        if self.state != UNLOADED:
            return
        self.device = self._choose()
        self.light = self.device == "cpu" and self.cpu_pack is packs.LITE
        ours, theirs = self._context.Pipe()
        self._process = self._context.Process(
            target=start.engine, args=(theirs, self._models, self.device, self._log_path, self.light), daemon=True
        )
        self._process.start()
        theirs.close()
        self._conn = ours
        self._generation += 1
        self._outbox = queue.SimpleQueue()
        threading.Thread(target=self._write, args=(ours, self._outbox), daemon=True).start()
        threading.Thread(target=self._read, args=(ours, self._generation), daemon=True).start()
        self._set_state(LOADING)

    @staticmethod
    def _write(conn, outbox: queue.SimpleQueue) -> None:
        try:
            while (request := outbox.get()) is not None:
                conn.send(request)
            conn.send(("quit",))
        except OSError:
            pass  # The reader notices the same and restarts the engine.

    def _read(self, conn, generation: int) -> None:
        try:
            while True:
                self._message.emit(generation, conn.recv())
        except (EOFError, OSError):
            self._message.emit(generation, ("gone",))
        except RuntimeError:  # The app is closing and the Qt object is gone.
            pass

    def unload(self, wait: bool = False) -> None:
        """Stop the engine process. All its RAM and VRAM returns to the system.

        It may still write a recording, so the window does not wait for its end unless the files must be free.
        """
        if self._process is not None:
            self._end_process()
        if wait:
            for thread in self._ending:
                thread.join()

    def _end_process(self) -> None:
        self._generation += 1
        process, conn = self._process, self._conn
        self._process = self._conn = None
        self._outbox.put(None)
        seconds, self._unsaved = SAVE_SECONDS if self._unsaved else 0.3, 0
        thread = threading.Thread(target=self._reap, args=(process, conn, seconds), daemon=True)
        thread.start()
        self._ending = [t for t in self._ending if t.is_alive()] + [thread]
        self._set_state(UNLOADED)

    @staticmethod
    def _reap(process, conn, seconds: float) -> None:
        process.join(seconds)
        if process.is_alive():
            process.kill()
            process.join(2)
        conn.close()

    def _set_state(self, state: str) -> None:
        self.state = state
        self.state_changed.emit(state)

    def _submit(self, *request) -> int:
        job = next(self._ids)
        self._jobs[job] = (request[0], job, *request[1:])
        self.load()
        self._outbox.put(self._jobs[job])
        return job

    def dictate(self, samples: bytes, language: str, e2e: bool, audio_path: str | None) -> int:
        """Recognise int16 mono 16 kHz audio."""
        return self._submit("dictate", samples, language, e2e, audio_path)

    def preview(self, samples: bytes, language: str, e2e: bool) -> int:
        """Recognise a part of a running recording, only if the engine is free. Returns 0 if it is not.

        Such a request is not a job: nobody waits for it and it is not repeated after a crash.
        """
        if self.state != READY or self._jobs:
            return 0
        job = next(self._ids)
        self._outbox.put(("preview", job, samples, language, e2e))
        return job

    def transcribe(self, path: str, language: str, e2e: bool) -> int:
        """Recognise an audio or video file."""
        return self._submit("file", path, language, e2e)

    def run_bench(self) -> int:
        """Measure the speed."""
        return self._submit("bench")

    def cancel(self, job: int) -> None:
        """Stop a file transcription."""
        if job in self._jobs and self._conn:
            self._outbox.put(("cancel", job))

    def _on_message(self, generation: int, message: tuple) -> None:
        if generation != self._generation:
            return
        kind, *data = message
        if kind == "loaded":
            self.device, self.load_seconds = data[0], data[1]
            log.info("Model loaded on %s in %.1f s, warm-up %.2f s", *data)
            self._set_state(READY)
        elif kind in ("gpu_failed", "gone", "fatal"):
            self._restart(kind, data[0] if data else "")
        elif kind == "saved":
            self._unsaved = max(0, self._unsaved - 1)
        elif kind in ("progress", "partial"):
            getattr(self, kind).emit(*data)
        else:
            request = self._jobs.pop(data[0], None)
            if kind == "result" and request and request[-1] and data[1]:
                self._unsaved += 1
            self._retried.discard(data[0])
            signal = {"error": self.failed}.get(kind) or getattr(self, kind)
            signal.emit(*(data[1:] if kind == "bench" else data))

    def _restart(self, kind: str, reason: str) -> None:
        """The engine died. On the GPU move to the CPU when its model is there, else try each request once more."""
        can_move = self.device == "gpu" and not self.gpu_only
        loading = self.state == LOADING
        if kind == "gone" and self._process is not None:
            self._process.join(0.5)  # The pipe closes a moment before the process is over.
            code = self._process.exitcode
            if reason := trouble.explain(code):
                kind = "fatal"  # The same would happen again.
            log.error("Exit code of the engine: %s", code if code is None or code < 0 else hex(code))
        log.error("Engine stopped (%s) on %s: %s", kind, self.device, reason)
        if not can_move and kind == "gpu_failed":
            problem = gpu_problem(gpu_info())
            reason = problem or tr("Ошибка видеокарты")
        self.unload()
        if can_move:
            self._gpu_error = reason or "crash"
            self.fallback.emit(tr("Ошибка видеокарты"))
        else:
            if not self._jobs and (kind != "gone" or loading):
                self.broken.emit(reason or tr("Модуль распознавания остановился"))
            for job in list(self._jobs):
                if job in self._retried or kind in ("fatal", "gpu_failed"):
                    self._retried.discard(job)
                    del self._jobs[job]
                    self.failed.emit(job, reason or tr("Модуль распознавания остановился"))
                else:
                    self._retried.add(job)
        if self._jobs:
            self.load()
            for request in list(self._jobs.values()):
                self._outbox.put(request)
