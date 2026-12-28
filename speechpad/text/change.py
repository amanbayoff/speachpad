"""Changes for a finished text: the other Uzbek alphabet, and small or capital letters."""

import re

from speechpad.text.translit import cyrillic_to_latin, latin_to_cyrillic, old_to_new

_CYRILLIC = re.compile(r"[\u0400-\u04ff]")
_LATIN = re.compile(r"[a-zöğşç]", re.I)
_KAZAKH = re.compile("[әіңүұө]", re.I)
_TOKEN = re.compile(r"\S+")
_ADDRESS = re.compile(r"://|www\.|\w@\w", re.I)  # An address in other letters leads nowhere.
_ROMAN = re.compile(r"\W*[IVX]{2,}\W*")
_SENTENCE = re.compile(r"(^|[.!?…][\"'»”’)\]]*\s+|\n)([^\w\n]*)([^\W\d_])")
_DOTTED = re.compile("[ıİəƏ]")  # Turkish and Azerbaijani write "i" and "ı" as two letters.


def other_alphabet(text: str, alphabet: str) -> str:
    """Write Uzbek Cyrillic in Latin and Latin in Cyrillic: the letters that are more frequent decide.

    Args:
        text: Any text. Addresses and Roman numbers stay.
        alphabet: The setting: only `new` means the new Latin.

    """
    if _KAZAKH.search(text):
        return text
    if len(_CYRILLIC.findall(text)) > len(_LATIN.findall(text)):

        def convert(word: str) -> str:
            if not _CYRILLIC.search(word):
                return word
            latin = cyrillic_to_latin(word)
            return old_to_new(latin) if alphabet == "new" else latin
    else:

        def convert(word: str) -> str:
            return word if _ROMAN.fullmatch(word) else latin_to_cyrillic(word)

    return _TOKEN.sub(lambda m: m.group() if _ADDRESS.search(m.group()) else convert(m.group()), text)


def _forms(text: str) -> list[str]:
    if _DOTTED.search(text):
        small = text.replace("I", "ı").replace("İ", "i").lower()

        def capital(part: str) -> str:
            return part.replace("i", "İ").upper()
    else:
        small, capital = text.lower(), str.upper
    return [small, _SENTENCE.sub(lambda m: m[1] + m[2] + capital(m[3]), small), capital(small)]


def next_case(text: str) -> str:
    """Return the next form as Shift+F3 in Word does: small letters, then sentences, then capitals, then anew."""
    forms = _forms(text)
    now = forms.index(text) if text in forms else -1
    return next((form for form in (forms * 2)[now + 1 : now + 4] if form != text), text)
