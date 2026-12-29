"""What an AI service is asked to do with a text: the instructions, the limits and the way through a long text."""

import re
from collections.abc import Generator
from dataclasses import dataclass

from speechpad import ai, long_text
from speechpad.i18n import tr
from speechpad.languages import LANGUAGES, guess_language
from speechpad.text.pipeline import uzbek

TRANSLATE, FIX, FORMAL, SIMPLE, SHORTER, LONGER = (
    f"ai.{name}" for name in ("translate", "fix", "formal", "simple", "shorter", "longer")
)
SUMMARY, TASKS, ASK, SPEAK, QUESTION, CHECK = (
    f"ai.{name}" for name in ("summary", "tasks", "ask", "speak", "question", "check")
)
OWN = "own."
CHANGES = (TRANSLATE, FIX, FORMAL, SIMPLE, SHORTER, LONGER)  # A long text is changed piece by piece.
AUTO = (FIX, FORMAL, SIMPLE, SHORTER)  # What may be done with every dictation.

# The languages for a translation: those of the speech recognition and some more that people need here.
TARGETS = LANGUAGES | {
    "tr": "Турецкий", "ar": "Арабский", "zh": "Китайский", "ko": "Корейский", "ja": "Японский",
}  # fmt: skip
_ENGLISH = {
    "uz": "Uzbek", "kk": "Kazakh", "ru": "Russian", "en": "English", "az": "Azerbaijani", "hy": "Armenian",
    "ba": "Bashkir", "be": "Belarusian", "ka": "Georgian", "es": "Spanish", "it": "Italian", "ky": "Kyrgyz",
    "de": "German", "nl": "Dutch", "pl": "Polish", "pt": "Portuguese", "ro": "Romanian", "tg": "Tajik",
    "tt": "Tatar", "tk": "Turkmen", "fr": "French", "tr": "Turkish", "ar": "Arabic", "zh": "Chinese",
    "ko": "Korean", "ja": "Japanese",
}  # fmt: skip

LOCAL_PIECE, PIECE = 500, 2500  # Words. Models on this computer read only a few pages at once and forget the rest.
LOCAL_ONE, ONE = 800, 10_000  # The most for a task that cannot be done piece by piece.
MOST = 60_000  # Words of any text.
MAX_ORDER = 4000  # Letters of a task.
NOTHING = "-"  # What the model writes when there is nothing to say.

RULES = (
    "Write only the result: no greeting, no explanation, no comment, no quotation marks around it and no Markdown "
    "signs such as ** or #."
)
SAME = (
    "Write in the same language and the same alphabet as the text: Cyrillic letters stay Cyrillic, Latin letters stay "
    "Latin."
)
KEEP = "Keep all facts, names, numbers and dates."
DO = {
    FIX: (
        "Correct the mistakes of spelling, grammar and punctuation in the text and put it in order. Do not translate "
        "it, do not change its meaning, do not add anything and do not answer questions in it."
    ),
    FORMAL: "Rewrite the text in a formal, polite, businesslike style.",
    SIMPLE: "Rewrite the text in simple, clear words and short sentences.",
    SHORTER: "Make the text about half as long. Leave out what is repeated or not important.",
    LONGER: "Rewrite the text in more detail and connect its thoughts. Do not invent facts that are not in it.",
    SUMMARY: "Sum up the text in a few short sentences or points: what it is about and what is important or decided.",
    TASKS: (
        "Find every task, promise and agreement in the text: what has to be done, who does it and until when, if the "
        "text says so. Write one per line, each line begins with '- '. Do not invent any. If there is none, write "
        f"only {NOTHING}"
    ),
}


@dataclass(frozen=True)
class Task:
    """What the person wants. `order` are the own words of the person."""

    action: str
    order: str = ""
    language: str = ""

    @property
    def translates(self) -> bool:
        """Whether the result is in another language."""
        return self.action in (TRANSLATE, SPEAK)


