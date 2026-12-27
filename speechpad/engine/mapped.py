"""Lets Windows read the weights of a model straight from its file instead of keeping a copy in the memory.

ONNX Runtime maps weights into memory only when they are outside of the model file. So a small second file is written
once: the same model whose large weights are places inside the first file. Nothing is downloaded again.
"""

import logging
import mmap
import os
from collections.abc import Iterator
from pathlib import Path

log = logging.getLogger("engine")
SUFFIX = ".mapped"
LARGE = 100_000
_GRAPH, _INITIALIZER = 7, 5  # Fields of ModelProto and GraphProto.
_TYPE, _RAW, _EXTERNAL, _LOCATION = 2, 9, 13, 14  # Fields of TensorProto.
_BYTES = (2, 3)  # UINT8 and INT8: other numbers would have to lie at an even place.


def _number(data, at: int) -> tuple[int, int]:
    """Read a protobuf varint. Returns it and the place after it."""
    value = shift = 0
    while True:
        byte = data[at]
        value, at, shift = value | (byte & 127) << shift, at + 1, shift + 7
        if byte < 128:
            return value, at


def _varint(value: int) -> bytes:
    result = bytearray()
    while value > 127:
        result.append(value & 127 | 128)
        value >>= 7
    return bytes((*result, value))


def _fields(data, at: int, end: int) -> Iterator[tuple[int, int, int, int]]:
    """Yield `(field, start with its key, start of the content, end)`."""
    while at < end:
        start = at
        key, at = _number(data, at)
        begin, kind = at, key & 7
        if kind == 0:
            _, at = _number(data, at)
        elif kind == 2:
            size, begin = _number(data, at)
            at = begin + size
        elif kind in (1, 5):
            at += 8 if kind == 1 else 4
        else:
            raise ValueError("Not a protobuf file")
        if at > end:
            raise ValueError("The file is cut off")
        yield key >> 3, start, begin, at


def _message(field: int, parts: list[bytes]) -> bytes:
    content = b"".join(parts)
    return _varint(field << 3 | 2) + _varint(len(content)) + content


def _tensor(data, begin: int, end: int, name: str) -> list[bytes] | None:
    """Return the fields of a tensor with a place instead of its weights, or `None` when it stays as it is."""
    kept, raw, kind = [], None, 0
    for field, start, inside, stop in _fields(data, begin, end):
        if field == _RAW:
            raw = inside, stop - inside
            continue
        if field == _TYPE:
            kind, _ = _number(data, inside)
        kept.append(data[start:stop])
    if raw is None or raw[1] < LARGE or kind not in _BYTES:
        return None
    for key, value in (("location", name), ("offset", str(raw[0])), ("length", str(raw[1]))):
        kept.append(_message(_EXTERNAL, [_message(1, [key.encode()]), _message(2, [value.encode()])]))
    return [*kept, _varint(_LOCATION << 3) + b"\1"]


def _write(source: Path, target: Path) -> None:
    with source.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        model = []
        for field, start, begin, end in _fields(data, 0, len(data)):
            if field != _GRAPH:
                model.append(data[start:end])
                continue
            graph = []
            for inner, at, inside, stop in _fields(data, begin, end):
                parts = _tensor(data, inside, stop, source.name) if inner == _INITIALIZER else None
                graph.append(data[at:stop] if parts is None else _message(_INITIALIZER, parts))
            model.append(_message(_GRAPH, graph))
    part = target.with_name(f"{target.name}.{os.getpid()}.part")
    try:
        part.write_bytes(b"".join(model))
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def mapped(source: Path) -> Path | None:
    """Return the file to load instead of `source`, or `None` when it cannot be made."""
    target = source.with_name(source.name + SUFFIX)
    try:
        if not target.exists() or target.stat().st_mtime < source.stat().st_mtime:
            _write(source, target)
        return target
    except (OSError, ValueError, IndexError):  # A full disk, for example: the model also works without it.
        log.exception("The model is loaded into the memory")
        return None
