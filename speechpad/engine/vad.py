"""Silero VAD: drops silence and cuts long audio into pieces the model handles well."""

from collections import deque
from collections.abc import Iterable, Iterator
from itertools import islice
from pathlib import Path

import numpy as np
import onnxruntime as ort

from speechpad.engine.asr import SAMPLE_RATE, cpu_options

HOP = 512
CONTEXT = 64
MAX_SECONDS = 24.0
LIGHT_MAX_SECONDS = 15.0  # The working memory of the model grows with the length of a piece.
LONG_SECONDS = 10.0
PAUSE_SHORT_PIECE = 1.6  # A short piece keeps its pauses: punctuation is better with more context.
PAUSE_LONG_PIECE = 0.6
PAD_SECONDS = 0.25
MIN_SPEECH_SECONDS = 0.1


def _drop(items: deque, count: int) -> None:
    for _ in range(count):
        items.popleft()


class Segmenter:
    """Streaming segmenter. Memory use does not depend on the length of the recording."""

    max_seconds = MAX_SECONDS

    def __init__(self, model: str | Path, threshold: float = 0.45):
        self._session = ort.InferenceSession(model, cpu_options(1), ["CPUExecutionProvider"])
        self._threshold = threshold

    def split(self, blocks: Iterable[np.ndarray]) -> Iterator[tuple[float, np.ndarray]]:
        """Yield `(start_seconds, samples)` for each piece of speech in a stream of float32 blocks."""
        state = np.zeros((2, 1, 128), dtype=np.float32)
        window = np.zeros((1, CONTEXT + HOP), dtype=np.float32)  # The end of the frame before, then the new frame.
        rate = np.array(SAMPLE_RATE, dtype=np.int64)
        pad = int(PAD_SECONDS * SAMPLE_RATE) // HOP
        pauses = [int(s * SAMPLE_RATE) // HOP for s in (PAUSE_SHORT_PIECE, PAUSE_LONG_PIECE)]
        long_piece = int(LONG_SECONDS * SAMPLE_RATE) // HOP
        max_frames = int(self.max_seconds * SAMPLE_RATE) // HOP
        frames: deque[np.ndarray] = deque()  # Frames kept for the current piece (or the lead-in before speech).
        probs: deque[float] = deque()
        first = 0  # Index of frames[0] in the whole stream.
        speech = silence = 0
        rest = np.zeros(0, dtype=np.float32)

        def piece(count: int) -> tuple[float, np.ndarray]:
            return first * HOP / SAMPLE_RATE, np.concatenate(list(islice(frames, count)))

        def windows() -> Iterator[np.ndarray]:
            nonlocal rest
            for block in blocks:
                if len(rest):  # Only the frame that was begun is copied, not the whole block.
                    missing = HOP - len(rest)
                    rest, block = np.concatenate((rest, block[:missing])), block[missing:]
                    if len(rest) < HOP:
                        continue
                    yield rest
                whole = len(block) // HOP * HOP
                yield from block[:whole].reshape(-1, HOP)
                rest = block[whole:]
            if len(rest):
                yield np.pad(rest, (0, HOP - len(rest)))

        for frame in windows():
            window[0, :CONTEXT] = window[0, -CONTEXT:]
            window[0, CONTEXT:] = frame
            output, state = self._session.run(None, {"input": window, "state": state, "sr": rate})
            prob = float(output[0, 0])
            frames.append(frame)
            probs.append(prob)
            if prob >= self._threshold:
                speech, silence = speech + 1, 0
            elif speech:
                silence += 1
            if not speech:
                if len(frames) > pad:
                    frames.popleft()
                    probs.popleft()
                    first += 1
                continue
            if silence >= pauses[len(frames) >= long_piece]:
                keep = len(frames) - silence + pad
                if speech * HOP >= MIN_SPEECH_SECONDS * SAMPLE_RATE:
                    yield piece(keep)
                tail = len(frames) - pad
                first += tail
                _drop(frames, tail)
                _drop(probs, tail)
                speech = silence = 0
            elif len(frames) >= max_frames:
                # No pause for a long time: cut at the quietest moment of the last third.
                begin = max_frames * 2 // 3
                cut = begin + int(np.argmin(list(islice(probs, begin, None)))) + 1
                yield piece(cut)
                first += cut
                _drop(frames, cut)
                _drop(probs, cut)
                speech = sum(p >= self._threshold for p in probs)
                silence = 0
        if speech * HOP >= MIN_SPEECH_SECONDS * SAMPLE_RATE:
            yield piece(len(frames) - max(0, silence - pad))
