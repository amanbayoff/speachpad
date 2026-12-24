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


def decode(path: str) -> Iterator[np.ndarray]:
    """Yield 16 kHz mono float32 blocks. Only a small part of the file is in memory at a time."""
    import av

    with av.open(path, options=_LOCAL) as container:
        resampler = av.AudioResampler(format="flt", layout="mono", rate=RATE)
        for frame in container.decode(audio=0):
            for piece in resampler.resample(frame):
                yield piece.to_ndarray()[0].copy()
        for piece in resampler.resample(None):
            yield piece.to_ndarray()[0].copy()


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
