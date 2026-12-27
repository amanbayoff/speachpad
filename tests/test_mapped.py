"""The second model file that points into the first one."""

import numpy as np
import pytest

from speechpad.engine import mapped


def tensor(kind: int, raw: bytes) -> bytes:
    return mapped._message(5, [b"\x08\x05\x10", bytes([kind]), mapped._message(8, [b"w"]), mapped._message(9, [raw])])


def test_only_large_byte_weights_move_out(tmp_path):
    weights = np.random.default_rng(0).integers(0, 255, 200_000, dtype=np.uint8).tobytes()
    parts = [mapped._message(1, [b"node"]), tensor(3, weights), tensor(1, weights), tensor(3, b"small")]
    source = tmp_path / "model.onnx"
    source.write_bytes(b"\x08\x0a" + mapped._message(7, parts) + mapped._message(8, [b"opset"]))
    target = mapped.mapped(source)
    data = target.read_bytes()
    assert data.count(weights) == 1 and b"small" in data and b"node" in data and data.endswith(b"opset")
    place = source.read_bytes().index(weights)
    assert b"model.onnx" in data and str(place).encode() in data and str(len(weights)).encode() in data
    assert [field for field, *_ in mapped._fields(data, 0, len(data))] == [1, 7, 8]
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".part")] == []
    time = target.stat().st_mtime_ns
    assert mapped.mapped(source) == target and target.stat().st_mtime_ns == time  # Written only once.


@pytest.mark.parametrize("content", [b"", b"not a model at all", b"\x3a\xff\xff\xff\x7f"])
def test_a_damaged_file_is_not_used(tmp_path, content):
    source = tmp_path / "model.onnx"
    source.write_bytes(content)
    assert mapped.mapped(source) is None
    assert [p.name for p in tmp_path.iterdir()] == ["model.onnx"]
