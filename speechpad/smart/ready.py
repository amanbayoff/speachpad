"""Formats a text that somebody has written already. Its lists, lines and marks stay; only long paragraphs are put in order."""

import re
import threading

from speechpad.smart import engine, markup, plan, prompts
from speechpad.smart.markup import LIST, TEXT, Block

LEAST = 5  # Words. With fewer the model has nothing to put in order, see tests/format/README.md.
LINE = 12  # Among other lines a shorter one is a headline, a verse or an item: it stays as it is.
MOST = engine.MAX_WORDS
ENOUGH = 20  # A paragraph with so many words does not need the next sentence.
GREETING = 6  # So many words with "!" at the beginning are a greeting, which stands alone.

_ITEM = re.compile(r"(?P<indent>\s*)(?P<mark>[-–—•*·▪◦●○■✓✔➢►]|\(?\d{1,3}[.)]|[^\W\d_][.)])\s+(?=\S)")
_ENDS = (*".!?…:;",)
_WRAPPED = 40  # A line of a letter that was broken by a program is at least so long.


def lines_of(text: str) -> list[str]:
    """Return the lines whatever separates them. Word writes a line break inside of a paragraph as a vertical tab."""
    return re.sub(r"\r\n?|[\v\f\u2028\u2029]", "\n", text).split("\n")


def is_table(text: str) -> bool:
    """Whether there are tabs that do not only move a line or stand behind the mark of an item."""
    items = ((_ITEM.match(line), line) for line in lines_of(text) if "\t" in line)
    return any("\t" in line[item.end() if item else 0 :].strip() for item, line in items)


def _joined(lines: list[str]) -> list[str]:
    """Put a paragraph together again when a program has broken it into lines of one length."""
    longest = max(map(len, lines))
    inner = list(zip(lines, lines[1:], strict=False))
    if len(lines) < 3 or longest < _WRAPPED or any(len(line) < longest * 0.7 for line in lines[:-1]):
        return lines
    flowing = sum(not a.rstrip().endswith(_ENDS) and b.lstrip()[:1].islower() for a, b in inner)
    return [" ".join(line.strip() for line in lines)] if flowing * 2 >= len(inner) else lines


def parts(text: str) -> list[str | Block]:
    """Divide a text into paragraphs for the model and blocks that stay as they are."""
    result: list[str | Block] = []
    group: list[str] = []

    def keep(line: str, kind: str, fresh: bool) -> None:
        last = result[-1] if result and not fresh else None
        if isinstance(last, Block) and last.kind == kind:
            last.lines.append(line)
            return
        if kind == LIST and isinstance(last, Block) and len(last.lines) == 1 and last.lines[0].endswith(":"):
            last.lead = True
        result.append(Block(kind, [line]))

    def close() -> None:
        whole = [] if not group else group if any(map(_ITEM.match, group)) else _joined(group)
        for number, line in enumerate(whole):
            item = _ITEM.match(line)
            if item and item["mark"] == "-" and not item["indent"]:
                keep(line[item.end() :].rstrip(), LIST, not number)
            elif item:
                keep(f"{item['indent']}{item['mark']} {line[item.end() :].rstrip()}", TEXT, not number)
            elif len(line.split()) >= least:
                result.append(line.strip())
            else:
                keep(line.rstrip(), TEXT, not number)
        group.clear()

    lines = lines_of(text)
    least = LEAST if sum(bool(line.strip()) for line in lines) == 1 else LINE
    for line in lines:
        if line.strip():
            group.append(line)
        else:
            close()
    close()
    return result


def words(text: str) -> int:
    """Return how many words the model would get."""
    return sum(len(part.split()) for part in parts(text) if isinstance(part, str))


def _together(blocks: list[Block]) -> list[Block]:
    """Join the shortest paragraphs with their neighbours: the model likes to give every sentence its own."""
    result: list[Block] = []
    for block in blocks:
        last = result[-1] if result else None
        if (
            last
            and all(b.kind == TEXT and not b.lead and len(b.lines) == 1 for b in (last, block))
            and len(last.lines[0].split()) < ENOUGH
            and not (len(result) == 1 and last.lines[0][-1] in "!," and len(last.lines[0].split()) <= GREETING)
        ):
            last.lines[0] += f" {block.lines[0]}"
        else:
            result.append(block)
    return result


def _said(text: str) -> list[str]:
    return [plan.fold(word) for token in text.split() if (word := plan._bare(token))]


def write(
    writer: engine.Writer, text: str, lang: str, stop: threading.Event | None = None, title: bool = False
) -> engine.Outcome:
    """Format a text. Raises `engine.Failure`, also when a single word would not be the same."""
    whole = engine.Outcome([], writer.device, load_seconds=writer.load_seconds)
    for part in parts(text):
        if isinstance(part, Block):
            whole.blocks.append(part)
            continue
        done = engine.write(writer, part, lang, prompts.KEEP, stop, title, written=True)
        shown = [line for block in done.blocks if block.kind != markup.TITLE for line in block.lines]
        if _said(" ".join(shown)) != _said(part) and _said(" ".join(_all(done.blocks))) != _said(part):
            raise engine.Failure("check", "words")
        title = False
        whole.blocks += _together(done.blocks)
        whole.steps += done.steps
        whole.seconds += done.seconds
    return whole


def _all(blocks: list[Block]) -> list[str]:
    return [line for block in blocks for line in block.lines]
