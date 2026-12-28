"""Talks to `speechpad-format`, the process with the language model: starts it, asks it, and gives up in time.

Nothing here knows about windows. Everything waits, so it runs in a thread of its own (see service.py).
"""

import itertools
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from speechpad.smart import markup, plan, prompts
from speechpad.smart.markup import Block

log = logging.getLogger(__name__)

MIN_WORDS = 25  # A shorter text is one or two sentences: there is nothing to put in order.
PART_WORDS = (
    160  # A longer text is formatted in parts. The model holds the thread and nobody waits for one long answer.
)
MAX_WORDS = 3000
CONTEXT = 4096
GUESS = {prompts.KEEP: 16, prompts.MARKS: 6}  # So many words are computed at once, see formatter/main.cpp.
SKIP = 2.5  # How much the style "rewrite" prefers to leave a spare word out.
LOAD_SECONDS = 90
ANSWER_SECONDS = 5  # The process has this much longer than its own limit before it counts as hanging.
MODEL_VRAM = 1_900 * 2**20  # The weights are 1.3 GB, the rest is working memory. To be confirmed on real cards.


class Failure(Exception):
    """The model gave no usable answer. `why` is a short code, see service.py."""

    def __init__(self, why: str, detail: str = ""):
        super().__init__(f"{why} {detail}".strip())
        self.why = why


@dataclass(frozen=True)
class Device:
    """A place where the model can work."""

    id: str
    name: str
    kind: str  # `gpu`, `igpu` (inside the processor) or `cpu`.
    free: int = 0
    total: int = 0


CPU = Device("cpu", "", "cpu")


@dataclass
class Outcome:
    """A formatted text and how it was made."""

    blocks: list[Block]
    device: Device = CPU
    seconds: float = 0.0
    load_seconds: float = 0.0
    steps: list[dict] = field(default_factory=list)


def _command(program: Path) -> list[str]:
    """How the process is started. The tests put their own there."""
    return [str(program)]


def _quiet() -> dict:
    """Arguments that start a process without a window."""
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def devices(program: Path, timeout: float = 20) -> list[Device]:
    """Return the video cards. A driver that crashes or hangs does that in a process of its own: then there is none."""
    try:
        done = subprocess.run(
            [*_command(program), "--devices"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            cwd=program.parent,
            **_quiet(),
        )
        found = json.loads(done.stdout.decode("utf-8").splitlines()[-1])["devices"]
        cards = {
            d["id"]: Device(str(d["id"]), str(d["name"]), str(d["kind"]), int(d["free"]), int(d["total"]))
            for d in found
        }
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError, TypeError) as error:
        log.warning("The video cards were not found out: %s", type(error).__name__)
        return []
    return [d for d in cards.values() if d.kind in ("gpu", "igpu")]


def choose(wish: str, cards: list[Device], reserved: int = 0) -> Device:
    """Return the device for the model.

    Args:
        wish: `auto`, `cpu` or `gpu`.
        cards: What `devices` returned.
        reserved: Video memory that speech recognition still needs: it goes first. It works only on NVIDIA cards.

    """
    if wish == "cpu":
        return CPU
    fits = [d for d in cards if d.free >= MODEL_VRAM + (reserved if "nvidia" in d.name.lower() else 0)]
    own = [d for d in fits if d.kind == "gpu"]
    # A video card inside the processor is seldom faster than the processor, so only a person chooses it.
    pool = own or (fits if wish == "gpu" else [])
    return max(pool, key=lambda d: d.free, default=CPU)


def threads() -> int:
    """Return how many threads are the fastest: one for each real core."""
    import psutil

    return max(1, min(8, psutil.cpu_count(logical=False) or os.cpu_count() or 4))


