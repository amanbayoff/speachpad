"""Measures the offline formatting with the made-up dictations of tests/format/corpus.txt.

    python scripts/format_bench.py <speechpad-format> <model.gguf> [--part test] [--style keep,rewrite] [--ids uz-01,ru-02]
        [--device cpu] [--save folder] [--patience 1] [--written]

What a program can check is checked here: words, numbers, names, negations, language, alphabet, time and memory. Whether
a text reads better has to be judged by a person: `--save` writes every text next to its result.
"""

import argparse
import difflib
import re
import sys
import threading
import time
from collections import defaultdict
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).parents[1]))

from speechpad.languages import guess_language
from speechpad.smart import engine, markup, plan, ready
from speechpad.smart.engine import CPU, Failure, Writer

ENABLED = ["uz", "kk", "ru"]
CORPUS = Path(__file__).parents[1] / "tests" / "format" / "corpus.txt"
WRITTEN = CORPUS.with_name("ready.txt")


def corpus(path: Path = CORPUS) -> list[dict]:
    """Read the texts."""
    texts = []
    for block in path.read_text(encoding="utf-8").split("\n@ ")[1:]:
        head, text = block.split("\n", 1)
        name, lang, *part, kind, keep = (field.strip() for field in head.split("|"))
        texts.append(
            {"id": name, "lang": lang, "part": "".join(part), "kind": kind, "text": text.strip()}
            | {"keep": [k.strip() for k in keep.split(";")]}
        )
    return texts


def words(text: str) -> list[str]:
    """Return the words for comparing, without marks and with hyphens as spaces."""
    return re.findall(r"[^\W_]+(?:['.:,][^\W_]+)*", plan.fold(text).replace("-", " "))


def alphabet(text: str) -> bool:
    """Whether most letters are Cyrillic."""
    return sum("\u0400" <= c <= "\u04ff" for c in text) * 2 > sum(map(str.isalpha, text))


def check(item: dict, blocks: list) -> dict:
    """Compare a result with the dictation, independently of the check inside the program."""
    said, body = words(item["text"]), words(markup.to_plain([b for b in blocks if b.kind != markup.TITLE]))
    whole = words(markup.to_plain(blocks))
    own_title = blocks[0].kind == markup.TITLE and said[: len(words(blocks[0].lines[0]))] == words(blocks[0].lines[0])
    kept = whole if own_title and len(body) < len(said) else body
    same = sum(m.size for m in difflib.SequenceMatcher(None, said, kept, autojunk=False).get_matching_blocks())
    text = markup.to_plain(blocks)
    numbers = lambda t: sorted(re.findall(r"\d+(?:[.:,]\d+)*", t))  # noqa: E731
    return {
        "words": same / len(said),
        "added": len(kept) - same,
        "facts": all(plan.fold(k) in plan.fold(text).replace("\n", " ") for k in item["keep"])
        and numbers(item["text"]) == numbers(" ".join(kept_text(blocks, own_title))),
        "lang": guess_language(text, ENABLED) == guess_language(item["text"], ENABLED)
        and alphabet(text) == alphabet(item["text"]),
    }


def kept_text(blocks: list, own_title: bool) -> list[str]:
    """Return the lines without a title that the model made."""
    return [line for b in blocks if own_title or b.kind != markup.TITLE for line in b.lines]


class Peak(threading.Thread):
    """Watches the memory of a process."""

    def __init__(self, pid: int):
        super().__init__(daemon=True)
        self.process, self.all, self.own = psutil.Process(pid), 0, 0
        self.start()

    def run(self) -> None:
        try:
            while True:
                info = self.process.memory_info()
                self.all = max(self.all, info.rss)
                self.own = max(self.own, info.rss - getattr(info, "shared", 0))
                time.sleep(0.05)
        except psutil.Error:
            pass


def show(blocks: list) -> str:
    """Return a result with visible signs of its structure."""
    return "\n\n".join(
        "\n".join({"title": "# ", "list": "- "}.get(b.kind, "") + (f"**{x}**" if b.lead else x) for x in b.lines)
        for b in blocks
    )


def main() -> None:
    """Run the texts and print the marks."""
    parser = argparse.ArgumentParser()
    parser.add_argument("program", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("--part", default="test")
    parser.add_argument("--style", default="keep")
    parser.add_argument("--ids", default="")
    parser.add_argument(
        "--written", action="store_true", help="texts of ready.txt, as the program treats selected text"
    )
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--save", type=Path)
    parser.add_argument(
        "--patience", type=float, default=1, help="for a software video card: more time than people get"
    )
    options = parser.parse_args()
    options.program = options.program.absolute()
    limit, load, answer = engine.time_limit, engine.LOAD_SECONDS, engine.ANSWER_SECONDS
    engine.time_limit = lambda words: limit(words) * options.patience
    engine.LOAD_SECONDS, engine.ANSWER_SECONDS = load * options.patience, answer * options.patience
    device = CPU
    if options.device != "cpu":
        device = next(d for d in engine.devices(options.program) if d.id == options.device)
    writer = Writer(options.program, options.model, device)
    peak = Peak(writer.pid)
    print(f"device {device.id} {device.name}, loaded in {writer.load_seconds:.1f} s")
    if options.written:
        options.part = ""
    chosen = [
        t
        for t in corpus(WRITTEN if options.written else CORPUS)
        if t["part"] == options.part and (not options.ids or t["id"] in options.ids.split(","))
    ]
    for style in options.style.split(","):
        marks, report = defaultdict(list), []
        for item in chosen:
            started = time.monotonic()
            count = len(item["text"].split())
            try:
                if options.written:
                    outcome = ready.write(writer, item["text"], item["lang"])
                else:
                    outcome = engine.write(writer, item["text"], item["lang"], style)
                result = check(item, outcome.blocks) | {"failed": ""}
                shown = show(outcome.blocks)
            except Failure as error:
                result, shown = {"failed": str(error)}, f"NOT FORMATTED: {error}"
                if not writer.alive:
                    writer = Writer(options.program, options.model, device)
            result |= {"seconds": time.monotonic() - started, "count": count}
            marks[item["lang"]].append(result)
            line = " ".join(
                f"{k}={v:.3f}" if isinstance(v, float) else f"{k}={v}" for k, v in result.items() if v != ""
            )
            print(f"{item['id']} {style}: {line}", flush=True)
            report.append(f"===== {item['id']} ({count})\n{item['text']}\n-----\n{shown}\n")
        for lang, rows in marks.items():
            good = [r for r in rows if not r["failed"]]
            print(
                f"== {style} {lang}: formatted {len(good)}/{len(rows)}, "
                f"facts {sum(r['facts'] for r in good)}/{len(good)}, language {sum(r['lang'] for r in good)}/{len(good)}, "
                f"words min {min((r['words'] for r in good), default=0):.3f}, added max {max((r['added'] for r in good), default=0)}, "
                f"seconds for 100 words {100 * sum(r['seconds'] for r in rows) / sum(r['count'] for r in rows):.1f}"
            )
        if options.save:
            options.save.mkdir(parents=True, exist_ok=True)
            (options.save / f"{options.model.stem}-{style}-{options.part or 'written'}.txt").write_text(
                "\n".join(report), "utf-8"
            )
    print(f"memory: {peak.all / 2**20:.0f} MiB at most, {peak.own / 2**20:.0f} MiB of its own")
    writer.close()


if __name__ == "__main__":
    main()
