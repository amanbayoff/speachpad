"""Reads the answer of the model, checks it word by word against the dictation and turns it into a formatted text.

The text is built again from the words of the person: from the answer come only the places of marks, capitals, lines and
lists. So whatever the model or a broken driver writes, nothing but the dictated words can get into the document.
"""

import html
from dataclasses import dataclass, field

from speechpad.smart.plan import _AND, SOFT, Plan, fold, shown, simple

TITLE, TEXT, LIST = "title", "text", "list"
MAX_TITLE_WORDS = 7
_SMALL = {  # Words of a title that say nothing by themselves.
    "uz": "va uchun bilan haqida bo'yicha ham esa yoki uning reja rejasi ro'yxat ro'yxati xat hisobot hisoboti xati jadvali",
    "kk": "және үшін мен бен пен туралы бойынша да де немесе жоспар жоспары тізім тізімі хат хаты есеп есебі кестесі",
    "ru": "и в во на с со о об для по к из от за до у при над под или как что план список письмо отчёт рецепт",
}
_SMALL = {lang: set(words.split()) for lang, words in _SMALL.items()}

TITLE_GAP = 2  # So many words may be left out between two words of a title.


class Mismatch(Exception):
    """The answer is not the dictated text."""


@dataclass
class Block:
    """A title, a paragraph or a list."""

    kind: str
    lines: list[str] = field(default_factory=list)
    lead: bool = False  # The line before a list, in bold.


@dataclass
class Line:
    """A line of the answer while it is being checked."""

    item: bool
    words: list[tuple[int, str]] = field(default_factory=list)  # The number of a dictated word and what follows it.
    capitals: set[int] = field(default_factory=set)  # Words the answer begins with a capital letter.
    gap: bool = False  # An empty line stands before it.

    @property
    def first(self) -> int:
        return self.words[0][0]


def _lines(answer: str, plan: Plan, may_skip: set[int]) -> tuple[str, list[Line]]:
    """Find every word of the answer in the dictation. Raises `Mismatch`."""
    title, lines, position, gap = "", [], 0, False
    folded = [fold(w) for w in plan.words]
    for raw in answer.strip().split("\n"):
        raw = raw.replace("**", "").strip()
        if not raw:
            gap = True
            continue
        if raw.startswith("# ") and not lines and not title:
            title = raw[2:].strip()
            continue
        line = Line(raw.startswith("- "), gap=gap)
        gap = False
        for token in raw.removeprefix("- ").split():
            if token in "-–—" and line.words:
                line.words[-1] = (line.words[-1][0], line.words[-1][1] + " —")
                continue
            rest = fold(token)
            while rest:
                while position < len(folded) and not _fits(folded[position], rest) and position in may_skip:
                    position += 1
                if position >= len(folded) or not _fits(folded[position], rest):
                    raise Mismatch("word")
                rest, after = rest[len(folded[position]) :], ""
                if rest.startswith("-"):
                    rest, after = rest[1:], "-"
                    if not rest:
                        raise Mismatch("hyphen")
                elif rest:
                    if len(rest) > 1 or rest not in SOFT:
                        raise Mismatch("mark")
                    rest, after = "", rest
                line.words.append((position, after))
                if token[:1].isupper() and len(rest) == 0 and fold(token).startswith(folded[position]):
                    line.capitals.add(position)
                position += 1
        if not line.words:
            raise Mismatch("empty")
        lines.append(line)
    if any(i not in may_skip for i in range(position, len(folded))) or not lines:
        raise Mismatch("lost words")
    return title, lines


def _fits(word: str, rest: str) -> bool:
    return rest.startswith(word) and (
        len(rest) == len(word) or rest[len(word)] == "-" or (len(rest) == len(word) + 1 and rest[-1] in SOFT)
    )


def _word(plan: Plan, i: int, first: bool, names: set[str]) -> str:
    """Return the dictated word with the capital it needs here."""
    word = shown(plan.words[i])
    if first:
        return word[:1].upper() + word[1:]
    if i in plan.begins and i not in plan.names and fold(word) not in names and word[1:] == word[1:].lower():
        return word[:1].lower() + word[1:]  # It began a sentence and does not any more.
    return word