class Writer:
    """One running process with the model."""

    def __init__(self, program: Path, model: Path, device: Device, stop: threading.Event | None = None):
        """Start the process and wait until the model is loaded. Raises `Failure`."""
        self.device = device
        self._answers: queue.SimpleQueue = queue.SimpleQueue()
        self._ids = itertools.count(1)
        started = time.monotonic()
        command = [*_command(program), "--model", str(model.absolute()), "--device", device.id]
        command += ["--threads", str(threads()), "--context", str(CONTEXT)]
        try:
            self._process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=program.parent,
                **_quiet(),
            )
        except OSError as error:
            raise Failure("start", str(error)) from error
        threading.Thread(target=self._read, daemon=True).start()
        try:
            answer = self._wait(LOAD_SECONDS, stop)
            if answer.get("event") != "ready":
                raise Failure(str(answer.get("why", "start")))
        except Failure:
            self.close()
            raise
        self.load_seconds = time.monotonic() - started

    @property
    def alive(self) -> bool:
        return self._process.poll() is None

    @property
    def pid(self) -> int:
        return self._process.pid

    def _read(self) -> None:
        for line in self._process.stdout:
            try:
                answer = json.loads(line)
            except ValueError:
                continue
            if isinstance(answer, dict):
                self._answers.put(answer)
        self._answers.put({"event": "ended", "why": "ended"})

    def _wait(self, seconds: float, stop: threading.Event | None, number: int = 0) -> dict:
        """Wait for the answer to a request. Raises `Failure` with `cancelled` at once when `stop` is set."""
        until = time.monotonic() + seconds
        asked = False
        while True:
            left = until - time.monotonic()
            if left <= 0:
                self.close()  # It does not answer any more, so it will not listen either.
                raise Failure("cancelled" if asked else "hang")
            try:
                # A set event does not wake the queue, so the thread looks at it a few times a second.
                answer = self._answers.get(timeout=min(left, 0.1 if stop else left))
            except queue.Empty:
                if stop is not None and stop.is_set() and not asked:
                    if not number:
                        self.close()
                        raise Failure("cancelled") from None
                    asked, until = True, time.monotonic() + 3
                    self._send({"cancel": number})
                continue
            if answer.get("event") == "ended":
                self.close()
                raise Failure("cancelled" if asked else "ended", str(self._process.returncode))
            if not number or answer.get("id") == number:
                return answer

    def _send(self, message: dict) -> None:
        try:
            self._process.stdin.write(json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n")
            self._process.stdin.flush()
        except (OSError, ValueError) as error:
            raise Failure("ended", str(error)) from error

    def ask(self, text: str, part: plan.Plan, style: str, seconds: float, stop: threading.Event | None = None) -> dict:
        """Return the raw answer for a part of a text. Raises `Failure`."""
        number = next(self._ids)
        self._send(
            {
                "id": number,
                "before": prompts.before(style, part.kind),
                "text": text,
                "after": prompts.AFTER,
                "rules": part.rules(style),
                "guess": GUESS.get(style, 0),
                "skip": SKIP if style == prompts.REWRITE else 0,
                "max_tokens": min(CONTEXT // 2, 200 + 12 * len(part.words)),
                "seconds": seconds,
            }
        )
        answer = self._wait(seconds + ANSWER_SECONDS, stop, number)
        if answer.get("event") != "done" or not isinstance(answer.get("text"), str):
            raise Failure(str(answer.get("why", "answer")))
        return answer

    def warm(self, lang: str, style: str, stop: threading.Event | None = None) -> None:
        """Let the model read its instruction before there is a text. Raises `Failure`."""
        number = next(self._ids)
        self._send({"id": number, "warm": True, "before": prompts.before(style, lang)})
        self._wait(LOAD_SECONDS, stop, number)

    def close(self) -> None:
        """End the process."""
        try:
            self._process.stdin.close()
        except OSError:
            pass
        try:
            self._process.wait(0.5)
        except subprocess.TimeoutExpired:
            self._process.kill()
            try:
                self._process.wait(5)
            except subprocess.TimeoutExpired:
                log.error("The formatting process does not end")


def time_limit(words: int) -> float:
    """Return after how many seconds the plain text is better than waiting."""
    return 45 + 1.2 * words


def split(text: str, most: int = PART_WORDS) -> list[str]:
    """Divide a long text where a paragraph or a sentence ends."""
    parts, now, count = [], "", 0
    paragraphs = text.split("\n")
    for number, paragraph in enumerate(paragraphs):
        for piece in _sentences(paragraph, most):
            size = len(piece.split())
            if now.strip() and count + size > most:
                parts.append(now.strip())
                now, count = "", 0
            now += piece
            count += size
        now += "\n" if number + 1 < len(paragraphs) else ""
    if now.strip():
        parts.append(now.strip())
    if len(parts) > 1 and len(parts[-1].split()) < MIN_WORDS:  # A small rest goes better with what stands before it.
        parts[-2:] = ["\n".join(parts[-2:])]
    return parts


def _sentences(paragraph: str, most: int) -> list[str]:
    pieces, now = [], []
    words = paragraph.split()
    for i, word in enumerate(words):
        now.append(word)
        # A paragraph stays whole when it fits; a text without any marks is cut by the number of words.
        if len(words) > most and (word[-1] in ".!?…" and len(now) >= 8 or len(now) >= most):
            pieces.append(" ".join(now) + (" " if i + 1 < len(words) else ""))
            now = []
    if now:
        pieces.append(" ".join(now))
    return pieces


def write(
    writer: Writer,
    text: str,
    lang: str,
    style: str,
    stop: threading.Event | None = None,
    title: bool = True,
    written: bool = False,
) -> Outcome:
    """Format a text. Raises `Failure`, also when an answer is not the dictated text.

    `title` says whether the text may get one, `written` that a person wrote it: then its marks are right.
    """
    started = time.monotonic()
    until = started + time_limit(len(text.split()))
    outcome = Outcome([], writer.device, load_seconds=writer.load_seconds)

    def ask(piece: str, part: plan.Plan, how: str) -> str:
        left = until - time.monotonic()
        if left <= 0:
            raise Failure("time")
        answer = writer.ask(piece, part, how, left, stop)
        outcome.steps.append({k: v for k, v in answer.items() if k != "text"} | {"style": how})
        return answer["text"]

    try:
        text = _punctuated(text, lang, ask, written)
        for number, piece in enumerate(split(text)):
            part = plan.make(piece, lang, written)
            part.titled = part.titled and title and not number
            answer = ask(piece, part, style)
            spare = set(part.spare()) if style == prompts.REWRITE else set()
            outcome.blocks += markup.read(answer, part, spare, style == prompts.REWRITE)
    except markup.Mismatch as error:
        raise Failure("check", str(error)) from error
    outcome.seconds = time.monotonic() - started
    return outcome


def _punctuated(text: str, lang: str, ask, written: bool = False) -> str:
    """Put marks into the parts of a text that have none, so that the next step sees sentences."""
    done = []
    for piece in split(text):
        part = plan.make(piece, lang, written)
        if not part.punctuated:
            piece = markup.to_line(ask(piece, part, prompts.MARKS), part)
        done.append(piece)
    return "\n".join(done) if "\n" in text or len(done) < 2 else " ".join(done)
