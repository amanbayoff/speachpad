"""From recognised words to the text that is typed."""

from dataclasses import dataclass

from speechpad.languages import guess_language
from speechpad.text.commands import apply_commands, apply_dictionary
from speechpad.text.translit import latin_to_cyrillic, old_to_new


@dataclass
class Result:
    """Final text of one dictation."""

    text: str
    lang: str
    action: str | None
    words: int


def finish(raw_text: str, settings: dict) -> Result:
    """Apply the dictionary, the voice commands and the Uzbek alphabet."""
    e2e = settings["output"] == "e2e"
    lang = guess_language(raw_text, settings["languages"])
    text, action = apply_dictionary(raw_text.strip(), settings["dictionary"]), None
    if settings["commands_enabled"]:
        text, action = apply_commands(text, settings["commands"], settings["command_languages"], e2e)
    words = len(text.split())
    return Result(uzbek(text, settings["uz_alphabet"]) if lang == "uz" else text, lang, action, words)


def uzbek(text: str, alphabet: str) -> str:
    """Write Uzbek text in the chosen alphabet."""
    return {"old": lambda t: t, "new": old_to_new, "cyrillic": latin_to_cyrillic}[alphabet](text)
