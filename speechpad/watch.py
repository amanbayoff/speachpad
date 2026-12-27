"""Leaves a trace of what otherwise disappears without a word: a frozen window and a crash inside a library.

The traces go to `crash.log`. The watching thread sleeps while the program is idle.
"""

import faulthandler
import logging
import threading
import time
from pathlib import Path

from speechpad.paths import data_dir

log = logging.getLogger(__name__)
LIMIT = 6.0  # Seconds without an answer after which the place in the code is written down.
MOST = 5  # Traces in one run.
QUIET = 3  # Seconds without events after which the thread goes to sleep.
_file = None


def start_log(path: Path | str, process: str) -> None:
    """Write the log of a process. A full disk or a file nobody may write must not stop the program."""
    try:
        handler: logging.Handler = logging.FileHandler(path, encoding="utf-8")
    except OSError:
        handler = logging.NullHandler()
    layout = f"%(asctime)s %(levelname)s {process}: %(message)s"
    logging.basicConfig(handlers=[handler], level=logging.INFO, format=layout)


def crash_log():
    """Open the file for the traces and let Python write there when a library crashes. Used by every process."""
    global _file
    if _file is None:
        path = data_dir() / "crash.log"
        try:
            fresh = not path.exists() or path.stat().st_size < 1_000_000
            _file = path.open("a" if fresh else "w", encoding="utf-8")
        except OSError:  # Another process holds it, or the disk is full: the program matters more.
            return None
        faulthandler.enable(_file)
    return _file


class Watch:
    """Notices that the event loop of the window does not come back."""

    def __init__(self, dispatcher, limit: float = LIMIT):
        self._limit = limit
        self._busy, self._turn = False, 0
        self._wake = threading.Event()
        self.frozen = 0  # How often it happened.
        self._output = crash_log()
        dispatcher.awake.connect(self._awake)
        dispatcher.aboutToBlock.connect(self._rest)
        threading.Thread(target=self._run, daemon=True, name="watch").start()

    def _awake(self) -> None:
        self._busy = True
        self._turn += 1
        if not self._wake.is_set():
            self._wake.set()

    def _rest(self) -> None:
        self._busy = False

    def _run(self) -> None:
        while True:
            self._wake.wait()
            quiet, seen, since = 0, -1, 0.0
            while quiet < QUIET or since:
                busy, turn = self._busy, self._turn
                if since and not (busy and turn == seen):  # The loop goes on.
                    self._answered(time.monotonic() - since)
                    since = 0.0
                if busy and not since:
                    seen, since = turn, time.monotonic()
                    # A thread without Python code writes the trace: it works even if the frozen code holds the GIL.
                    if self._output and self.frozen < MOST:
                        faulthandler.dump_traceback_later(self._limit, file=self._output)
                quiet = 0 if busy else quiet + 1
                time.sleep(min(1.0, self._limit / 3))
            self._wake.clear()

    def _answered(self, seconds: float) -> None:
        faulthandler.cancel_dump_traceback_later()
        if seconds > self._limit:
            self.frozen += 1
            log.warning("The window did not answer for about %.0f s, see crash.log", seconds)
