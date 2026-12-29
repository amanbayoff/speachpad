"""Divides a long text for a language model, so that nothing is lost and nothing is said twice."""

import re

_WORD = re.compile(r"\S+\s*")
_END = re.compile(r"[.!?…:;][\"»”’')\]]*\s*\Z")
_BACK = 0.4  # This part of a piece may be given up for a better place to cut.


def split(text: str, words: int) -> list[str]:
    """Cut a text into pieces of at most so many words. All pieces together are exactly the text.

    A piece ends with a paragraph, else with a sentence, else anywhere between two words.
    """
    found = list(_WORD.finditer(text))
    if len(found) <= words:
        return [text]
    result, begin, start = [], 0, 0  # The first letter and the first word of the next piece.
    while len(found) - start > words:
        last = start + words - 1
        ends = {"paragraph": 0, "sentence": 0}
        for index in range(last, max(start, last - int(words * _BACK)), -1):
            piece = found[index].group()
            if "\n" in piece:
                ends["paragraph"] = index
                break
            if not ends["sentence"] and _END.search(piece):
                ends["sentence"] = index
        cut = ends["paragraph"] or ends["sentence"] or last
        result.append(text[begin : found[cut].end()])
        begin, start = found[cut].end(), cut + 1
    result.append(text[begin:])
    return result


def groups(texts: list[str], words: int) -> list[str]:
    """Join short texts into as few as possible that have at most so many words each."""
    result: list[str] = []
    size = 0
    for text in texts:
        count = len(text.split())
        if result and size + count <= words:
            result[-1] += f"\n\n{text}"
            size += count
        else:
            result.append(text)
            size = count
    return result


def around(text: str) -> tuple[str, str, str]:
    """Return the empty space before a text, the text and the space behind it."""
    core = text.strip()
    start = text.index(core) if core else len(text)
    return text[:start], core, text[start + len(core) :]


def lines(texts: list[str]) -> list[str]:
    """Return the items of several lists without those that are there already."""
    found, seen = [], set()
    for text in texts:
        for line in text.splitlines():
            item = re.sub(r"^\s*(?:[-–—•*·▪]|\d{1,3}[.)])\s+", "", line).strip()
            same = " ".join(re.findall(r"\w+", item.lower()))
            if same and same not in seen:
                seen.add(same)
                found.append(item)
    return found
