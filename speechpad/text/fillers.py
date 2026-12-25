"""Filler words: sounds of thinking and empty words that do not belong into a written text."""

import re

from speechpad.text.commands import bounded, phrase_pattern

MAX_FILLERS = 300
MAX_FILLER = 60
# A sound means nothing and is removed everywhere. A real word is removed only where it stands apart between
# punctuation marks: "Ну, короче, я пришёл" loses both, "эта дорога короче" keeps its word.
PLACES = ("anywhere", "apart")

DEFAULT_FILLERS = [
    {"word": word, "lang": lang, "where": where}
    for lang, where, words in (
        ("all", "anywhere", ("ээ", "ммм", "эм", "хм")),
        ("uz", "anywhere", ("eee", "mmm", "hmm")),
        ("uz", "apart", ("haligi", "anaqa", "xo'sh")),
        ("ru", "apart", ("ну", "короче", "типа", "как бы", "так сказать")),
        ("kk", "apart", ("жаңағы", "әлгі", "ну")),
    )
    for word in words
]

_BEGIN = r"(?:^|(?<=[.!?…:;\n—]))[ \t]*"


def _word(word: str) -> str:
    """The pattern of a word. A repeated letter may be longer and drawn out: "ээ" also finds "э-э" and "эээээ"."""
    if re.fullmatch(r"([^\W\d_])\1+", word, re.I):
        return bounded(rf"{word[0]}(?:-?{word[0]}){{{len(word) - 1},}}")
    return bounded(phrase_pattern(word))


def _drop_first(match: re.Match) -> str:
    """Remove words at the beginning of a sentence; the next one takes over a capital letter."""
    following = match.group("next")
    return match.group("gap") + (following.upper() if match.group("said")[0].isupper() else following)


def remove_fillers(text: str, rows: list[dict], lang: str) -> str:
    """Take the filler words of a language out of a text and mend the punctuation around them."""
    words: dict[str, list[str]] = {place: [] for place in PLACES}
    for row in sorted(rows, key=lambda r: -len(r["word"])):
        if row["lang"] in ("all", lang) and re.search(r"\w", row["word"]):
            words[row["where"]].append(_word(row["word"].strip()))
    everywhere = "|".join(words["anywhere"])
    apart = "|".join(words["anywhere"] + words["apart"])
    if not apart:
        return text
    text = result = re.sub(r"[ \t]+", " ", text)
    # At the beginning of a sentence: together with the comma after it, and the next word gets the capital letter.
    # A word at the end of a sentence belongs here too: "Пришёл. Короче. Ушёл".
    begin = rf"(?P<gap>{_BEGIN})(?P<said>(?:(?:{apart})[ \t]*(?:[,.!?…]+[ \t]*|$))+)(?P<next>[^\W\d_]?)"
    result = re.sub(begin, _drop_first, result, flags=re.I | re.M)
    # Between two commas, or between a comma and the end: the pair of commas goes with the word.
    result = re.sub(rf"[ \t]*,[ \t]*(?:(?:{apart})[ \t]*,[ \t]*)+", " ", result, flags=re.I)
    result = re.sub(rf"[ \t]*,[ \t]*(?:{apart})[ \t]*(?=[.!?…;:\n]|$)", "", result, flags=re.I)
    if everywhere:
        begin = rf"(?P<gap>{_BEGIN})(?P<said>(?:(?:{everywhere})[ \t]+)+)(?P<next>[^\W\d_]?)"
        result = re.sub(begin, _drop_first, result, flags=re.I | re.M)
        result = re.sub(rf"[ \t]+(?:{everywhere})(?=[ \t,.!?…;:\n]|$)", "", result, flags=re.I)
    if result == text:
        return text
    result = re.sub(r"[ \t]{2,}", " ", result).strip(" \t")
    # Nothing but filler words: the person wanted to say just that.
    return result if re.search(r"\w", result) else text
