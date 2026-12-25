"""Languages of the interface. The Russian text in the code is the key of its translation."""

import json
import logging
import re
from pathlib import Path

from speechpad.text.translit import latin_to_cyrillic

log = logging.getLogger(__name__)
UI_LANGUAGES = {"ru": "Русский", "uz": "Oʻzbekcha", "uz_cyrl": "Ўзбекча", "kk": "Қазақша"}

# Left in Latin letters when the Uzbek text is written in Cyrillic: placeholders, abbreviations and names.
_KEEP = re.compile(
    r"\{\{?[^{}]*\}?\}|https?://\S+|\b(?!SI\b)(?:[A-Z][A-Z0-9]+|SpeechPad|Windows|Esc|Ctrl|Alt|Shift|Win|Backspace|Ollama|OpenAI"
    r"|GitHub|GigaAM|Multilingual|Silero|Runtime|FFmpeg|Qt|v2|exe|bin|Enter)\b"
)
_table: dict[str, str] = {}
language = "ru"


def _typographic(text: str) -> str:
    return re.sub(r"(?<=\w)'(?=\w)", "ʼ", re.sub(r"(?<=[oOgG])'", "ʻ", text))


def _cyrillic(text: str) -> str:
    parts, end = [], 0
    for match in _KEEP.finditer(text):
        parts += [latin_to_cyrillic(text[end : match.start()]), match.group()]
        end = match.end()
    return "".join(parts) + latin_to_cyrillic(text[end:])


def catalog() -> dict[str, list[str]]:
    """Return all translations: Russian text -> [Uzbek, Kazakh]."""
    return json.loads((Path(__file__).parent / "translations.json").read_text(encoding="utf-8"))


def set_language(code: str) -> None:
    """Choose the language of the texts that are created from now on."""
    global _table, language
    language = code if code in UI_LANGUAGES else "ru"
    if language == "ru":
        _table = {}
    elif language == "kk":
        _table = {ru: kk for ru, (_, kk) in catalog().items()}
    else:
        write = _typographic if language == "uz" else _cyrillic
        _table = {ru: write(uz) for ru, (uz, _) in catalog().items()}


def tr(text: str, /, **values) -> str:
    """Translate a text and fill in the values. An unknown text stays as it is."""
    text = _table.get(text, text)
    return text.format(**values) if values else text
