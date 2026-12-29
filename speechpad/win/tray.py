"""The background program `speechpad-tray.exe` (its source is in `tray/`).

It keeps the icon and the hotkeys while SpeechPad itself is closed. When a hotkey is pressed it turns the microphone on
at once, starts SpeechPad and hands the running recording over through a pipe. Only one of the two holds the hotkeys.
Esc stays with the background program until its recording ends, so that a press at the moment of the handoff counts.
The hotkeys for the last text, the selected text, the menu and its actions only start SpeechPad, without the microphone.

Messages are single packets whose first byte is the kind. From the background program: `S` how the recording began
(JSON), `P` sound, `E` ended by the person, `C` cancelled, `L` microphone lost, `K` the hotkeys are free, `Q` quit.
To it: `R` ready to take over, `X` no more sound is needed.
"""

import ctypes
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from speechpad.updater import clean_environment
from speechpad.win.hotkey import ACTION, ACTION_NAME, SLOTS

log = logging.getLogger(__name__)
NAME = "speechpad-tray.exe"
ARGUMENT = "--handoff"
_PIPE = r"\\.\pipe\SpeechPad-handoff-"
_TOKEN = re.compile(r"[0-9a-f]{32}")
_LARGEST = 32_768  # Of one message.
_MOST = 3700 * 32_000  # Bytes of a whole recording: a little more than the hour that both programs allow.
_CLASS, _LEAVE = "SpeechPadTray", 0x8002
JOIN_SECONDS = 5.0
STOP_SECONDS = 1.5
START_SECONDS = 10.0


