"""Audio and video files through FFmpeg (PyAV): streaming decode, Opus for the history."""

from collections.abc import Iterator
from pathlib import Path

import numpy as np

RATE = 16_000
_LOCAL = {"protocol_whitelist": "file"}  # A playlist must not reach the network.


def duration(path: str) -> float:
    """Return the length in seconds, or 0 when the file does not tell."""
    import av

    with av.open(path, options=_LOCAL) as container:
        if not container.streams.audio:
            raise ValueError("В файле нет звуковой дорожки")
        return (container.duration or 0) / av.time_base


def _seek(container, start: float) -> float:
    """Jump to a place at or before `start`. Returns the time of the beginning of the sound, or -1 if it did not work."""
    import av

    stream = container.streams.audio[0]
    zero = float((stream.start_time or 0) * stream.time_base)
    try:
        container.seek(int((start + zero) * av.time_base), backward=True)
    except av.FFmpegError:
        return -1.0
    return zero


def decode(path: str, start: float = 0.0) -> Iterator[np.ndarray]:
    """Yield 16 kHz mono float32 blocks from the second `start`. Only a small part of the file is in memory at a time."""
    import av

    with av.open(path, options=_LOCAL) as container:
        zero = _seek(container, start) if start > 0 else -1.0
        resampler = av.AudioResampler(format="flt", layout="mono", rate=RATE)
        skip = None if start > 0 else 0  # Samples between the place of the jump and the wanted one.
        for frame in container.decode(audio=0):
            if skip is None:
                known = zero >= 0 and frame.time is not None
                skip = max(0, round((start - (frame.time - zero if known else 0.0)) * RATE))
            for piece in resampler.resample(frame):
                block = piece.to_ndarray()[0].copy()
                if skip < len(block):
                    yield block[skip:]
                skip = max(0, skip - len(block))
        for piece in resampler.resample(None):
            if skip < len(block := piece.to_ndarray()[0].copy()):
                yield block[skip:]
            skip = max(0, skip - len(block))


def save_opus(path: str | Path, audio: np.ndarray) -> None:
    """Save int16 mono audio as Opus, about 11 MB per hour."""
    import av

    with av.open(str(path), "w", format="ogg") as container:
        stream = container.add_stream("libopus", rate=RATE, layout="mono")
        stream.bit_rate = 24_000
        frame = av.AudioFrame.from_ndarray(audio.reshape(1, -1), format="s16", layout="mono")
        frame.sample_rate = RATE
        frame.pts = 0
        for packet in (*stream.encode(frame), *stream.encode(None)):
            container.mux(packet)
