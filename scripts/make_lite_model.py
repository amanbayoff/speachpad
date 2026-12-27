"""Make the light encoder: the weights of the FP16 encoder in 4 bits (MatMulNBits), everything else in float32.

    python scripts/make_lite_model.py multilingual_v2_rnnt_encoder.fp16.onnx multilingual_v2_rnnt_encoder.int4.onnx

The weights go into a second file (`.data`): Windows maps it into memory and may drop its pages at any time, which is what
makes the model work on a computer with 2 GB. Needs `onnx` and `numpy`. The result is the same for the same input, so its checksum in `packs.py` can be verified.
"""

import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper

BLOCK = 32  # Larger blocks save 70 MB and make more mistakes.
SHRINK = np.linspace(1.0, 0.76, 9, dtype=np.float32)  # Clipping the largest value a little often loses less.


def quantize(weight: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return the packed 4-bit blocks and their scales for a matrix (inputs, outputs)."""
    rows, columns = weight.shape
    count = -(-rows // BLOCK)
    blocks = np.zeros((columns, count * BLOCK), dtype=np.float32)
    blocks[:, :rows] = weight.T
    blocks = blocks.reshape(columns, count, BLOCK)
    place = np.abs(blocks).argmax(axis=2, keepdims=True)
    full = np.take_along_axis(blocks, place, axis=2) / -8  # The largest value becomes -8, the wider side.
    best, scales = np.full((columns, count, 1), np.inf, dtype=np.float32), np.ones_like(full)
    for shrink in SHRINK:
        scale = np.where(full == 0, 1, full * shrink)
        error = np.square(np.clip(np.rint(blocks / scale), -8, 7) * scale - blocks).sum(axis=2, keepdims=True)
        better = error < best
        best, scales = np.where(better, error, best), np.where(better, scale, scales)
    values = (np.clip(np.rint(blocks / scales), -8, 7) + 8).astype(np.uint8)
    return values[..., ::2] | values[..., 1::2] << 4, scales.reshape(-1)


def convert(source: str, target: str) -> None:
    """Write the light model."""
    model = onnx.load(source)
    graph = model.graph
    weights = {t.name: t for t in graph.initializer}
    uses: dict[str, int] = {}
    for node in graph.node:
        for name in node.input:
            uses[name] = uses.get(name, 0) + 1
    chosen = {
        n.input[1]: n
        for n in graph.node
        if n.op_type == "MatMul"
        and n.input[1] in weights
        and len(weights[n.input[1]].dims) == 2
        and uses[n.input[1]] == 1
    }
    with ThreadPoolExecutor(4) as pool:
        packed = dict(zip(chosen, pool.map(lambda n: quantize(numpy_helper.to_array(weights[n])), chosen), strict=True))
    for name, node in chosen.items():
        rows, columns = weights[name].dims
        blocks, scales = packed[name]
        graph.initializer.append(numpy_helper.from_array(blocks, name + "_q4"))
        graph.initializer.append(numpy_helper.from_array(scales, name + "_scale"))
        node.op_type, node.domain = "MatMulNBits", "com.microsoft"
        node.input[:] = [node.input[0], name + "_q4", name + "_scale"]
        node.attribute.extend(
            helper.make_attribute(key, value)
            for key, value in {"K": rows, "N": columns, "bits": 4, "block_size": BLOCK, "accuracy_level": 4}.items()
        )
    kept = [t for t in graph.initializer if t.name not in chosen]
    del graph.initializer[:]
    for tensor in kept:
        if tensor.data_type == TensorProto.FLOAT16:
            tensor = numpy_helper.from_array(numpy_helper.to_array(tensor).astype(np.float32), tensor.name)
        graph.initializer.append(tensor)
    for node in graph.node:
        for attribute in node.attribute:
            if node.op_type == "Cast" and attribute.name == "to" and attribute.i == TensorProto.FLOAT16:
                attribute.i = TensorProto.FLOAT
            elif attribute.HasField("t") and attribute.t.data_type == TensorProto.FLOAT16:
                value = numpy_helper.to_array(attribute.t).astype(np.float32)
                attribute.t.CopyFrom(numpy_helper.from_array(value, attribute.t.name))
    del graph.value_info[:]  # They still speak of FP16.
    model.opset_import.append(helper.make_opsetid("com.microsoft", 1))
    data = Path(target).with_suffix(".data")
    data.unlink(missing_ok=True)  # `onnx` would append to it.
    onnx.save(model, target, save_as_external_data=True, location=data.name, size_threshold=100_000)
    print(f"{len(chosen)} matrices, {len(kept)} other tensors")


if __name__ == "__main__":
    convert(*sys.argv[1:3])