def program() -> Path | None:
    """The background program next to the installed SpeechPad."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    path = Path(sys.executable).with_name(NAME)
    return path if path.exists() else None


def token(arguments: list[str]) -> str:
    """Return the name of a waiting recording from the command line. Nothing else may become a part of a path."""
    if ARGUMENT in arguments[:-1]:
        value = arguments[arguments.index(ARGUMENT) + 1]
        if _TOKEN.fullmatch(value):
            return value
    return ""


def dismiss(seconds: float = 3.0) -> None:
    """Ask the background program to go: this one has the icon and the hotkeys now."""
    if sys.platform != "win32":
        return
    user = ctypes.windll.user32
    user.FindWindowW.restype = wintypes.HWND
    end = time.monotonic() + seconds
    while (window := user.FindWindowW(_CLASS, None)) and time.monotonic() < end:
        answer = ctypes.c_size_t()
        user.SendMessageTimeoutW(wintypes.HWND(window), _LEAVE, 0, 0, 2, 500, ctypes.byref(answer))
        if answer.value == 2:  # It still records and waits for its own SpeechPad.
            return
        time.sleep(0.02)


class Handoff:
    """A recording that the background program has started. `Recorder` uses it like a sound card."""

    def __init__(self, conn):
        self._conn = conn
        self._ended = threading.Event()
        self._size = 0
        self._add = self._lost = None
        self.end = ""  # `end`, `cancel` or `lost` when the background program has finished the recording.
        self.quit = False
        self.slot, self.window, self.held, self.state = "hotkey", 0, False, ""
        self.blocks: list[bytes] = []
        self._free = False

    def join(self, seconds: float = JOIN_SECONDS) -> bool:
        """Take the hotkeys over and read what was recorded so far. Returns False when nobody is there."""
        limit = time.monotonic() + seconds
        try:
            self._conn.send_bytes(b"R")
            while not (self._free and self.state):
                if not self._conn.poll(max(0.0, limit - time.monotonic())):
                    raise OSError("The background program does not answer")
                self._read()
        except (EOFError, OSError, ValueError) as error:
            log.warning("The recording was not taken over: %s", error)
            self.close()
            return False
        return True

    def _read(self) -> None:
        message = self._conn.recv_bytes(_LARGEST)
        kind, content = message[:1], message[1:]
        if kind == b"P":
            self._size += len(content)
            if len(content) % 2 or self._size > _MOST:
                raise ValueError("Bad sound")
            if self._add:
                self._add(content)
            else:
                self.blocks.append(content)
        elif kind == b"S":
            self._header(content)
        elif kind == b"K":
            self._free = True
        elif kind == b"Q":
            self.quit = True
        elif kind in (b"E", b"C", b"L"):
            self.end = {b"E": "end", b"C": "cancel", b"L": "lost"}[kind]
            self._ended.set()

    def _header(self, content: bytes) -> None:
        try:
            data = json.loads(content)
            slot, window, held, state = (data[key] for key in ("slot", "window", "held", "state"))
        except (ValueError, KeyError, TypeError, RecursionError) as error:
            raise ValueError("Bad header") from error
        known = isinstance(slot, str) and (
            slot in SLOTS or slot.startswith(ACTION) and ACTION_NAME.fullmatch(slot.removeprefix(ACTION))
        )
        if not known or state not in ("recording", "failed", "paste", "selected", "menu", "action"):
            raise ValueError("Bad header")
        if type(window) is not int or abs(window) >= 2**63 or type(held) is not bool:
            raise ValueError("Bad header")
        self.slot, self.window, self.held, self.state = slot, window, held, state

    def start(self, add, lost) -> None:
        """Give the sound to `add`, first what has come already, then the rest from a thread."""
        for block in self.blocks:
            add(block)
        self.blocks = []
        self._add, self._lost = add, lost
        if not self.end:
            threading.Thread(target=self._listen, daemon=True, name="handoff").start()

    def _listen(self) -> None:
        try:
            while not self.end:
                self._read()
        except (EOFError, OSError, ValueError) as error:
            if not self._ended.is_set():
                log.warning("The background program ended in the middle of a recording: %s", error)
                self.end = "lost"
                self._ended.set()
        if self.end == "lost":
            self._lost()

    def stop(self) -> None:
        """Turn the microphone off and wait for the last sound."""
        try:
            self._conn.send_bytes(b"X")
        except OSError:
            return
        if self._add:
            self._ended.wait(STOP_SECONDS)

    def close(self) -> None:
        """Let the background program end."""
        try:
            self._conn.close()
        except OSError:
            pass


def join(name: str) -> Handoff | None:
    """Connect to the background program that waits under a name."""
    if sys.platform != "win32" or not _TOKEN.fullmatch(name):
        return None
    from multiprocessing.connection import Client

    try:
        handoff = Handoff(Client(_PIPE + name, family="AF_PIPE"))
    except OSError as error:
        log.warning("Nobody waits with a recording: %s", error)
        return None
    return handoff if handoff.join() else None


class Successor(QObject):
    """Starts the background program and lets it take over at the very moment when this one is ready to end."""

    ready = Signal(bool)

    def __init__(self):
        super().__init__()
        self._process: subprocess.Popen | None = None
        self.failed = False  # It does not start here: the usual icon stays.

    @property
    def available(self) -> bool:
        """Whether SpeechPad may leave the icon to the background program."""
        return not self.failed and program() is not None

    @property
    def waiting(self) -> bool:
        """Whether it was started and has not taken over yet."""
        return self._process is not None

    def prepare(self) -> None:
        """Start it. `ready` says whether it waits for `go`."""
        path = program()
        try:
            self._process = subprocess.Popen(
                [str(path), "--standby"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=clean_environment(),
            )
        except OSError:  # Deleted or blocked by an antivirus.
            log.exception("The background program does not start")
            self.failed = True
            self.ready.emit(False)
            return
        threading.Thread(target=self._wait, args=(self._process,), daemon=True, name="successor").start()

    def _wait(self, process: subprocess.Popen) -> None:
        timer = threading.Timer(START_SECONDS, process.kill)
        timer.daemon = True
        timer.start()
        good = process.stdout.readline().strip() == b"ready"
        timer.cancel()
        if not good:
            log.error("The background program did not get ready, exit code %s", process.wait())
            self.failed = True
            self._process = None
        try:
            self.ready.emit(good)
        except RuntimeError:  # The program is closing.
            pass

    def go(self) -> bool:
        """Let it take the icon and the hotkeys. They must be free."""
        process, self._process = self._process, None
        return self._tell(process, b"go\n")

    def dismiss(self) -> None:
        """It is not needed: somebody uses the program again."""
        process, self._process = self._process, None
        if process is not None:
            self._tell(process, b"no\n")

    @staticmethod
    def _tell(process: subprocess.Popen, word: bytes) -> bool:
        try:
            process.stdin.write(word)
            process.stdin.close()
            return process.poll() is None
        except OSError:
            return False


def keep_clipboard() -> None:
    """Leave in the clipboard what this program has put there. Without this it disappears together with the program."""
    if os.name == "nt":
        ctypes.windll.ole32.OleFlushClipboard()
