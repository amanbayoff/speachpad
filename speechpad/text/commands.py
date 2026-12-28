"""Voice commands and the personal dictionary, applied to recognised text."""

import re
from functools import lru_cache

# Commands that put something into the text work anywhere in a phrase. Commands that do
# something with the text run only when nothing else was said, so ordinary speech is safe.
INSERT = {
    "newline": ("\n", "Вставить перенос"),
    "paragraph": ("\n\n", "Новый абзац"),
    "period": (".", "Точка"),
    "comma": (",", "Запятая"),
    "question": ("?", "Вопросительный знак"),
    "exclamation": ("!", "Восклицательный знак"),
    "colon": (":", "Двоеточие"),
    "dash": (" —", "Тире"),
}
STANDALONE = {"undo": "Отменить ввод", "copy": "Копировать", "format": "Отформатировать выделенный текст"}
ACTIONS = {**{key: title for key, (_, title) in INSERT.items()}, **STANDALONE}

DEFAULT_COMMANDS = [
    {"phrase": phrase, "action": action, "lang": lang}
    for lang, rows in {
        "uz": [("yangi qator", "newline"), ("yangi xatboshi", "paragraph"), ("nuqta", "period"), ("vergul", "comma"),
               ("so'roq belgisi", "question"), ("undov belgisi", "exclamation"), ("ikki nuqta", "colon"),
               ("o'chir", "undo"), ("nusxa ol", "copy"), ("formatla", "format")],
        "ru": [("новая строка", "newline"), ("новый абзац", "paragraph"), ("точка", "period"), ("запятая", "comma"),
               ("вопросительный знак", "question"), ("восклицательный знак", "exclamation"), ("двоеточие", "colon"),
               ("удали", "undo"), ("отмени последнее", "undo"), ("скопируй", "copy"),
               ("отформатируй", "format")],
        "kk": [("жаңа жол", "newline"), ("жаңа абзац", "paragraph"), ("нүкте", "period"), ("үтір", "comma"),
               ("сұрақ белгісі", "question"), ("леп белгісі", "exclamation"), ("қос нүкте", "colon"),
               ("өшір", "undo"), ("көшіру", "copy"), ("пішімде", "format"), ("форматта", "format")],
    }.items()
    for phrase, action in rows
]  # fmt: skip

COMMANDS_VERSION = 1  # Of the list above. Settings of an older one get its new commands once, see `with_new`.
_NEW = {"format": 1}  # The version in which an action has come.


def with_new(commands: list[dict], version: int, taken: list[str], most: int) -> list[dict]:
    """Return the list of a person together with the commands that have come after `version`.

    `taken` are phrases that mean something else already, and `most` is how long the list may be.
    """
    used = {re.sub(r"\W+", " ", phrase).strip().lower() for phrase in (*taken, *(c["phrase"] for c in commands))}
    new = [c for c in DEFAULT_COMMANDS if _NEW.get(c["action"], 0) > version and c["phrase"] not in used]
    return [*commands, *new][: max(most, len(commands))]


# Ordinary expressions that contain a command word.
_NOT_BEFORE = {"точка": "зрения|отсч[её]та|опоры|кипения|невозврата", "nuqta": "nazar"}

_APOSTROPHES = "'ʻʼ‘’`´"


def phrase_pattern(phrase: str) -> str:
    """Match a phrase as whole words, with any apostrophe and any punctuation between the words."""
    words = re.findall(rf"[\w{_APOSTROPHES}]+", phrase)
    escaped = (re.sub(f"[{_APOSTROPHES}]", f"[{_APOSTROPHES}]", re.sub(r"\s", "", w)) for w in words)
    return r"[\s,.\-]+".join(escaped)


def bounded(pattern: str) -> str:
    return rf"(?<![\w{_APOSTROPHES}])(?:{pattern})(?![\w]|[{_APOSTROPHES}]\w)"


