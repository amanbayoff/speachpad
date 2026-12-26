"""The listening process: waits for the wake phrase. Everything stays on this computer.

It costs almost nothing in a quiet room: only the loudness of each block is measured. Speech detection starts
when something is louder than the room, and the keyword model only when that is speech.
No Qt and no recognition model here.
"""

import logging
import os
import queue
import sys
import threading
import time
import wave
from collections import deque
from pathlib import Path

import numpy as np

from speechpad.audio import RATE, find_device

log = logging.getLogger("wake")

BLOCK = RATE // 5  # 200 ms: half as many wake-ups as with 100 ms, for 0.1 s of delay.
QUIETEST = 0.004  # Below this loudness (-48 dB) nothing is speech, however quiet the room is.
ABOVE_ROOM = 2.5  # How much louder than the noise of the room a voice is.


def _blocks(seconds: float) -> int:
    return round(seconds * RATE / BLOCK)


PREROLL = _blocks(0.8)  # Kept from before the speech was noticed: the first sound of the phrase must not be cut.
HANGOVER = _blocks(0.8)  # Without speech after which the keyword model stops.
END_OF_SPEECH = _blocks(2.0)  # Silence that ends what is dictated after the phrase.
NOTHING_SAID = _blocks(6.0)  # Without any speech after which the dictation is given up.
SETTLE = _blocks(0.6)  # Right after the phrase (its end, the start signal): not taken for the dictation.
RETRY = 5.0  # Seconds between two attempts to open a microphone that does not work.


class Spotter:
    """The keyword model."""

    def __init__(self, folder: Path, keywords: Path):
        import sherpa_onnx

        part = "epoch-12-avg-2-chunk-16-left-64"
        self._spotter = sherpa_onnx.KeywordSpotter(
            tokens=str(folder / "tokens.txt"),
            encoder=str(folder / f"encoder-{part}.int8.onnx"),
            decoder=str(folder / f"decoder-{part}.onnx"),
            joiner=str(folder / f"joiner-{part}.int8.onnx"),
            keywords_file=str(keywords),
            num_threads=1,
        )
        self._stream = self._spotter.create_stream()

    def accept(self, samples: np.ndarray) -> bool:
        """Take float32 samples; True when the phrase ended in them."""
        self._stream.accept_waveform(RATE, samples)
        while self._spotter.is_ready(self._stream):
            self._spotter.decode_stream(self._stream)
            if self._spotter.get_result(self._stream):
                self.reset()
                return True
        return False

    def reset(self) -> None:
        """Forget what was heard."""
        self._stream = self._spotter.create_stream()


class Speech:
    """Silero VAD: whether a block is a voice and not only noise."""

    def __init__(self, model: Path):
        import sherpa_onnx

        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = str(model)
        config.silero_vad.threshold = 0.4
        config.silero_vad.min_silence_duration = 0.2
        config.silero_vad.min_speech_duration = 0.1
        config.sample_rate = RATE
        self._vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=10)

    def __call__(self, samples: np.ndarray) -> bool:
        self._vad.accept_waveform(samples)
        while not self._vad.empty():  # The pieces themselves are not needed.
            self._vad.pop()
        return self._vad.is_speech_detected()

    def reset(self) -> None:
        """Start anew after a gap in the sound."""
        self._vad.reset()


class Ear:
    """Decides what each block of sound means. `spotter` and `speech` are the two models."""

    def __init__(self, spotter, speech):
        self._spotter, self._speech = spotter, speech
        self._before: deque[np.ndarray] = deque(maxlen=PREROLL)
        self._floor = QUIETEST
        self.listen()

    def listen(self) -> None:
        """Wait for the phrase."""
        self.mode = "listen"
        self._clear()

    def follow(self) -> None:
        """Watch for the end of what is said after the phrase."""
        self.mode = "follow"
        self._clear()
        self._age = self._quiet = 0
        self._said = False

    def pause(self) -> None:
        """Ignore everything."""
        self.mode = "pause"
        self._clear()

    def _clear(self) -> None:
        self._before.clear()
        self._active = 0  # Blocks left until the keyword model stops.
        self._spotter.reset()
        self._speech.reset()

    def block(self, samples: np.ndarray) -> str:
        """Take int16 samples. Returns `detected`, `silence`, `nothing` or an empty string."""
        if self.mode == "pause":
            return ""
        level = float(np.sqrt(np.mean(np.square(samples, dtype=np.float32)))) / 32768
        # The floor follows a quieter room at once and a louder one slowly.
        self._floor = min(level, self._floor * 1.02) if level > self._floor else max(level, QUIETEST / ABOVE_ROOM)
        loud = level > max(self._floor * ABOVE_ROOM, QUIETEST)
        if self.mode == "follow":
            return self._follow(samples, loud)
        if not self._active and not loud:
            self._before.append(samples)
            return ""
        sound = samples.astype(np.float32) / 32768
        if self._speech(sound):
            if not self._active:
                sound = np.concatenate([*self._before, samples]).astype(np.float32) / 32768
                self._before.clear()
            self._active = HANGOVER
        elif self._active:
            self._active -= 1
            if not self._active:
                self._spotter.reset()
        else:
            self._before.append(samples)
            return ""
        if self._active and self._spotter.accept(sound):
            self._clear()
            return "detected"
        return ""

    def _follow(self, samples: np.ndarray, loud: bool) -> str:
        self._age += 1
        voice = self._speech(samples.astype(np.float32) / 32768) if loud or self._said else False
        if voice and self._age > SETTLE:
            self._said, self._quiet = True, 0
        else:
            self._quiet += 1
        if self._said and self._quiet >= END_OF_SPEECH:
            self.pause()
            return "silence"
        if not self._said and self._age >= NOTHING_SAID:
            self.pause()
            return "nothing"
        return ""


