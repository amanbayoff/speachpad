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

# Words that carry no fact: the style "rewrite" may leave them out. No "this" and no "it": "this year" is not "year".
_SPARE = {
    "uz": "demak xullas shunday shundan esa yana endi umuman aslida mana ana xo'sh men biz",
    "kk": "сонымен сосын енді тағы да де ал міне жалпы негізі мен біз",
    "ru": "значит итак ну вот так теперь ещё и а же я мы вообще просто",
}
_SPARE = {lang: set(words.split()) for lang, words in _SPARE.items()}
_SPARE_PHRASES = {
    "uz": "shuni aytish kerakki|qisqasi|nima desam ekan|bir so'z bilan aytganda|gap shundaki",
    "kk": "айта кету керек|қысқасы|қалай айтсам екен|бір сөзбен айтқанда|мәселе мынада",
    "ru": "короче говоря|короче|в общем|в принципе|как бы|как говорится|на самом деле|так сказать|дело в том что|"
    "хочу сказать что|надо сказать что",
}
_SPARE_PHRASES = {lang: [p.split() for p in phrases.split("|")] for lang, phrases in _SPARE_PHRASES.items()}
# Only at the beginning of a sentence these are mere links; elsewhere they carry meaning: "5 more", "bread and milk".
_OPENING = set(
    [
        "и",
        "а",
        "так",
        "ещё",
        "теперь",
        "yana",
        "endi",
        "shunday",
        "shundan",
        "demak",
        "тағы",
        "енді",
        "сонымен",
        "сосын",
    ]
)
_MORE = {"yana", "тағы", "ещё"}  # "5 more".
# Before these words of Uzbek and Kazakh, and after these of Russian, a small word is a part of the expression.
_BEFORE = set(
    [
        "bilan",
        "birga",
        "uchun",
        "haqida",
        "kabi",
        "tufayli",
        "sababli",
        "orqali",
        "qadar",
        "bo'yicha",
        "tomonidan",
        "yerda",
        "yerdan",
        "yerga",
        "kun",
        "kuni",
        "kunlar",
        "kunlari",
        "kunlarda",
        "safar",
        "payt",
        "paytda",
        "vaqt",
        "vaqtda",
        "holda",
        "narsa",
        "ham",
        "бірге",
        "қатар",
        "үшін",
        "туралы",
        "сияқты",
        "бойынша",
        "арқылы",
        "дейін",
        "кейін",
        "күні",
        "күндері",
        "күндерге",
        "жерде",
        "жерден",
        "жолы",
        "кезде",
        "себепті",
        "нәрсе",
        "да",
        "де",
    ]
)
_AFTER = set(
    [
        "в",
        "во",
        "на",
        "с",
        "со",
        "о",
        "об",
        "для",
        "по",
        "к",
        "ко",
        "из",
        "от",
        "за",
        "до",
        "у",
        "при",
        "над",
        "под",
        "через",
        "перед",
        "без",
        "кроме",
        "после",
        "про",
        "как",
    ]
)
_NO_COMMA = {"va", "hamda", "yoki", "және", "немесе"}  # No comma stands before them.
_FIXED = {("то", "же"), ("так", "же"), ("и", "мы"), ("и", "я")}
SHORT = 4  # In a sentence with fewer words every word matters.
LONG = 8  # Words in a row without any mark: here a comma may really be missing.
# These change the meaning when they are lost, so they are kept although they are short.
_FIRM = {
    "ru": set(["не", "ни", "нет", "без", "если", "или", "только", "кроме", "нельзя"]),
    "uz": set(["yo'q", "emas", "agar", "yoki", "faqat", "hech", "na"]),
    "kk": set(["жоқ", "емес", "егер", "немесе", "тек", "ешқандай", "ешкім"]),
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
    own: dict[int, str] | None = None  # All that a person has written after each word, when the text was not dictated.
    heads: dict[int, str] = field(default_factory=dict)  # And before it.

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
        rules["marks"] = {str(i): mark for i, mark in self.marks.items()}  # The engine guesses with them.
        if style == MARKS:
            # An exclamation mark cannot be told from the words, and it makes an address of a subject.
            return rules | {"lines": False, "stop": list(range(count)), "calls": self.letter}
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
        if self.letter:
            opening.remove(0)  # "Hello everybody" does not.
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
        spare = set()
        starts = [0, *(i for i in sorted(self.marks) if self.marks[i] in ".!?…:"), len(words)]
        for first, last in zip(starts, starts[1:], strict=False):
            sentence = words[first:last]
            if last - first < SHORT:
                continue
            for i in range(first, last):
                word, after = words[i], words[i + 1] if i + 1 < last else ""
                before = words[i - 1] if i > first else ""
                if word not in known or after in ("", *_BEFORE) or before in _AFTER or (before, word) in _FIXED:
                    continue
                if before[-1:].isdigit() or (word == "вообще" and after == "не"):  # "7 де": an ending of the number.
                    continue
                if word == "мен" and i > first and i not in self.marks:  # Not "I" but "and".
                    continue
                if word in _OPENING and (i > first or (word in _MORE and after[:1].isdigit())):
                    continue
                if word == "а" and "не" in sentence:
                    continue
                spare.add(i)
            if spare.issuperset(range(first, last)):
                spare -= set(range(first, last))
        for phrase in _SPARE_PHRASES.get(self.lang, []):
            for i in range(len(words) - len(phrase) + 1):
                if words[i : i + len(phrase)] == phrase:
                    spare.update(range(i, i + len(phrase)))
        return sorted(i for i in spare if i not in self.firm)

    def comma(self, word: int, following: int, mark: str) -> str:
        """Return the mark between two words of a line. In a text that has marks the person's own ones are right."""
        if not self.punctuated or mark not in ("", ","):
            return mark
        own = next((self.marks[i] for i in range(word + 1, following + 1) if i in self.marks), "")
        if own:
            return own if own in ",;" else mark or own
        if mark and following == word + 1:
            before = max((i for i in self.marks if i <= word), default=0)
            behind = min((i for i in self.marks if i > word), default=len(self.words))
            if behind - before < LONG or word == before or simple(self.words[following], self.kind) in _NO_COMMA:
                return ""
        return mark


def simple(word: str, kind: str) -> str:
    """Return a word the way it stands in the lists of this file."""
    word = fold(word)
    return _to_latin(word) if kind == "uz-cyrl" else word


def negative(word: str, kind: str) -> bool:
    """Whether the word says "not". Rather too often than too seldom."""
    lang, word = kind.split("-")[0], simple(word, kind)
    return word in _FIRM.get(lang, set()) or bool(lang in _NEGATIVE and _NEGATIVE[lang].fullmatch(word))


def make(text: str, lang: str, written: bool = False) -> Plan:
    """Read a text. Lines in it are kept: the person asked for them. `written` means that its marks are kept as well."""
    plan = Plan(text, language(lang, text), own={} if written else None)
    before = ""  # Marks without a word at the beginning.
    begins = True  # A capital letter at the beginning of a sentence says nothing about names.
    mark = ""
    for number, line in enumerate(text.split("\n")):
        first = True
        for token in line.split():
            word = _bare(token)
            if not word:
                if token in _DASHES:
                    plan.dashes.append(len(plan.words))
                if written and plan.words:
                    plan.own[len(plan.words) - 1] += f" {token}"
                else:
                    before += f"{token} "
                continue
            i = len(plan.words)
            if written:
                at = token.index(word)
                plan.heads[i], plan.own[i], before = before + token[:at], token[at + len(word) :], ""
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