def _active(commands: list[dict], languages: list[str]) -> list[dict]:
    return [c for c in commands if c["phrase"].strip() and (c["lang"] == "all" or c["lang"] in languages)]


# The lists of the person change rarely, so what is made from them is kept. The key is the content of the list itself:
# a changed list, also one that was changed in place, never meets an old pattern.


@lru_cache(maxsize=1024)
def _whole(phrase: str) -> re.Pattern:
    return re.compile(phrase_pattern(phrase), re.I)


@lru_cache(maxsize=1024)
def _inside(phrase: str) -> re.Pattern:
    return re.compile(bounded(phrase_pattern(phrase)), re.I)


@lru_cache(maxsize=1024)
def _with_gaps(phrase: str, line_break: bool) -> re.Pattern:
    """Match the phrase of a command that inserts something, and the signs around it."""
    # Before a line break keep the end of the sentence, before a sign drop whatever the model guessed.
    # The look-behind starts a match only at the beginning of a gap; without it long gaps take quadratic time.
    before = r"(?<![ \t,])(?:[ \t]*,)?[ \t]*" if line_break else r"(?<![\s,.!?:;…])[\s,.!?:;…]*"
    after = r"[ \t]*[,.!?:;…]*[ \t]*"
    start = "" if line_break else r"(?<=\S)"  # A sign needs text before it.
    usual = _NOT_BEFORE.get(phrase.lower())
    usual = rf"(?!\s+(?:{usual}))" if usual else ""
    return re.compile(start + before + bounded(phrase_pattern(phrase)) + usual + after, re.I)


def whole_command(text: str, commands: list[dict], languages: list[str]) -> str | None:
    """Return the action when the whole text is the phrase of an enabled command."""
    bare = text.strip().strip(".,!?…").strip()
    for command in _active(commands, languages):
        if _whole(command["phrase"]).fullmatch(bare):
            return command["action"]
    return None


def apply_commands(text: str, commands: list[dict], languages: list[str], e2e: bool) -> tuple[str, str | None]:
    """Return the text with inserted signs, and the standalone action if the phrase was one."""
    active = _active(commands, languages)
    action = whole_command(text, commands, languages)
    if action in STANDALONE:
        return "", action
    if action in INSERT:
        return INSERT[action][0].strip(" "), None
    # Longer phrases first: "ikki nuqta" must win over "nuqta".
    for command in sorted(active, key=lambda c: -len(c["phrase"])):
        if command["action"] not in INSERT:
            continue
        sign = INSERT[command["action"]][0]
        glue = "" if "\n" in sign else " "
        text = _with_gaps(command["phrase"], "\n" in sign).sub(lambda _, s=sign + glue: s, text)
    text = re.sub(r"(?<![ \t])[ \t]+(\n|$)", r"\1", text)
    if e2e:
        text = re.sub(r"(^|[.!?]\s+|\n\s*)([^\W\d_])", lambda m: m.group(1) + m.group(2).upper(), text)
    return text.strip(" \t"), None


def _letters(text: str) -> str:
    return re.sub(r"\W+", "", text.lower())


def apply_dictionary(text: str, entries: list[dict]) -> str:
    """Replace what the model hears with the spelling the user wants."""
    letters = _letters(text)
    for sought, heard, write in _prepared(tuple((e["heard"], e["write"]) for e in entries)):
        if sought in letters:  # An imported dictionary is long; most words are not in the text.
            letters += _letters(write)
            text = _inside(heard).sub(lambda _, w=write: w, text)
    return text


@lru_cache(maxsize=4)
def _prepared(entries: tuple[tuple[str, str], ...]) -> list[tuple[str, str, str]]:
    """Return the useful entries with the letters to look for, the longest first."""
    rows = sorted(entries, key=lambda e: -len(e[0]))
    return [(_letters(heard), heard, write) for heard, write in rows if heard.strip() and write.strip()]