class Microphone:
    """Blocks of the microphone, or of a WAV file for the automatic tests, in a queue."""

    def __init__(self, name: str, events: queue.Queue):
        self._name, self._events = name, events
        self._stream = None
        self._stop = threading.Event()
        self._file = os.environ.get("SPEECHPAD_FAKE_WAKE") or os.environ.get("SPEECHPAD_FAKE_MIC")
        self._fed = 0

    @property
    def open(self) -> bool:
        return self._stream is not None

    def start(self) -> None:
        """Open the device. Raises what the sound library raises."""
        if self._stream is not None:
            return
        if self._file:
            self._stop = threading.Event()
            self._stream = threading.Thread(target=self._play, args=(self._stop,), daemon=True)
            self._stream.start()
            return
        import sounddevice as sd

        extra = sd.WasapiSettings(auto_convert=True) if sys.platform == "win32" else None
        stream = sd.InputStream(
            RATE,
            blocksize=BLOCK,
            device=find_device(sd, self._name),
            channels=1,
            dtype="int16",
            latency="high",  # Fewer wake-ups of the processor.
            extra_settings=extra,
            callback=lambda data, *_: self._events.put(("sound", data[:, 0].copy())),
            finished_callback=lambda: self._events.put(("lost",)),
        )
        stream.start()
        self._stream = stream

    def stop(self) -> None:
        """Close the device."""
        stream, self._stream = self._stream, None
        if stream is None:
            return
        if self._file:
            self._stop.set()
            return
        try:
            stream.abort()
            stream.close()
        except Exception:
            log.exception("Microphone did not close cleanly")

    def _play(self, stop: threading.Event) -> None:
        """Play the file once, at the speed of speech, and silence after it."""
        with wave.open(self._file) as file:
            samples = np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16)
        due = time.monotonic()
        while not stop.is_set():
            part = samples[self._fed : self._fed + BLOCK]
            self._fed += BLOCK
            self._events.put(("sound", np.pad(part, (0, BLOCK - len(part)))))
            due += BLOCK / RATE
            stop.wait(max(0.0, due - time.monotonic()))


def serve(conn, ear: Ear, microphone: Microphone, events: queue.Queue) -> None:
    """Handle sound and commands until the app says to quit. Sleeps while there is neither."""

    def commands() -> None:
        try:
            while True:
                events.put(("command", conn.recv()))
        except (EOFError, OSError):
            events.put(("command", "quit"))

    threading.Thread(target=commands, daemon=True).start()
    conn.send(("ready",))
    failed = False
    while True:
        if ear.mode != "pause" and not microphone.open:
            try:
                microphone.start()
                failed = False
            except Exception as error:
                log.warning("Microphone failed: %s", error)
                if not failed:
                    failed = True
                    conn.send(("problem", "microphone"))
        try:
            event = events.get(timeout=None if microphone.open or ear.mode == "pause" else RETRY)
        except queue.Empty:
            continue
        if event[0] == "command":
            if event[1] == "quit":
                microphone.stop()
                return
            getattr(ear, event[1])()
            if ear.mode == "pause":
                microphone.stop()  # Nothing is recorded and nothing wakes the processor.
        elif event[0] == "lost":
            if ear.mode != "pause":
                microphone.stop()
                time.sleep(1)
        elif happened := ear.block(event[1]):
            log.info("Wake listener: %s", happened)
            conn.send((happened,))


def main(conn, folder: str, keywords: str, vad: str, microphone: str, log_path: str | None) -> None:
    """Entry point of the listening process."""
    if log_path:
        logging.basicConfig(
            filename=log_path,
            encoding="utf-8",
            level=logging.INFO,
            format="%(asctime)s %(levelname)s wake: %(message)s",
        )
    if sys.stdout is None:  # Windowed app: libraries must have somewhere to print.
        sys.stdout = sys.stderr = open(os.devnull, "w")  # noqa: SIM115
    try:
        ear = Ear(Spotter(Path(folder), Path(keywords)), Speech(Path(vad)))
        events: queue.Queue = queue.Queue()
        serve(conn, ear, Microphone(microphone, events), events)
    except (BrokenPipeError, ConnectionError):
        pass
    except Exception as error:
        log.exception("Wake listener stopped")
        try:
            conn.send(("failed", str(error)))
        except OSError:
            pass
