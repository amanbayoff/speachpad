"""The app side of the engine: starts and stops the process and keeps requests through a restart."""

import itertools
import logging
import multiprocessing as mp
import queue
import threading

import psutil
from PySide6.QtCore import QObject, QTimer, Signal

from speechpad import packs, trouble
from speechpad.engine import start
from speechpad.engine.gpu import gpu_info, gpu_problem
from speechpad.i18n import tr

log = logging.getLogger(__name__)
SAVE_SECONDS = 60  # The longest time to wait for a recording that is being written. An hour of speech takes 30.
HUNG_SAVE_SECONDS = 10  # The same when the process hangs: it never ends by itself and keeps its memory.
# When the engine counts as hung. A slow one uses the processor or reads its model from the disk, a hung one does nothing.
TICK_MS = 1000
IDLE_SECONDS = 20.0  # Without any sign of work while somebody waits for a text.
LOAD_SECONDS = 180.0  # The same while the model is loading: an antivirus may look through the files first.
FILE_SECONDS = 90.0  # The same while a file is read: it may lie on a slow disk or in the network.
WORK_SECONDS = 60.0  # One piece of speech may take so long, and this much more for the speed of the computer:
WORK_FACTOR = 30.0  # so many times the usual time of the piece.
PIECE_SECONDS = 24.0  # The longest piece the engine works on at once.
_ACTIVE, _FAULTS = 0.05, 50  # Seconds of the processor and pages of memory in one tick that mean work.
HUNG = "hung"

UNLOADED, LOADING, READY = "unloaded", "loading", "ready"


class Pulse:
    """Tells a slow engine from a hung one. It is asked once per tick, and only while somebody waits for a text."""

    def __init__(self):
        self.speed = 0.3  # The slowest seen so far: seconds of work for one second of speech.
        self._seen: tuple[int, float, int] | None = None
        self.heard()

    def heard(self) -> None:
        """The engine has said something, or its work has just begun."""
        self.idle = self.work = 0.0

    def measured(self, seconds: float, took: float) -> None:
        """Learn how fast this computer is. A very short text says little about that."""
        self.speed = min(5.0, max(self.speed, took / max(seconds, 3.0)))

    @staticmethod
    def _look(pid: int) -> tuple[int, float, int] | None:
        try:
            process = psutil.Process(pid)
            times = process.cpu_times()
            return pid, times.user + times.system, getattr(process.memory_info(), "num_page_faults", 0)
        except psutil.Error:
            return None

    def stopped(self, pid: int | None, seconds: float, idle: float) -> bool:
        """Count one tick. `seconds` is the length of the piece, `idle` how long nothing may happen at all.

        Only ticks count and not the clock: a computer that has slept did not hang.
        """
        now, before = self._look(pid) if pid else None, self._seen
        self._seen = now
        self.work += TICK_MS / 1000
        same = now and before and now[0] == before[0]
        if same and now[1] - before[1] < _ACTIVE and now[2] - before[2] < _FAULTS:
            self.idle += TICK_MS / 1000
        else:
            self.idle = 0.0
        return self.idle >= idle or self.work >= WORK_SECONDS + WORK_FACTOR * self.speed * seconds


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
    saved = Signal(str)  # A recording was written, or it could not be.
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
        self._awaited: dict[int, float] = {}  # Dictations the engine works on, also those nobody wants any more.
        self._forgotten: dict[int, str | None] = {}  # Those of them, with the path of the recording.
        self._pulse = Pulse()
        self._timer = QTimer(self, interval=TICK_MS, timeout=self._look_after)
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
        self._give_up(list(self._jobs), tr("Модуль распознавания остановился"))  # Nobody may wait forever.
        if wait:
            for thread in self._ending:
                thread.join()

    def _give_up(self, jobs: list[int], reason: str) -> None:
        for job in jobs:
            self._retried.discard(job)
            if self._jobs.pop(job, None):
                self.failed.emit(job, reason)

    def _end_process(self, hung: bool = False) -> None:
        self._generation += 1
        self._awaited.clear()
        self._forgotten.clear()
        self._timer.stop()
        process, conn = self._process, self._conn
        self._process = self._conn = None
        self._outbox.put(None)
        seconds, self._unsaved = (HUNG_SAVE_SECONDS if hung else SAVE_SECONDS) if self._unsaved else 0.3, 0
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
        job = self._submit("dictate", samples, language, e2e, audio_path)
        if job in self._jobs:
            self._await(job)
        return job

    def _await(self, job: int) -> None:
        if not self._awaited:
            self._pulse.heard()
        self._awaited[job] = min(PIECE_SECONDS, len(self._jobs[job][2]) / 32_000)
        if not self._timer.isActive():
            self._timer.start()

    def forget(self, job: int) -> None:
        """Nobody wants the text of a dictation any more. The engine is still watched: it may hang."""
        if request := self._jobs.pop(job, None):
            self._forgotten[job] = request[-1]
        self._retried.discard(job)

    def _look_after(self) -> None:
        reads = any(request[0] == "file" for request in self._jobs.values())
        idle = LOAD_SECONDS if self.state == LOADING else FILE_SECONDS if reads else IDLE_SECONDS
        # Loading is judged only by its signs of work: a slow disk may need minutes.
        longest = PIECE_SECONDS if reads else max(self._awaited.values(), default=0.0)
        if self.state == LOADING:
            self._pulse.work = 0.0
        if self._pulse.stopped(self.pid, longest, idle):
            self._restart(HUNG, tr("модуль распознавания не отвечает"))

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
        self._pulse.heard()
        if kind == "alive":
            return
        if kind == "loaded":
            self.device, self.load_seconds = data[0], data[1]
            log.info("Model loaded on %s in %.1f s, warm-up %.2f s", *data)
            self._set_state(READY)
        elif kind in ("gpu_failed", "gone", "fatal"):
            self._restart(kind, data[0] if data else "")
        elif kind == "saved":
            self._unsaved = max(0, self._unsaved - 1)
            self.saved.emit(data[0] if data else "")
        elif kind in ("progress", "partial"):
            getattr(self, kind).emit(*data)
        else:
            request = self._jobs.pop(data[0], None)
            self._awaited.pop(data[0], None)
            if not self._awaited:
                self._timer.stop()
            if kind == "result":
                self._pulse.measured(data[2], data[3])
                path = request[-1] if request else self._forgotten.pop(data[0], None)
                if path and data[1]:  # The recording follows, also when nobody wants the text any more.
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
        if self._process is not None:
            self._end_process(kind == HUNG)
        if can_move:
            self._gpu_error = reason or "crash"
            self.fallback.emit(tr("Ошибка видеокарты"))
            if kind == HUNG:
                self._retried.update(job for job, request in self._jobs.items() if request[0] == "dictate")
        else:
            if not self._jobs and (kind not in ("gone", HUNG) or loading):
                self.broken.emit(reason or tr("Модуль распознавания остановился"))
            # A file behind a dictation is not to blame that the engine hangs: only the dictation has a last chance.
            dictated = kind == HUNG and any(request[0] == "dictate" for request in self._jobs.values())
            lost = []
            for job, request in list(self._jobs.items()):
                if kind in ("fatal", "gpu_failed") or job in self._retried:
                    lost.append(job)
                elif not dictated or request[0] == "dictate":
                    self._retried.add(job)
            self._give_up(lost, reason or tr("Модуль распознавания остановился"))
        if self._jobs:
            self.load()
            for request in sorted(self._jobs.values(), key=lambda request: request[0] != "dictate"):
                self._outbox.put(request)
                if request[0] == "dictate":
                    self._await(request[1])