def title(task: Task, names: dict[str, str]) -> str:
    """Return the name of a task for the person. `names` are the actions of the person."""
    if task.translates:
        return tr("Перевод: {language}", language=tr(TARGETS.get(task.language, task.language)))
    known = {
        FIX: tr("Исправление ошибок"), FORMAL: tr("Официальный стиль"), SIMPLE: tr("Проще"), SHORTER: tr("Короче"),
        LONGER: tr("Подробнее"), SUMMARY: tr("Краткое содержание"), TASKS: tr("Список задач"),
        ASK: tr("Своё задание"), QUESTION: tr("Ответ на вопрос"),
    }  # fmt: skip
    return known.get(task.action) or names.get(task.action, "")


def piece(connection: dict) -> int:
    """Return how many words go to the model at once."""
    return LOCAL_PIECE if ai.is_local(connection["url"]) else PIECE


def _count(text: str) -> int:
    return max(len(text.split()), len(text) // 20)  # Some languages have no spaces.


def refusal(task: Task, text: str, connection: dict) -> str:
    """Say why a text cannot be sent, or return an empty string."""
    whole = task.action in (ASK, CHECK) or task.action.startswith(OWN)
    most = (LOCAL_ONE if ai.is_local(connection["url"]) else ONE) if whole else MOST
    if (count := _count(text)) > most:
        return tr("Текст слишком длинный: {words} слов из {most}. Выделите его по частям.", words=count, most=most)
    if not text.strip() and not task.order.strip():
        return tr("Напишите, что нужно сделать")
    return ""


def _limit(action: str, text: str) -> int:
    """Return how many letters an answer may have. A model that does not stop must not fill the text of a person."""
    size = len(text)
    if action in (FIX, FORMAL, SIMPLE, SHORTER):
        return 3 * size + 200
    if action in (TRANSLATE, SPEAK, SUMMARY, TASKS):
        return 4 * size + 1000
    if action == LONGER:
        return 8 * size + 2000
    return 4 * size + 60_000


def _translation(language: str) -> str:
    script = {"uz": " with Latin letters (o', g', sh, ch)", "kk": " with Cyrillic letters"}.get(language, "")
    return (
        f"Translate the text into {_ENGLISH[language]}{script}. Translate everything and only what is there. Keep the "
        "meaning, the names, the numbers and the paragraphs."
    )


def _spoken(text: str) -> str:
    """Tell the model the language of a text when it is one that models like to mix up."""
    low = text[:2000].lower()
    cyrillic = sum("\u0400" <= c <= "\u04ff" for c in low) * 2 > sum(c.isalpha() for c in low)
    lang = guess_language(low, ["uz", "kk", "ru"])
    if cyrillic and re.search("[ўқғҳ]", low) and not re.search("[әңөұүіӣӯҷ]", low):
        lang = "uz"  # The guesser knows only the Latin letters: Uzbek is always recognised with them.
    if lang not in ("uz", "kk"):
        return ""
    return f" The text is {_ENGLISH[lang]} in the {'Cyrillic' if cyrillic else 'Latin'} alphabet."


def instruction(task: Task, connection: dict, text: str) -> str:
    """Return what the model has to do with a text."""
    if task.translates:
        return f"{_translation(task.language)}\n{RULES}"
    if task.action in DO:
        own = connection["prompt"].strip() if task.action == FIX else ""
        return f"{own or DO[task.action]} {'' if own else KEEP}\n{SAME}{_spoken(text)}\n{RULES}"
    if not text:
        return f"Do the task of the user. Write in the language and the alphabet of the task, unless it asks for others.\n{RULES}"
    return (
        f"Do this task of the user with the text:\n{task.order.strip()}\n\n"
        f"Unless the task asks for something else: {SAME}{_spoken(text)}\n{RULES}"
    )


Asked = tuple[str, str, int]  # The instruction, the message and the most letters of the answer.
Steps = Generator[Asked, str, str]


def _about(order: str, text: str, limit: int) -> Asked:
    message, marks = ai.wrap(text)
    return f"{order}\n\n{marks}", message, limit


def count(task: Task, text: str, size: int) -> int:
    """Return how many requests a text needs at least."""
    if task.action not in (*CHANGES, SPEAK, SUMMARY, TASKS, QUESTION):
        return 1
    pieces = len(long_text.split(text, size))
    return pieces + (pieces > 1 and task.action in (SUMMARY, QUESTION))


def steps(task: Task, text: str, connection: dict) -> Steps:
    """Yield one request after another, take the answers, and return the result."""
    size = piece(connection)
    action = task.action
    if action == CHECK:
        return (yield instruction(task, connection, ""), task.order, 2000)
    if action in CHANGES or action == SPEAK:
        return (yield from _changed(task, text, connection, size))
    if action == SUMMARY:
        return (yield from _summary(text, connection, size))
    if action == TASKS:
        found = []
        for part in long_text.split(text, size):
            found.append((yield _about(instruction(task, connection, part), part, _limit(action, part))))
        return "\n".join(f"- {line}" for line in long_text.lines(found))
    if action == QUESTION:
        return (yield from _reply(task.order, text, connection, size))
    if not text.strip():
        return (yield instruction(task, connection, ""), task.order, _limit(action, task.order))
    return (yield _about(instruction(task, connection, text), text, _limit(action, text)))


def _changed(task: Task, text: str, connection: dict, size: int) -> Steps:
    result = []
    for part in long_text.split(text, size):
        before, core, after = long_text.around(part)
        if core:
            answer = yield _about(instruction(task, connection, core), core, _limit(task.action, core))
            core = ai.tidy(answer, core)
        result += [before, core, after]
    return "".join(result)


def _shrunk(texts: list[str], order: str, size: int, enough: int) -> Generator[Asked, str, list[str]]:
    """Sum up texts until they fit into one request."""
    while len(texts) > enough and len(joined := long_text.groups(texts, size)) > 1:
        shorter = []
        for text in joined:
            shorter.append((yield _about(order, text, _limit(SUMMARY, text))))
        if len(" ".join(shorter).split()) >= len(" ".join(texts).split()):  # The model does not make it shorter.
            texts = shorter
            break
        texts = shorter
    return texts


def _summary(text: str, connection: dict, size: int) -> Steps:
    order = instruction(Task(SUMMARY), connection, text)
    parts = long_text.split(text, size)
    if len(parts) == 1:
        return (yield _about(order, text, _limit(SUMMARY, text)))
    found = []
    for number, part in enumerate(parts, 1):
        note = f"\nThis is part {number} of {len(parts)} of a long text."
        found.append((yield _about(order + note, part, _limit(SUMMARY, part))))
    found = yield from _shrunk(found, order, size, 1)
    whole = "\n\n".join(found)
    join = (
        "The text consists of summaries of the parts of one long text, in their order. Make one summary of the whole "
        f"out of them. Leave out what is said twice, but nothing important. {KEEP}\n{SAME}{_spoken(text)}\n{RULES}"
    )
    return (yield _about(join, whole, _limit(SUMMARY, whole)))


def _reply(question: str, text: str, connection: dict, size: int) -> Steps:
    about = f"The question of the user about the text:\n{question.strip()}\n\n"
    language = "Write in the language and the alphabet of the question."
    final = (
        f"{about}Answer it from the text only. If the answer is not there, say so and do not invent one. {language}\n"
        f"{RULES}"
    )
    parts = long_text.split(text, size)
    if len(parts) == 1:
        return (yield _about(final, text, _limit(QUESTION, text)))
    found = []
    for number, part in enumerate(parts, 1):
        order = (
            f"{about}This is part {number} of {len(parts)} of a long text. Write down everything in this part that "
            f"helps to answer, with names, numbers and dates. If there is nothing, write only {NOTHING}\n{SAME}\n{RULES}"
        )
        answer = yield _about(order, part, _limit(SUMMARY, part))
        if answer.strip(" .\n") not in (NOTHING, "–", "—", ""):
            found.append(answer)
    if not found:
        return tr("В тексте нет ответа на этот вопрос.")
    order = f"{about}Keep only what helps to answer, with names, numbers and dates.\n{SAME}\n{RULES}"
    found = yield from _shrunk(found, order, size, 1)
    notes = "\n\n".join(found)
    return (yield _about(f"{final}\nThe text consists of notes from all parts.", notes, _limit(QUESTION, notes)))


def finished(task: Task, text: str, result: str, alphabet: str) -> str:
    """Return the result as the person gets it. It is empty when there is nothing."""
    if task.action not in (*CHANGES, SPEAK):
        result = ai.tidy(result, text)
    if task.translates and task.language == "uz":
        result = uzbek(result, alphabet)
    return result
