"""Voice commands and the personal dictionary, applied to recognised text."""

import re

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
STANDALONE = {"undo": "Отменить ввод", "copy": "Копировать"}
ACTIONS = {**{key: title for key, (_, title) in INSERT.items()}, **STANDALONE}

DEFAULT_COMMANDS = [
    {"phrase": phrase, "action": action, "lang": lang}
    for lang, rows in {
        "uz": [("yangi qator", "newline"), ("yangi xatboshi", "paragraph"), ("nuqta", "period"), ("vergul", "comma"),
               ("so'roq belgisi", "question"), ("undov belgisi", "exclamation"), ("ikki nuqta", "colon"),
               ("o'chir", "undo"), ("nusxa ol", "copy")],
        "ru": [("новая строка", "newline"), ("новый абзац", "paragraph"), ("точка", "period"), ("запятая", "comma"),
               ("вопросительный знак", "question"), ("восклицательный знак", "exclamation"), ("двоеточие", "colon"),
               ("удали", "undo"), ("отмени последнее", "undo"), ("скопируй", "copy")],
        "kk": [("жаңа жол", "newline"), ("жаңа абзац", "paragraph"), ("нүкте", "period"), ("үтір", "comma"),
               ("сұрақ белгісі", "question"), ("леп белгісі", "exclamation"), ("қос нүкте", "colon"),
               ("өшір", "undo"), ("көшіру", "copy")],
    }.items()
    for phrase, action in rows
]  # fmt: skip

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


def whole_command(text: str, commands: list[dict], languages: list[str]) -> str | None:
    """Return the action when the whole text is the phrase of an enabled command."""
    bare = text.strip().strip(".,!?…").strip()
    for command in _active(commands, languages):
        if re.fullmatch(phrase_pattern(command["phrase"]), bare, re.I):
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
        # Before a line break keep the end of the sentence, before a sign drop whatever the model guessed.
        # The look-behind starts a match only at the beginning of a gap; without it long gaps take quadratic time.
        before = r"(?<![ \t,])(?:[ \t]*,)?[ \t]*" if "\n" in sign else r"(?<![\s,.!?:;…])[\s,.!?:;…]*"
        after = r"[ \t]*[,.!?:;…]*[ \t]*"
        glue = "" if "\n" in sign else " "
        start = "" if "\n" in sign else r"(?<=\S)"  # A sign needs text before it.
        usual = _NOT_BEFORE.get(command["phrase"].lower())
        usual = rf"(?!\s+(?:{usual}))" if usual else ""
        phrase = start + before + bounded(phrase_pattern(command["phrase"])) + usual + after
        text = re.sub(phrase, lambda _, s=sign + glue: s, text, flags=re.I)
    text = re.sub(r"(?<![ \t])[ \t]+(\n|$)", r"\1", text)
    if e2e:
        text = re.sub(r"(^|[.!?]\s+|\n\s*)([^\W\d_])", lambda m: m.group(1) + m.group(2).upper(), text)
    return text.strip(" \t"), None


def _letters(text: str) -> str:
    return re.sub(r"\W+", "", text.lower())


def apply_dictionary(text: str, entries: list[dict]) -> str:
    """Replace what the model hears with the spelling the user wants."""
    letters = _letters(text)
    for entry in sorted(entries, key=lambda e: -len(e["heard"])):
        if _letters(entry["heard"]) not in letters:  # An imported dictionary is long; most words are not in the text.
            continue
        if entry["heard"].strip() and entry["write"].strip():
            letters += _letters(entry["write"])
            text = re.sub(bounded(phrase_pattern(entry["heard"])), lambda _, e=entry: e["write"], text, flags=re.I)
    return text
