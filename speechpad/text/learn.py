"""Notice which words a person has corrected in a text, to offer them for the dictionary."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from speechpad.text.pipeline import spelling

_MARKS = "'’‘ʻʼ`"
_WORD = re.compile(rf"[^\W\d_](?:[\w{_MARKS}-]*\w[{_MARKS}]?)?")
MOST_WORDS = 20_000  # In a longer text nothing is compared.
MOST_LETTERS = 60
LEAST_LETTERS = 3
ALIKE = 0.6
MOST_CHANGES = 3  # More of them in one correction means that the text was written anew.
MAX_REJECTED = 500


@dataclass(frozen=True)
class Lesson:
    """A word that was corrected."""

    seen: str  # As they stood in the text.
    written: str
    heard: str  # As the dictionary wants them.
    write: str
    row: int = 0  # Of the history.
    place: str = "home"

    @property
    def pair(self) -> dict:
        """The form in which it is saved."""
        return {"heard": self.heard, "write": self.write}


def _bare(word: str) -> str:
    """Return the letters alone: signs, capitals and the kind of the apostrophe do not count."""
    return re.sub(rf"[{_MARKS}]", "'", word).lower().strip("'-")


def _alike(old: str, new: str) -> bool:
    """Whether it is another spelling of the same word, and not another word or only another ending."""
    if old == new or min(len(old), len(new)) < LEAST_LETTERS or max(len(old), len(new)) > MOST_LETTERS:
        return False
    if old.startswith(new) or new.startswith(old):
        return False
    same = next((i for i, (a, b) in enumerate(zip(old, new, strict=False)) if a != b), 0)
    if same >= LEAST_LETTERS and same >= len(old) // 2 and min(len(old), len(new)) - same >= 2 and old[-1] != new[-1]:
        return False  # "kitobni" and "kitobga".
    return SequenceMatcher(None, old, new, autojunk=False).ratio() >= ALIKE


def corrected(old: str, new: str) -> list[tuple[str, str]]:
    """Return the words that were replaced by a similar one, with all words around them left alone."""
    before, after = _WORD.findall(old), _WORD.findall(new)
    if not before or not after or max(len(before), len(after)) > MOST_WORDS:
        return []
    # What is equal on both sides is taken away first: to compare a long text whole would take seconds.
    left, right = [_bare(w) for w in before], [_bare(w) for w in after]
    start = 0
    while start < min(len(left), len(right)) and left[start] == right[start]:
        start += 1
    end = 0
    while end < min(len(left), len(right)) - start and left[-1 - end] == right[-1 - end]:
        end += 1
    left, right = left[start : len(left) - end], right[start : len(right) - end]
    if max(len(left), len(right)) > 2000:
        return []
    changes = [c for c in SequenceMatcher(None, left, right, autojunk=False).get_opcodes() if c[0] != "equal"]
    if len(changes) > MOST_CHANGES:
        return []
    return [
        (before[start + a], after[start + c])
        for _, a, b, c, d in changes
        if b - a == d - c == 1 and _alike(left[a], right[c])
    ]


def lessons(old: str, new: str, lang: str, settings: dict, row: int = 0, place: str = "home") -> list[Lesson]:
    """Return what the dictionary could learn from a correction and does not know yet, nor was told to leave alone."""
    if not (settings["learn_words"] and settings["dictionary_enabled"]):
        return []
    known = {(r["heard"].lower(), r["write"].lower()) for key in _LISTS for r in settings[key]}
    result = []
    for seen, written in dict.fromkeys(corrected(old, new)):
        heard, write = (spelling(word, "", lang, settings["uz_alphabet"])[0] for word in (seen, written))
        if heard.lower() != write.lower() and (heard.lower(), write.lower()) not in known:
            result.append(Lesson(seen, written, heard, write, row, place))
    return result


_LISTS = ("dictionary", "dictionary_rejected")