def _written(plan: Plan, line: Line, names: set[str], drop_and: bool, capitals: bool = False) -> str:
    words, first, out = line.words, True, []
    if drop_and and line.item and len(words) > 1 and simple(plan.words[words[0][0]], plan.kind) in _AND:
        words = words[1:]
    joined = False
    for number, (i, after) in enumerate(words):
        if number + 1 < len(words):
            after = plan.comma(i, words[number + 1][0], after)
        # In a text without marks the names have no capitals either, so there the model may put them.
        word = _word(plan, i, first or (capitals and i in line.capitals), names)
        out.append(word if joined or not out else f" {word}")
        out.append(after)
        joined = after == "-"
        first = after[:1] in (*".!?…",) if after else False
    return "".join(out)


def title_fits(title: str, plan: Plan) -> str:
    """Return the title when it says nothing that was not dictated, else an empty text."""
    title = title.strip().rstrip(".:;,").strip()
    words = title.split()
    if not words or len(words) > MAX_TITLE_WORDS:
        return ""
    known = {}
    for word in plan.words:
        known.setdefault(fold(word), word)
    if not _stands_together([fold(w.strip(SOFT)) for w in words], plan):
        return ""
    small, content, result = _SMALL.get(plan.lang, set()), 0, []
    for number, word in enumerate(words):
        bare = fold(word.strip(SOFT))
        source = known.get(bare) or next((w for f, w in known.items() if _related(bare, f)), None)
        if source is None:
            if simple(bare, plan.kind) not in small:
                return ""
        elif simple(bare, plan.kind) not in small:
            content += 1
        capital = source is not None and any(c.isupper() for c in source[1:]) and bare == fold(source)
        name = any(_related(bare, fold(plan.words[i])) or bare == fold(plan.words[i]) for i in plan.names)
        result.append(source if capital else word[:1].upper() + word[1:].lower() if name else word.lower())
        if number == 0 and not capital:
            result[0] = result[0][:1].upper() + result[0][1:]
    return shown(" ".join(result)) if content else ""


def _stands_together(title: list[str], plan: Plan) -> bool:
    """Whether the words of a title stand close together in the text and in this order.

    Words from different places make a new meaning: "last Saturday ... next year" is not "last year".
    """
    small, said = _SMALL.get(plan.lang, set()), [fold(w) for w in plan.words]
    title = [w for w in title if simple(w, plan.kind) not in small or w in said]
    # Uzbek and Kazakh words change with every ending, and the model makes mistakes there: only a shorter form is safe.
    same = _related if plan.lang == "ru" else lambda word, source: len(word) > 3 and source.startswith(word)

    def follows(position: int, rest: list[str]) -> bool:
        if not rest:
            return True
        near = range(position + 1, min(position + 2 + TITLE_GAP, len(said)))
        return any((said[i] == rest[0] or same(rest[0], said[i])) and follows(i, rest[1:]) for i in near) or (
            simple(rest[0], plan.kind) in small and follows(position, rest[1:])
        )

    return not title or any(
        (word == title[0] or same(title[0], word)) and follows(i, title[1:]) for i, word in enumerate(said)
    )


def _related(word: str, source: str) -> bool:
    """Whether two words are forms of one: the beginning is the same, only the ending differs."""
    if any(c.isdigit() for c in word + source) or min(len(word), len(source)) < 3:
        return False
    same = 0
    while same < min(len(word), len(source)) and word[same] == source[same]:
        same += 1
    longest = max(len(word), len(source))
    return same >= 3 and longest - same <= (3 if longest <= 7 else 6) and same * 2 >= longest


def read(answer: str, plan: Plan, may_skip: set[int], rewrite: bool = False) -> list[Block]:
    """Return the formatted text. Raises `Mismatch` when the answer is not the dictated text."""
    title, lines = _lines(answer, plan, may_skip)
    names = {fold(plan.words[i]) for i in plan.names}
    title = title_fits(title, plan) if title else ""
    blocks: list[Block] = []
    marks = []  # The person's own mark between a line and the list after it.
    for number, line in enumerate(lines):
        text = _written(plan, line, names, rewrite)
        before_list = number + 1 < len(lines) and lines[number + 1].item
        if line.item and blocks and (blocks[-1].kind == LIST or blocks[-1].lead):
            if blocks[-1].kind != LIST:
                marks.append(plan.marks.get(line.first, ":"))
                blocks.append(Block(LIST))
            blocks[-1].lines.append(text)
        elif before_list and text.endswith(":"):
            blocks.append(Block(TEXT, [text], lead=True))
        elif blocks and blocks[-1].kind == TEXT and not line.gap and not blocks[-1].lead:
            blocks[-1].lines.append(text)
        else:
            blocks.append(Block(TEXT, [text]))
    return _tidy(blocks, title, plan, marks)


