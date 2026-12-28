"""Splits a dictated text into words and says what the model may do with each of them."""

import re
from dataclasses import dataclass, field

from speechpad.smart.prompts import MARKS, REWRITE

SOFT = ".,!?:;…"  # The model decides about these marks at the end of a word.
_DASHES = {"-", "–", "—"}
_APOSTROPHES = str.maketrans(dict.fromkeys("ʻʼ‘’`´", "'"))
# The marks of Markdown inside a dictated text travel as these letters, so they never become formatting.
_HIDDEN = {"*": "\ue000", "#": "\ue001", "-": "\ue002", "–": "\ue003", "—": "\ue004"}
_SHOWN = str.maketrans({v: k for k, v in _HIDDEN.items()})
_SHORT_FORM = re.compile(r"(?:[^\W\d_]{1,3}\.){2,}|[A-ZА-ЯЁҚҒҲЎӘӨҮҰҢІ]\.")

MAX_SENTENCE = 16  # A longer stretch without any mark is not one sentence.
TITLE_WORDS = 30
GREETINGS = (
    "assalom salom hurmatli muhtaram aziz құрметті сәлем ассалау қымбатты армысыз здравствуй уважаем дорог "
    "привет добрый dear hello hi"
)
GREETINGS = tuple(GREETINGS.split())
_AND = {"va", "hamda", "yoki", "және", "мен", "немесе", "әрі", "и", "или", "а", "and", "or"}

# Words that carry no fact: the style "rewrite" may leave them out.
_SPARE = {
    "uz": "demak xullas shunday shundan esa yana endi umuman aslida mana ana xo'sh men biz u ular bu shu o'sha unda uni "
    "unga ularni ekan juda",
    "kk": "сонымен сосын енді тағы да де ал міне жалпы негізі мен біз ол олар бұл осы сол онда оны оған оларды екен өте",
    "ru": "значит итак ну вот так теперь ещё и а же я мы он она оно они это этот эта эти этого этой её их вообще просто",
}
_SPARE = {lang: set(words.split()) for lang, words in _SPARE.items()}
_SPARE_PHRASES = {
    "uz": "shuni aytish kerakki|qisqasi|nima desam ekan|bir so'z bilan aytganda|gap shundaki",
    "kk": "айта кету керек|қысқасы|қалай айтсам екен|бір сөзбен айтқанда|мәселе мынада",
    "ru": "короче говоря|короче|в общем|в принципе|как бы|как говорится|на самом деле|так сказать|дело в том что|"
    "хочу сказать что|надо сказать что",
}
_SPARE_PHRASES = {lang: [p.split() for p in phrases.split("|")] for lang, phrases in _SPARE_PHRASES.items()}
# These change the meaning when they are lost, so they are kept although they are short.
_FIRM = {
    "ru": set("не ни нет без если или только кроме нельзя".split()),
    "uz": set("yo'q emas agar yoki faqat hech na".split()),
    "kk": set("жоқ емес егер немесе тек ешқандай ешкім".split()),
}
_NEGATIVE = {
    "uz": re.compile(r"[a-z']{2,}?m(?:a|ay|as)(?:$|y|s|d|n|g|m|b|sl|slik).*"),
    "kk": re.compile(r"[а-яәіңғүұқөһё]{2,}?(?:ма|ме|ба|бе|па|пе)(?:й|с|ң|ғ|г|д|т|п|$).*"),
    "ru": re.compile(r"не.{3,}|без.{3,}"),
}


def fold(word: str) -> str:
    """Return the word for comparing: small letters and one kind of apostrophe."""
    return word.lower().replace("i̇", "i").translate(_APOSTROPHES)


def shown(text: str) -> str:
    """Put the characters back that were hidden from Markdown."""
    return text.translate(_SHOWN)


def _to_latin(word: str) -> str:
    from speechpad.text.translit import cyrillic_to_latin

    return cyrillic_to_latin(word)


def language(lang: str, text: str) -> str:
    """Return the kind of prompt: Uzbek has two alphabets."""
    if sum("\u0400" <= c <= "\u04ff" for c in text) * 2 > sum(map(str.isalpha, text)):
        low = text.lower()
        # The guess of languages.py expects Latin: the model writes Uzbek so. Here a person may paste any text.
        if lang == "uz" or (lang not in ("be", "tg", "ba", "tt") or "ў" in low) and _is_uzbek(low):
            return "uz-cyrl"
    return lang


def _is_uzbek(low: str) -> bool:
    return any(c in low for c in "ўҳ") and not any(c in low for c in "әңүұіөһӣӯҷ")


def _bare(token: str) -> str:
    """Take the marks at the end off a word. A lonely mark becomes nothing."""
    if token in _DASHES:
        return ""
    if _SHORT_FORM.fullmatch(token):
        return token
    return token.rstrip(SOFT).lstrip(".,!?:;…")


def _hide(word: str) -> str:
    word = word.replace("*", _HIDDEN["*"])
    return _HIDDEN[word[0]] + word[1:] if word[0] in "#-–—" else word


