"""Formats texts in the background, piece by piece: long ones, those of files, of the history and of the page for texts.

Dictation goes first. While somebody speaks, or a text waits to be inserted, the work rests; the piece that was
interrupted is done once more afterwards.
"""

import logging
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from speechpad.smart import engine, ready
from speechpad.smart.markup import TEXT, TITLE, Block

log = logging.getLogger(__name__)
WAITING, WORKING, DONE, FAILED, STOPPED = "waiting", "working", "done", "failed", "stopped"
NONE, FIRST, MANY = 0, 1, 2  # Titles: none, one at the beginning, or one for each part of a long text.
TITLE_EVERY = 3  # Pieces.
_FATAL = ("start", "model", "device", "memory")  # The next piece would fail as well.
MOST_FAILURES = 2  # Of pieces in a row.


@dataclass(eq=False)
class Job:
    """A text on its way."""

    text: str
    titles: int = NONE
    state: str = WAITING
    why: str = ""  # A code for `service.explain`.
    pieces: list[str | Block] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    position: int = 0  # The piece that comes next.
    plain: int = 0  # Pieces that stayed as they were, because the model did not manage them.
    failures: int = 0
    since: int = TITLE_EVERY  # Pieces since the last title.

    @property
    def open(self) -> bool:
        """Whether there is still something to do."""
        return self.state in (WAITING, WORKING)

    @property
    def percent(self) -> int:
        """How much is done."""
        return 100 * self.position // max(1, len(self.pieces))


def pieces(text: str) -> list[str | Block]:
    """Divide a text into parts of the size that the model gets at once. No word is lost between them."""
    result: list[str | Block] = []
    for part in ready.parts(text):
        result += [part] if isinstance(part, Block) else engine.split(part)
    return result


class Batch(QObject):
    """One text after another. The work goes on only with answers and signals, so nothing runs while it rests."""

    changed = Signal(object)  # A job has moved on or has ended.

    def __init__(self, app):
        super().__init__(app)
        self._app = app
        self._jobs: list[Job] = []
        self._number = 0  # Of the piece that the model has now.
        self._asking = False
        app.formatter.done.connect(self._answered)
        app.status_changed.connect(self._go)

    @property
    def busy(self) -> bool:
        """Whether there is still something to do."""
        return bool(self._jobs)

    def start(self, text: str, titles: int = NONE) -> Job:
        """Put a text at the end of the queue."""
        job = Job(text, titles, pieces=pieces(text))
        self._jobs.append(job)
        self._go()
        return job

    def stop(self, job: Job | None) -> None:
        """Forget a text."""
        if job in self._jobs:
            first = job is self._jobs[0]
            self._end(job, STOPPED, "cancelled")
            if first:
                self._interrupt()
            self._go()

    def stop_all(self) -> None:
        """Forget all texts."""
        for job in self._jobs[:]:
            self.stop(job)

    def _interrupt(self) -> None:
        if self._number:
            self._app.formatter.cancel({self._number})
            self._number = 0

    def _go(self) -> None:
        """Give the model the next piece, or take the last one back when somebody speaks."""
        app = self._app
        if app.recording or app.recognising or app.selection.formatting:
            self._interrupt()
            return
        if self._number or self._asking or not self._jobs:
            return
        job = self._jobs[0]
        while job.position < len(job.pieces) and isinstance(block := job.pieces[job.position], Block):
            job.blocks.append(block)
            job.position += 1
        if job.position == len(job.pieces):
            nothing = job.plain and job.plain == sum(isinstance(piece, str) for piece in job.pieces)
            self._end(job, FAILED if nothing else DONE, job.why if nothing else "")
            self._go()
            return
        # Not every title that the model finds is good enough. Then the next piece may have one.
        first = not any(isinstance(piece, str) for piece in job.pieces[: job.position])
        title = job.titles == MANY and job.since >= TITLE_EVERY or job.titles == FIRST and first
        job.state = WORKING
        self._asking = True  # To make room for the model may change the state of the program.
        try:
            self._number = app.format_text(job.pieces[job.position], title)
        finally:
            self._asking = False

    def _answered(self, number: int, outcome, why: str) -> None:
        if not number or number != self._number:
            return
        self._number, job = 0, self._jobs[0]
        if outcome:
            job.blocks += outcome.blocks
            titled = any(block.kind == TITLE for block in outcome.blocks)
            job.since = 1 if titled else job.since + 1
            job.failures = 0
        else:
            job.failures += 1
            if why in _FATAL or why == "cancelled" or job.failures >= MOST_FAILURES and job.plain + 1 == job.failures:
                self._end(job, STOPPED if why == "cancelled" else FAILED, why)
                self._go()
                return
            log.warning("A piece stays without formatting: %s", why)
            job.plain, job.why = job.plain + 1, why
            job.blocks.append(Block(TEXT, [job.pieces[job.position]]))
        job.position += 1
        self._go()
        if job.open:
            self.changed.emit(job)

    def _end(self, job: Job, state: str, why: str = "") -> None:
        job.state, job.why = state, why
        self._jobs.remove(job)
        self.changed.emit(job)
