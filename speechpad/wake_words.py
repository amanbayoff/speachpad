"""The wake phrase: which phrases the keyword model can hear and how it spells them.

Nothing heavy is imported here: the settings page and the listening process both use it.
"""

import re
import struct
from pathlib import Path

from speechpad.i18n import tr

DEFAULT = "Hey Speechbot"
PRESETS = (DEFAULT, "Hey Computer", "Hey Assistant", "Okay Speechbot")
MAX_LENGTH = 60
MIN_LETTERS = 6  # A shorter phrase is heard in ordinary speech all the time.
ACTIONS = ("dictation", "commands", "window")
# A word that the model never saw is also offered the way it is usually heard.
_ALSO = {"speechbot": "speech bot", "speechpad": "speech pad"}
_LETTERS = re.compile(r"[A-Za-z' ]*")


def variants(phrase: str) -> list[str]:
    """Return the spellings that are listened for."""
    first = " ".join(phrase.lower().split())
    second = first
    for word, spoken in _ALSO.items():
        second = second.replace(word, spoken)
    return [first] if second == first else [first, second]


def problem(phrase: str) -> str:
    """Why a phrase cannot be listened for, or an empty string."""
    if not phrase.strip():
        return tr("Введите слово пробуждения")
    if not _LETTERS.fullmatch(phrase):
        unknown = " ".join(dict.fromkeys(c for c in phrase if not _LETTERS.fullmatch(c)))
        return tr("Модель знает только английские слова латинскими буквами. Не подходит: {letters}", letters=unknown)
    if len(phrase) > MAX_LENGTH:
        return tr("Слишком длинная фраза")
    return ""


def warning(phrase: str) -> str:
    """A phrase that works, but badly."""
    if sum(c.isalpha() for c in phrase) < MIN_LETTERS:
        return tr("Слишком короткая фраза: будут ложные срабатывания")
    return ""


def _fields(data: bytes):
    """Read the fields of a protocol buffer message: `(number, value)`."""
    at = 0

    def number() -> int:
        nonlocal at
        value = shift = 0
        while True:
            byte = data[at]
            at += 1
            value |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return value

    while at < len(data):
        key = number()
        field, kind = key >> 3, key & 7
        if kind == 0:
            yield field, number()
        elif kind == 2:
            length = number()
            yield field, data[at : at + length]
            at += length
        elif kind == 5:
            yield field, struct.unpack_from("<f", data, at)[0]
            at += 4
        elif kind == 1:
            at += 8
        else:
            raise ValueError("Not a sentencepiece model")


def pieces(model: Path) -> dict[str, float]:
    """Return the dictionary of a sentencepiece unigram model: piece -> score."""
    result = {}
    for field, value in _fields(model.read_bytes()):
        if field == 1:
            piece = dict(_fields(value))
            if piece.get(3, 1) == 1:  # An ordinary piece, not a control symbol.
                result[piece[1].decode()] = piece.get(2, 0.0)
    return result


def tokenize(phrase: str, dictionary: dict[str, float]) -> list[str] | None:
    """Split a phrase into the pieces the model was trained with, or `None` if it has no such letters."""
    text = "▁" + "▁".join(phrase.upper().split())
    best: list = [(0.0, [])] + [None] * len(text)
    for start in range(len(text)):
        if best[start] is None:
            continue
        for end in range(start + 1, len(text) + 1):
            score = dictionary.get(text[start:end])
            if score is not None and (best[end] is None or best[start][0] + score > best[end][0]):
                best[end] = (best[start][0] + score, [*best[start][1], text[start:end]])
    return best[-1][1] if best[-1] else None


def keywords(phrase: str, dictionary: dict[str, float]) -> str:
    """Return the keyword file for the spotter. Raises `ValueError` when the model cannot hear the phrase."""
    if reason := problem(phrase):
        raise ValueError(reason)
    lines = []
    for number, variant in enumerate(variants(phrase)):
        tokens = tokenize(variant, dictionary)
        if not tokens:
            raise ValueError(tr("В словаре модели нет такой фразы"))
        lines.append(f"{' '.join(tokens)} @{number}\n")
    return "".join(lines)
