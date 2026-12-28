"""Make the formatting model smaller without changing it: the entries of its vocabulary that SpeechPad never needs go.

The vocabulary of Qwen3.5 has 248 thousand entries, a third of the file. A third of them are Chinese, Arabic, Thai and
other scripts that no language of SpeechPad uses, and many more are pieces of program code. Every entry has a row in one
table, and the rows that stay are copied byte by byte, so the model gives the same scores for them as before. A letter of
another script still works: the entries for single bytes stay.

    pip install gguf pyyaml
    python scripts/make_format_model.py Qwen3.5-2B-Q4_K_M.gguf speechpad-format-2b.gguf
"""

import re
import sys
import unicodedata

import numpy as np
from gguf import GGUFReader, GGUFValueType, GGUFWriter

NORMAL = 1
SCRIPTS = {"LATIN", "CYRILLIC", "GEORGIAN", "ARMENIAN"}
# The letters with marks in the Latin languages of SpeechPad: az, de, en, es, fr, it, nl, pl, pt, ro, tk, uz.
MARKED = set("àáâãäåæçèéêëìíîïñòóôõöøùúûüýÿœßğışəąćęłńśźżăâîșțşţžňöüẽıİʻʼ")
CODE = re.compile(r"[a-z][A-Z]|[A-Z]{2}[a-z]|[_\\{}<>$=;|@#&]|\)\(|\(\)|://|[A-Za-z][./:(\[]|[.\[(/:\"'-][A-Za-z]|\t")


def _bytes() -> dict[str, int]:
    """Return which byte each letter of the vocabulary stands for."""
    plain = [*range(33, 127), *range(161, 173), *range(174, 256)]
    table = {chr(b): b for b in plain}
    return table | {chr(256 + n): b for n, b in enumerate(b for b in range(256) if b not in plain)}


def _needed(token: str, table: dict[str, int]) -> bool:
    if len(token) == 1:
        return True
    raw = bytes(table[c] for c in token)
    try:
        text = raw.decode()
    except UnicodeDecodeError:
        return False  # A part of a letter. The closure below brings back what the letters that stay are made of.
    if len(text) == 1:
        return True
    if "'" not in text and CODE.search(text):
        return False
    for c in text:
        if c.isalpha():
            name = unicodedata.name(c, "?").split()[0]
            if name not in SCRIPTS and c not in MARKED:
                return False
            if name == "LATIN" and ord(c) > 127 and c.lower() not in MARKED:
                return False
        elif ord(c) > 127 and c not in "«»„“”‘’–—…№°•":
            return False
    return True


def choose(tokens: list[str], types: list[int], merges: list[str]) -> list[int]:
    """Return the numbers of the entries that stay."""
    table = _bytes()
    number = {t: i for i, t in enumerate(tokens)}
    keep = {i for i, (t, kind) in enumerate(zip(tokens, types, strict=True)) if kind != NORMAL or _needed(t, table)}
    made = {}
    for merge in merges:
        a, b = merge.split(" ")
        made.setdefault(a + b, (a, b))
    open_ = list(keep)
    while open_:  # An entry is put together from two others, and these must be there.
        for part in made.get(tokens[open_.pop()], ()):
            if number[part] not in keep:
                keep.add(number[part])
                open_.append(number[part])
    return sorted(keep)


def main(source: str, target: str) -> None:
    """Write the smaller model."""
    reader = GGUFReader(source)
    fields = {k: f for k, f in reader.fields.items() if not k.startswith("GGUF.")}
    tokens = fields["tokenizer.ggml.tokens"].contents()
    types = fields["tokenizer.ggml.token_type"].contents()
    merges = fields["tokenizer.ggml.merges"].contents()
    keep = choose(tokens, types, merges)
    new = {old: i for i, old in enumerate(keep)}
    stays = {tokens[i] for i in keep}
    left = [m for m in merges if "".join(m.split(" ")) in stays and all(p in stays for p in m.split(" "))]
    writer = GGUFWriter(target, fields["general.architecture"].contents())
    changed = {
        "tokenizer.ggml.tokens": [tokens[i] for i in keep],
        "tokenizer.ggml.token_type": [types[i] for i in keep],
        "tokenizer.ggml.merges": left,
        "general.name": "Qwen3.5-2B, vocabulary reduced for SpeechPad",
    }
    for key, field in fields.items():
        if key in ("general.architecture", "tokenizer.chat_template"):
            continue
        value = changed.get(key, field.contents())
        if key.endswith("_token_id"):
            value = new[value]
        sub = field.types[1] if field.types[0] == GGUFValueType.ARRAY else None
        writer.add_key_value(key, value, field.types[0], sub)
    for tensor in reader.tensors:
        data = tensor.data
        if tensor.name in ("token_embd.weight", "output.weight"):
            data = np.asarray(data)[keep]
        writer.add_tensor(tensor.name, data, raw_dtype=tensor.tensor_type)
    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_tensors_to_file()
    writer.close()
    print(f"{len(tokens)} -> {len(keep)} entries, {len(merges)} -> {len(left)} merges")


if __name__ == "__main__":
    main(*sys.argv[1:])
