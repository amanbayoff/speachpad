"""Silero VAD: drops silence and cuts long audio into pieces the model handles well."""

from collections.abc import Iterable, Iterator
from pathlib import Path

import numpy as np
import onnxruntime as ort

from speechpad.engine.asr import SAMPLE_RATE, cpu_options

HOP = 512
CONTEXT = 64
MAX_SECONDS = 24.0
LONG_SECONDS = 10.0
PAUSE_SHORT_PIECE = 1.6  # A short piece keeps its pauses: punctuation is better with more context.
PAUSE_LONG_PIECE = 0.6
PAD_SECONDS = 0.25
MIN_SPEECH_SECONDS = 0.1


class Segmenter:
    """Streaming segmenter. Memory use does not depend on the length of the recording."""

    def __init__(self, model: str | Path, threshold: float = 0.45):
        self._session = ort.InferenceSession(model, cpu_options(1), ["CPUExecutionProvider"])
        self._threshold = threshold

    def split(self, blocks: Iterable[np.ndarray]) -> Iterator[tuple[float, np.ndarray]]:
        """Yield `(start_seconds, samples)` for each piece of speech in a stream of float32 blocks."""
        state = np.zeros((2, 1, 128), dtype=np.float32)
        context = np.zeros((1, CONTEXT), dtype=np.float32)
        rate = np.array(SAMPLE_RATE, dtype=np.int64)
        pad = int(PAD_SECONDS * SAMPLE_RATE) // HOP
        pauses = [int(s * SAMPLE_RATE) // HOP for s in (PAUSE_SHORT_PIECE, PAUSE_LONG_PIECE)]
        long_piece = int(LONG_SECONDS * SAMPLE_RATE) // HOP
        max_frames = int(MAX_SECONDS * SAMPLE_RATE) // HOP
        frames: list[np.ndarray] = []  # Frames kept for the current piece (or the lead-in before speech).
        probs: list[float] = []
        first = 0  # Index of frames[0] in the whole stream.
        speech = silence = 0
        rest = np.zeros(0, dtype=np.float32)

        def piece(count: int) -> tuple[float, np.ndarray]:
            return first * HOP / SAMPLE_RATE, np.concatenate(frames[:count])

        def windows() -> Iterator[np.ndarray]:
            nonlocal rest
            for block in blocks:
                rest = np.concatenate((rest, block)) if len(rest) else block
                whole = len(rest) // HOP * HOP
                yield from rest[:whole].reshape(-1, HOP)
                rest = rest[whole:]
            if len(rest):
                yield np.pad(rest, (0, HOP - len(rest)))

        for frame in windows():
            window = np.concatenate((context, frame[None]), axis=1)
            output, state = self._session.run(None, {"input": window, "state": state, "sr": rate})
            context = window[:, -CONTEXT:]
            prob = float(output[0, 0])
            frames.append(frame)
            probs.append(prob)
            if prob >= self._threshold:
                speech, silence = speech + 1, 0
            elif speech:
                silence += 1
            if not speech:
                if len(frames) > pad:
                    del frames[0], probs[0]
                    first += 1
                continue
            if silence >= pauses[len(frames) >= long_piece]:
                keep = len(frames) - silence + pad
                if speech * HOP >= MIN_SPEECH_SECONDS * SAMPLE_RATE:
                    yield piece(keep)
                tail = len(frames) - pad
                first += tail
                frames, probs = frames[tail:], probs[tail:]
                speech = silence = 0
            elif len(frames) >= max_frames:
                # No pause for a long time: cut at the quietest moment of the last third.
                begin = max_frames * 2 // 3
                cut = begin + int(np.argmin(probs[begin:])) + 1
                yield piece(cut)
                first += cut
                frames, probs = frames[cut:], probs[cut:]
                speech = sum(p >= self._threshold for p in probs)
                silence = 0
        if speech * HOP >= MIN_SPEECH_SECONDS * SAMPLE_RATE:
            yield piece(len(frames) - max(0, silence - pad))