@dataclass
class Plan:
    """The words of a piece of text."""

    text: str
    kind: str  # The language of the prompt.
    words: list[str] = field(default_factory=list)
    new_lines: list[int] = field(default_factory=list)  # The person said "new line" before these words.
    names: set[int] = field(default_factory=set)
    firm: set[int] = field(default_factory=set)  # Numbers, names, negations: never left out.
    begins: set[int] = field(default_factory=set)  # First words of sentences.
    dashes: list[int] = field(default_factory=list)  # A dash stands before these words.
    titled: bool = False  # Whether the text gets a title.
    marks: dict[int, str] = field(default_factory=dict)  # The punctuation before these words.

    @property
    def lang(self) -> str:
        return self.kind.split("-")[0]

    @property
    def punctuated(self) -> bool:
        """Whether the text has sentences already: the model hears them, the "raw" kind of text has none."""
        inner = sum(mark in ".!?…" for mark in self.marks.values())
        ended = self.text.strip()[-1:] in (*".!?…",)
        return (ended or inner > 0) and len(self.words) / (inner + 1) <= MAX_SENTENCE

    @property
    def letter(self) -> bool:
        """Whether this is a letter to somebody: it begins with a greeting and gets no title."""
        return any(simple(w, self.kind).startswith(GREETINGS) for w in self.words[:3])

    def rules(self, style: str) -> dict:
        """Return what the engine gets together with the text."""
        count = len(self.words)
        rules = {"keep": style != REWRITE, "words": self.words, "new_lines": self.new_lines, "dash": self.dashes}
        if style == MARKS:
            return rules | {"lines": False, "stop": list(range(count))}
        stop, item, colon = self._places()
        rules |= {"stop": stop, "item": item, "colon": colon, "title": self.titled}
        if style == REWRITE:
            rules |= {"bold": True, "spare": self.spare()}
        return rules

    def _places(self) -> tuple[list[int], list[int], list[int]]:
        """Return where a sentence, an item of a list and a line before a list may end."""
        stop, item, colon = [], [], []
        ends = [i for i in sorted(self.marks) if self.marks[i] in ".!?…:;"]
        opening = {0, *self.new_lines}  # Only the first sentence of a part announces what comes next.
        for first, last in zip([0, *ends], [*ends, len(self.words)], strict=True):
            inside = list(range(first + 1, last))
            commas = [i for i in inside if i in self.marks]
            stop.append(first)
            if last < len(self.words) and (first in opening or self.marks[last] == ":"):
                colon.append(last)
            if len(commas) < 2 and last - first <= MAX_SENTENCE:
                continue
            numbers = [i for i in inside if self.words[i][0].isdigit()]
            before = inside if len(commas) < 2 else [i for i in inside if first + 3 <= i <= commas[0]]
            colon.extend(before if len(numbers) < 2 else [i for i in before if i <= numbers[0]][-1:])
            if len(commas) < 2:  # Said in one breath: only the model can tell.
                stop.extend(inside)
                item.extend(inside)
            else:  # An enumeration.
                item.extend({*commas, *(i for i in inside if simple(self.words[i], self.kind) in _AND)})
        return sorted(stop), sorted({*item, *stop}), sorted(colon)

    def spare(self) -> list[int]:
        """Return the words that may be left out: they carry no fact."""
        known, words = _SPARE.get(self.lang, set()), [simple(w, self.kind) for w in self.words]
        spare = {i for i, word in enumerate(words) if word in known}
        for phrase in _SPARE_PHRASES.get(self.lang, []):
            for i in range(len(words) - len(phrase) + 1):
                if words[i : i + len(phrase)] == phrase:
                    spare.update(range(i, i + len(phrase)))
        return sorted(i for i in spare if i not in self.firm)


def simple(word: str, kind: str) -> str:
    """Return a word the way it stands in the lists of this file."""
    word = fold(word)
    return _to_latin(word) if kind == "uz-cyrl" else word


def negative(word: str, kind: str) -> bool:
    """Whether the word says "not". Rather too often than too seldom."""
    lang, word = kind.split("-")[0], simple(word, kind)
    return word in _FIRM.get(lang, set()) or bool(lang in _NEGATIVE and _NEGATIVE[lang].fullmatch(word))


def make(text: str, lang: str) -> Plan:
    """Read a text. Lines in it are kept: the person asked for them."""
    plan = Plan(text, language(lang, text))
    begins = True  # A capital letter at the beginning of a sentence says nothing about names.
    mark = ""
    for number, line in enumerate(text.split("\n")):
        first = True
        for token in line.split():
            word = _bare(token)
            if not word:
                if token in _DASHES:
                    plan.dashes.append(len(plan.words))
                continue
            i = len(plan.words)
            if mark and i:
                plan.marks[i] = mark
            if first and number and i:
                plan.new_lines.append(i)
            first = False
            plan.words.append(_hide(word))
            if begins:
                plan.begins.add(i)
            if word.lower() == "это" and i and not begins:
                plan.dashes.append(i)
            capital = any(c.isupper() for c in word)
            if capital and (not begins or any(c.isupper() for c in word[1:])):
                plan.names.add(i)
            if i in plan.names or any(c.isdigit() for c in word) or not word[0].isalpha() or negative(word, plan.kind):
                plan.firm.add(i)
            begins = token[-1] in ".!?…:"
            mark = token[-1] if token[-1] in SOFT and word != token else ""
        begins = True
    plan.titled = len(plan.words) >= TITLE_WORDS and not plan.letter
    return plan
