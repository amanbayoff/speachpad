"""Plays an audio or video file from any second. Nothing runs while it is silent."""

import logging
import threading

from speechpad.audio import RATE

log = logging.getLogger(__name__)
_BLOCK = RATE // 10


def _open_output():
    import sounddevice

    stream = sounddevice.OutputStream(RATE, channels=1, dtype="float32", blocksize=0, latency="high")
    stream.start()
    return stream


class Player:
    """One file at a time. The sound is decoded while it plays, so a long film takes no memory."""

    def __init__(self, output=_open_output):
        self._output = output
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.path = ""
        self.position = 0.0
        self.failed = False

    @property
    def playing(self) -> bool:
        """Whether a file plays now."""
        return self._thread is not None and self._thread.is_alive()

    def play(self, path: str, start: float = 0.0) -> None:
        """Play a file from the second `start`."""
        self.pause()
        self.path, self.position, self.failed = path, max(0.0, start), False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(path, self.position, self._stop), daemon=True)
        self._thread.start()

    def pause(self) -> None:
        """Stop and remember the place."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2)
            self._thread = None

    def stop(self) -> None:
        """Stop and forget the file."""
        self.pause()
        self.path, self.position = "", 0.0

    def _run(self, path: str, start: float, stop: threading.Event) -> None:
        import numpy as np

        from speechpad.engine.media import decode

        try:
            stream = self._output()
        except Exception:
            log.exception("No sound output")
            self.failed = True
            return
        played = 0
        try:
            for block in decode(path, start):
                for begin in range(0, len(block), _BLOCK):
                    if stop.is_set():
                        return
                    part = block[begin : begin + _BLOCK]
                    stream.write(np.ascontiguousarray(part, dtype=np.float32).reshape(-1, 1))
                    played += len(part)
                    if not stop.is_set():
                        self.position = start + played / RATE
        except Exception:
            log.exception("Playback failed")
            self.failed = True
        finally:
            try:
                stream.abort() if stop.is_set() else stream.stop()
                stream.close()
            except Exception:
                log.exception("The sound output did not close cleanly")
