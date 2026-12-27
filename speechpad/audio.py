"""Microphone recording into RAM (16 kHz mono int16) and short signals.

NumPy is not imported here: recording needs only bytes, and the window of the app must start light.
"""

import logging
import math
import os
import sys
import threading
import wave
from pathlib import Path

from speechpad.i18n import tr
from speechpad.paths import data_dir

log = logging.getLogger(__name__)
RATE = 16_000
CLOSE_SECONDS = 1.5  # A driver that does not let go of the microphone must not stop the window.
HEARD = 0.25  # Loudness of a quiet voice.


def loudness(block) -> float:
    """Return how loud int16 samples are, from 0 to 1."""
    samples = memoryview(block)
    volume = math.sqrt(math.sumprod(samples, samples) / len(samples)) / 32768 + 1e-7
    return min(1.0, max(0.0, (20 * math.log10(volume) + 60) / 50))


def heard(samples: memoryview) -> bool:
    """Whether something louder than the noise of the room was recorded."""
    size = RATE // 20
    return any(loudness(samples[i : i + size]) > HEARD for i in range(0, len(samples) - size + 1, size))


class MicrophoneError(RuntimeError):
    """The microphone cannot be opened."""


def _sounddevice():
    import sounddevice

    return sounddevice


def microphones(refresh: bool = False) -> list[str]:
    """Return the names of the input devices."""
    if os.environ.get("SPEECHPAD_FAKE_MIC"):
        return ["Test microphone"]
    try:
        sd = _sounddevice()
        if refresh:  # PortAudio sees new devices only after a restart.
            sd._terminate()
            sd._initialize()
        return list(dict.fromkeys(d["name"] for d in sd.query_devices() if _usable(sd, d)))
    except Exception:
        log.exception("Cannot list microphones")
        return []


def _usable(sd, device) -> bool:
    if device["max_input_channels"] < 1:
        return False
    # Windows lists every device once per sound system; WASAPI has the full names.
    return sys.platform != "win32" or sd.query_hostapis(device["hostapi"])["name"] == "Windows WASAPI"


def find_device(sd, name: str) -> int | None:
    """Return the index of an input device, `None` for the default one."""
    if name:
        for index, device in enumerate(sd.query_devices()):
            if device["name"] == name and _usable(sd, device):
                return index
        log.warning("Microphone %s is missing, using the default one", name)
    for api in sd.query_hostapis():
        if api["name"] == "Windows WASAPI" and api["default_input_device"] >= 0:
            return api["default_input_device"]
    return None


class Recorder:
    """Records until stopped. The device is open only while recording."""

    def __init__(self):
        self._stream = None
        self._closing: threading.Thread | None = None
        self._blocks: list[bytes] = []
        self._total_samples = 0
        self._lock = threading.Lock()  # The sound card adds blocks from its own thread.
        self._failed = threading.Event()
        self.level = 0.0

    @property
    def active(self) -> bool:
        """Whether a recording is running."""
        return self._stream is not None

    @property
    def lost(self) -> bool:
        """Whether the device disappeared during the recording."""
        return self._failed.is_set()

    @property
    def ended(self) -> str:
        """How the background program has finished the recording: `end`, `cancel` or nothing."""
        end = getattr(self._stream, "end", "")
        return "" if end == "lost" else end

    @property
    def seconds(self) -> float:
        """Length of the current recording."""
        return self._total_samples / RATE

    def tail(self, begin: int, limit: int) -> tuple[memoryview, int]:
        """Return what was recorded since the sample `begin`, `limit` samples at most, and where that starts."""
        with self._lock:
            first = max(begin, self._total_samples - limit)
            wanted, found, count = self._total_samples - first, 0, 0
            while found < wanted:
                count += 1
                found += len(self._blocks[-count]) // 2
            blocks = self._blocks[-count:] if count else []
        return _samples(blocks)[found - wanted :], first

    def start(self, name: str = "") -> None:
        """Open the microphone. Raises `MicrophoneError`."""
        self._take()
        self._failed.clear()
        if fake := os.environ.get("SPEECHPAD_FAKE_MIC"):
            self._stream = _FakeStream(fake, self._add)
            return
        try:
            if self._closing is not None and self._closing.is_alive():
                raise RuntimeError("The driver still holds the microphone of the last recording")
            sd = _sounddevice()
            extra = sd.WasapiSettings(auto_convert=True) if sys.platform == "win32" else None
            self._stream = sd.RawInputStream(
                RATE,
                blocksize=RATE // 20,
                device=find_device(sd, name),
                channels=1,
                dtype="int16",
                extra_settings=extra,
                callback=lambda data, *_: self._add(data),
                finished_callback=self._failed.set,
            )
            self._stream.start()
        except Exception as error:
            self._stream = None
            log.exception("Microphone failed")
            raise MicrophoneError(tr("Микрофон недоступен. Проверьте подключение и доступ в Windows.")) from error

    def adopt(self, source) -> None:
        """Go on with a recording that the background program has started (`speechpad.win.tray.Handoff`)."""
        self._take()
        self._failed.clear()
        self._stream = source
        source.start(self._add, self._failed.set)

    def _add(self, data) -> None:
        """Keep a copy of a block of int16 samples: the buffer of the sound card is used again."""
        block = bytes(data)
        with self._lock:
            self._blocks.append(block)
            self._total_samples += len(block) // 2
        self.level = loudness(memoryview(block).cast("h"))

    def _take(self) -> list[bytes]:
        """Return the recorded blocks and forget them."""
        with self._lock:
            blocks, self._blocks, self._total_samples = self._blocks, [], 0
        self.level = 0.0
        return blocks

    def stop(self) -> memoryview:
        """Close the microphone and return the samples."""
        stream, self._stream = self._stream, None
        if stream is not None:
            self._closing = threading.Thread(target=self._close, args=(stream,), daemon=True)
            self._closing.start()
            self._closing.join(CLOSE_SECONDS)
            if self._closing.is_alive():
                log.warning("The driver does not let go of the microphone")
        return _samples(self._take())

    @staticmethod
    def _close(stream) -> None:
        try:
            stream.stop()
            stream.close()
        except Exception:
            log.exception("Microphone did not close cleanly")


def _samples(blocks: list[bytes]) -> memoryview:
    """Join blocks into int16 samples. `.obj` of the result is the bytes themselves, without another copy."""
    return memoryview(b"".join(blocks)).cast("h")


class _FakeStream:
    """Plays a WAV file as if it came from a microphone. Used by the automatic tests."""

    def __init__(self, path: str, add):
        with wave.open(path) as file:
            add(file.readframes(file.getnframes()))

    def stop(self) -> None:
        """Nothing to stop."""

    close = stop


def _tone(path: Path, notes: list[int]) -> None:
    import numpy as np

    parts = []
    for note in notes:
        t = np.arange(int(0.07 * 44100)) / 44100
        fade = np.minimum(1, np.minimum(t, t[::-1]) / 0.012)
        parts.append(np.sin(2 * np.pi * note * t) * fade * 0.22)
    with wave.open(str(path), "wb") as file:
        file.setparams((1, 2, 44100, 0, "NONE", ""))
        file.writeframes((np.concatenate(parts) * 32767).astype(np.int16).tobytes())


def signal(kind: str) -> None:
    """Play the short `start` or `stop` signal without waiting for it."""
    if sys.platform != "win32":
        return
    import winsound

    path = data_dir() / f"{kind}.wav"
    try:
        if not path.exists():
            _tone(path, {"start": [660, 880], "stop": [880, 660]}[kind])
        winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except Exception:
        log.exception("Signal was not played")
