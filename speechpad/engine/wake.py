"""The app side of the wake phrase: starts and stops the listening process."""

import logging
import multiprocessing as mp
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from speechpad import wake_words
from speechpad.paths import assets, data_dir

log = logging.getLogger(__name__)
FOLDER = "wake"  # Inside the folder of the models.


class Listener(QObject):
    """All signals arrive in the thread of the app."""

    detected = Signal()
    silence = Signal()
    nothing = Signal()
    problem = Signal(str)  # `microphone` (it is tried again) or `failed` (the process is gone).
    _message = Signal(int, object)

    def __init__(self, models: str, log_path: str | None = None):
        super().__init__()
        self._folder, self._log_path = Path(models) / FOLDER, log_path
        self._context = mp.get_context("spawn")
        self._process = self._conn = None
        self._config: tuple | None = None
        self._generation = 0  # Messages of a process that was already stopped are ignored.
        self._mode = "listen"
        self._message.connect(self._on_message)

    @property
    def running(self) -> bool:
        """Whether the listening process exists."""
        return self._process is not None

    @property
    def pid(self) -> int | None:
        """Process id of the listener, if it runs."""
        return self._process.pid if self._process else None

    def start(self, phrase: str, microphone: str) -> None:
        """Listen for a phrase. Raises `ValueError` or `OSError` when it cannot be done."""
        config = (phrase, microphone)
        if self._process is not None and config == self._config:
            return
        self.stop()
        keywords = data_dir() / "wake_keywords.txt"
        keywords.write_text(wake_words.keywords(phrase, wake_words.pieces(self._folder / "bpe.model")), "utf-8")
        ours, theirs = self._context.Pipe()
        from speechpad.engine.listener import main as listener_main  # numpy is not needed before.

        self._process = self._context.Process(
            target=listener_main,
            args=(
                theirs,
                str(self._folder),
                str(keywords),
                str(assets() / "silero_vad.onnx"),
                microphone,
                self._log_path,
            ),  # fmt: skip
            daemon=True,
        )
        self._process.start()
        theirs.close()
        self._conn, self._config = ours, config
        self._generation += 1
        threading.Thread(target=self._read, args=(ours, self._generation), daemon=True).start()
        if self._mode != "listen":
            self._send(self._mode)

    def stop(self) -> None:
        """End the process: the microphone is free and the memory returns to the system."""
        if self._process is None:
            return
        self._generation += 1
        process, conn = self._process, self._conn
        self._process = self._conn = self._config = None
        try:
            conn.send("quit")
        except OSError:
            pass
        process.join(1)
        if process.is_alive():
            process.kill()
            process.join(2)
        conn.close()

    def set_mode(self, mode: str) -> None:
        """`listen` for the phrase, `follow` what is said after it, or `pause`."""
        if mode != self._mode or mode == "follow":
            self._mode = mode
            self._send(mode)

    def _send(self, mode: str) -> None:
        if self._conn is not None:
            try:
                self._conn.send(mode)
            except OSError:
                pass  # The reader notices the same.

    def _read(self, conn, generation: int) -> None:
        try:
            while True:
                self._message.emit(generation, conn.recv())
        except (EOFError, OSError):
            self._message.emit(generation, ("gone",))
        except RuntimeError:  # The app is closing and the Qt object is gone.
            pass

    def _on_message(self, generation: int, message: tuple) -> None:
        if generation != self._generation:
            return
        kind = message[0]
        if kind == "detected":
            self.detected.emit()
        elif kind == "silence":
            self.silence.emit()
        elif kind == "nothing":
            self.nothing.emit()
        elif kind == "problem":
            self.problem.emit(message[1])
        elif kind in ("failed", "gone"):
            log.error("Wake listener stopped: %s", message[1:])
            self.stop()
            self.problem.emit("failed")
