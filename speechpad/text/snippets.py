"""Snippets: a short phrase said alone becomes a longer text the person saved before."""

import re
import unicodedata

from speechpad.text.translit import cyrillic_to_latin, old_to_new

MAX_SNIPPETS = 200
MAX_PHRASE = 100
MAX_TEXT = 5000

_CYRILLIC = re.compile("[\u0400-\u04ff]")


def key(phrase: str) -> str:
    """Return a phrase without case, punctuation and differences between apostrophes."""
    phrase = re.sub("[ʻʼ‘’`´]", "'", unicodedata.normalize("NFC", phrase).lower())
    # Around a word an apostrophe is a quotation mark, except at the end of "tog'".
    phrase = re.sub(r"(?<![\w'])'+|(?<![og])'+(?!\w)", " ", phrase)
    return " ".join(re.findall(r"[\w']+", phrase))


def _latin(text: str) -> str:
    return old_to_new(cyrillic_to_latin(text))


def same(one: str, two: str) -> bool:
    """Whether two keys are the same phrase, also when an Uzbek phrase is written in another alphabet."""
    if one == two:
        return bool(one)
    if bool(_CYRILLIC.search(one)) == bool(_CYRILLIC.search(two)) and not re.search("[öğşç]", one + two):
        return False  # The same alphabet: "мел" and "мель" stay different words.
    return _latin(one) == _latin(two) != ""


def clean(text: str) -> str:
    """Drop control characters: a zero, for example, would cut the text in the Windows clipboard."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cs"))


def find(text: str, snippets: list[dict]) -> str | None:
    """Return the saved text when the whole of `text` is the phrase of a snippet.

    Inside a longer sentence a snippet does nothing, so ordinary speech is safe.
    """
    if not snippets or len(text) > 2 * MAX_PHRASE:
        return None
    said = key(text)
    exact = [s for s in snippets if said and key(s["phrase"]) == said]
    for snippet in exact or snippets:
        if same(said, key(snippet["phrase"])):
            return clean(snippet["text"]) or None
    return None