def to_line(answer: str, plan: Plan) -> str:
    """Return the dictated words with the marks of the answer. Lines the person asked for stay. Raises `Mismatch`."""
    _, lines = _lines(answer, plan, set())
    names = {fold(plan.words[i]) for i in plan.names}
    texts = [_written(plan, line, names, drop_and=False, capitals=True) for line in lines]
    texts[-1] = _ended(texts[-1])
    return "\n".join(texts)


def _tidy(blocks: list[Block], title: str, plan: Plan, marks: list[str]) -> list[Block]:
    result: list[Block] = []
    for block in blocks:
        if block.kind == LIST:
            mark = marks.pop(0)
            block.lines = [line.rstrip(",;: ") for line in block.lines]
            if len(block.lines) == 1:  # One thing is not a list.
                lead, line = result.pop(), block.lines[0]
                first = line.split()[0].strip(SOFT)
                ends = mark in ".!?…"
                if not ends and first not in map(shown, plan.words) and first[1:] == first[1:].lower():
                    line = line[:1].lower() + line[1:]
                block = Block(TEXT, [f"{lead.lines[0].rstrip(':')}{mark} {_ended(line)}"])
            elif any(line[-1] in ".!?…" for line in block.lines):
                block.lines = [_ended(line) for line in block.lines]
        elif not block.lead:
            block.lines[-1] = _ended(block.lines[-1])
        result.append(block)
    if title:
        head = result[0]
        same = [fold(w.strip(SOFT)) for w in head.lines[0].split()] if len(head.lines) == 1 else []
        wanted = [fold(w) for w in title.split()]
        if head.kind == TEXT and same and len(same) <= MAX_TITLE_WORDS and _alike(wanted, same):
            result[0] = Block(TITLE, [head.lines[0].rstrip(".:")])  # The person has said the title already.
        elif head.lead and same[: len(wanted)] == wanted:
            pass  # The bold line says the same, only whole.
        elif len(wanted) < 4 or [fold(w.strip(SOFT)) for w in head.lines[0].split()][: len(wanted)] != wanted:
            result.insert(0, Block(TITLE, [title]))
    return result


def _alike(a: list[str], b: list[str]) -> bool:
    return sum(any(x == y or _related(x, y) for y in b) for x in a) == len(a) and len(b) - len(a) <= 2


def _ended(text: str) -> str:
    return text if text[-1] in ".!?…" else text.rstrip(",;: ") + "."


def to_plain(blocks: list[Block]) -> str:
    """Return the text without any signs of formatting, for programs that know only plain text."""
    parts = []
    for block in blocks:
        text = "\n".join(f"- {line}" if block.kind == LIST else line for line in block.lines)
        after_lead = parts and blocks[len(parts) - 1].lead
        parts.append(text if not parts else ("\n" if after_lead else "\n\n") + text)
    return "".join(parts)


def to_html(blocks: list[Block]) -> str:
    """Return the text for programs that know formatting. Everything the person said is escaped."""
    parts = []
    for block in blocks:
        lines = [html.escape(line) for line in block.lines]
        if block.kind == TITLE:
            parts.append(f"<h2>{lines[0]}</h2>")
        elif block.kind == LIST:
            parts.append("<ul>" + "".join(f"<li>{line}</li>" for line in lines) + "</ul>")
        else:
            text = "<br>".join(lines)
            parts.append(f"<p><b>{text}</b></p>" if block.lead else f"<p>{text}</p>")
    return "".join(parts)


def convert(blocks: list[Block], change) -> list[Block]:
    """Return the same text after `change` was applied to every line, for example another alphabet."""
    return [Block(b.kind, [change(line) for line in b.lines], b.lead) for b in blocks]


def pack(blocks: list[Block]) -> list:
    """Return a form for JSON."""
    return [[b.kind, b.lines, b.lead] for b in blocks]


def unpack(data: object) -> list[Block]:
    """Read the form of `pack`. Raises `ValueError` for anything else."""
    try:
        blocks = [Block(kind, lines, lead) for kind, lines, lead in data]
        good = all(
            b.kind in (TITLE, TEXT, LIST)
            and isinstance(b.lead, bool)
            and b.lines
            and all(isinstance(line, str) for line in b.lines)
            for b in blocks
        )
    except (TypeError, ValueError) as error:
        raise ValueError("Not a formatted text") from error
    if not good:
        raise ValueError("Not a formatted text")
    return blocks
