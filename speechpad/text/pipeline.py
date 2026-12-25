"""From recognised words to the text that is typed."""

from dataclasses import dataclass

from speechpad.languages import guess_language
from speechpad.text import snippets
from speechpad.text.commands import apply_commands, apply_dictionary, whole_command
from speechpad.text.translit import cyrillic_to_latin, latin_to_cyrillic, new_to_old, old_to_new


@dataclass
class Result:
    """Final text of one dictation."""

    text: str
    lang: str
    action: str | None
    words: int


def finish(raw_text: str, settings: dict) -> Result:
    """Apply the dictionary, the snippets, the voice commands and the Uzbek alphabet."""
    e2e = settings["output"] == "e2e"
    lang = guess_language(raw_text, settings["languages"])
    text, action = apply_dictionary(raw_text.strip(), settings["dictionary"]), None
    commands = settings["commands"] if settings["commands_enabled"] else []
    if whole_command(text, commands, settings["command_languages"]) is None:  # A command is stronger than a snippet.
        saved = snippets.find(text, settings["snippets"])
        if saved is not None:  # Exactly as it was saved: no other alphabet, no commands inside.
            return Result(saved, lang, None, len(text.split()))
    if settings["commands_enabled"]:
        text, action = apply_commands(text, settings["commands"], settings["command_languages"], e2e)
    words = len(text.split())
    return Result(uzbek(text, settings["uz_alphabet"]) if lang == "uz" else text, lang, action, words)


def plain(raw_text: str, settings: dict) -> str:
    """Return the text without doing anything the person said: for the preview and for test recordings."""
    return finish(raw_text, {**settings, "commands_enabled": False, "snippets": []}).text


def spelling(seen: str, write: str, lang: str, alphabet: str) -> tuple[str, str]:
    """Return how the model itself wrote a word of a finished text, and the correction in the letters of that text.

    The dictionary is applied before the Uzbek alphabet, so it compares with the old Latin of the model.
    """
    if lang != "uz":
        return seen, write
    if any("\u0400" <= c <= "\u04ff" for c in seen):
        return cyrillic_to_latin(seen), latin_to_cyrillic(write)
    return (new_to_old(seen), old_to_new(write)) if alphabet == "new" else (seen, write)


def uzbek(text: str, alphabet: str) -> str:
    """Write Uzbek text in the chosen alphabet."""
    return {"old": lambda t: t, "new": old_to_new, "cyrillic": latin_to_cyrillic}[alphabet](text)
