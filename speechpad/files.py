"""The queue of audio and video files. It belongs to the controller, so the results do not depend on a window."""

import logging
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from speechpad import export
from speechpad.i18n import tr
from speechpad.smart.batch import DONE as FORMATTED
from speechpad.smart.batch import MANY, Job
from speechpad.text.pipeline import transcript

log = logging.getLogger(__name__)
MAX_FILES = 200
WAITING, WORKING, DONE, EMPTY, FAILED, STOPPED = "waiting", "working", "done", "empty", "failed", "stopped"
Line = list[tuple[str, float, float]]


@dataclass(eq=False)
class Item:
    """One file with its text."""

    path: Path
    state: str = WAITING
    problem: str = ""  # In Russian: the page translates it.
    position: float = 0.0
    total: float = 0.0
    parts: list[str] = field(default_factory=list)  # What arrived so far, as the model wrote it.
    lines: list[Line] = field(default_factory=list)  # The finished text: words with their times.
    settings: dict = field(default_factory=dict)
    blocks: list = field(default_factory=list)  # The same text with paragraphs, titles and lists.
    job: Job | None = None  # The formatting that goes on or has ended.

    @property
    def formatting(self) -> bool:
        """Whether the text is being formatted."""
        return self.job is not None and self.job.open

    @property
    def text(self) -> str:
        """The text as it is now, also after corrections by hand."""
        if self.state == DONE:
            return export.plain_text(self.lines)
        return "\n".join(transcript(part, self.settings) for part in self.parts)


def timed_line(words: Line, text: str) -> Line:
    """Give the words of a corrected text the times of the words that the model heard."""
    new = text.split()
    if not words or not new:
        return []
    if len(new) == len(words):
        return [(w, s, e) for w, (_, s, e) in zip(new, words, strict=True)]
    # The dictionary or the filler words changed the number of words: spread them over the same words.
    place = [index * len(words) // len(new) for index in range(len(new))]
    return [(w, words[i][1], max(words[i][1], words[i][2])) for w, i in zip(new, place, strict=True)]


def make_lines(words: Line, parts: list[str], settings: dict) -> list[Line]:
    """Return the finished text in the same pieces in which it arrived."""
    sizes = [len(part.split()) for part in parts]
    if sum(sizes) != len(words):  # A word with a space inside; then the pauses decide.
        sizes = [len(cue.split()) for _, _, cue in export.make_cues(words)]
        if sum(sizes) != len(words):
            sizes = [len(words)]
    result, begin = [], 0
    for size in sizes:
        piece = words[begin : begin + size]
        begin += size
        if line := timed_line(piece, transcript(" ".join(w[0] for w in piece), settings)):
            result.append(line)
    return result


class FileQueue(QObject):
    """Recognises files one after another."""

    changed = Signal()  # The list or the state of a file.
    advanced = Signal(object, str)  # A file and the text that has just arrived.

    def __init__(self, app):
        super().__init__()
        self._app = app
        self.items: list[Item] = []
        self._job = 0
        engine = app.engine
        engine.progress.connect(self._on_progress)
        engine.file_done.connect(self._on_done)
        engine.failed.connect(self._on_failed)
        engine.cancelled.connect(self._on_cancelled)
        app.batch.changed.connect(self._on_formatted)

    @property
    def current(self) -> Item | None:
        """The file that is being recognised."""
        return next((i for i in self.items if i.state == WORKING), None)

    @property
    def busy(self) -> bool:
        """Whether there is still something to do."""
        return any(i.state in (WAITING, WORKING) for i in self.items)

    def add(self, paths: list[str]) -> list[Item]:
        """Put files at the end of the queue and start working."""
        if not self._app.engine.model_ready:
            self._app.model_needed.emit()
            return []
        files = [Path(p) for p in paths if Path(p).is_file()]
        room = MAX_FILES - len(self.items)
        if len(files) > room:
            self._app.notice.emit(tr("В очереди может быть до {count} файлов", count=MAX_FILES), "warning")
        new = [Item(path) for path in files[: max(0, room)]]
        self.items += new
        self._next()
        self.changed.emit()
        return new

    def _next(self) -> None:
        if self._job:
            return
        item = next((i for i in self.items if i.state == WAITING), None)
        if item is None:
            return
        app = self._app
        item.state, item.settings = WORKING, dict(app.settings)
        app.load_model()
        self._job = app.engine.transcribe(str(item.path), app.language_code(), app.settings["output"] == "e2e")

    def stop(self, item: Item) -> None:
        """Stop one file."""
        if item.state == WORKING:
            self._app.engine.cancel(self._job)
        elif item.state == WAITING:
            item.state = STOPPED
            self.changed.emit()

    def stop_all(self) -> None:
        """Stop everything that is not finished."""
        for item in self.items:
            if item.state == WAITING:
                item.state = STOPPED
        if item := self.current:
            self.stop(item)
        self.changed.emit()

    def remove(self, item: Item) -> None:
        """Take a file off the list; the file itself stays on the disk."""
        if item.state != WORKING and item in self.items:
            self._app.batch.stop(item.job)
            self.items.remove(item)
            self.changed.emit()

    def format(self, item: Item) -> None:
        """Put a finished text in order, or stop that."""
        if item.formatting:
            self._app.batch.stop(item.job)
        elif item.state == DONE:
            # The lines are pieces of the sound and not of the text.
            item.job = self._app.format_later(" ".join(item.text.split()), MANY)
            self.changed.emit()

    def edit(self, item: Item, lines: list[Line]) -> None:
        """Take a text that was corrected by hand. What was made from the old one is not right any more."""
        old, item.lines = item.text, lines
        if item.text != old and (item.blocks or item.job):
            self._app.batch.stop(item.job)
            item.blocks, item.job = [], None
            self.changed.emit()

    def _on_formatted(self, job: Job) -> None:
        if item := next((i for i in self.items if i.job is job), None):
            if job.state == FORMATTED:
                item.blocks = job.blocks
            self.changed.emit()

    def _on_progress(self, job: int, position: float, total: float, text: str) -> None:
        item = self.current
        if job != self._job or item is None:
            return
        if position < item.position:  # The engine was restarted and began again.
            item.parts.clear()
            self.changed.emit()
        item.position, item.total = position, total
        if text:
            item.parts.append(text)
        self.advanced.emit(item, transcript(text, item.settings) if text else "")

    def _finish(self, job: int, state: str, problem: str = "") -> Item | None:
        item = self.current
        if not job or job != self._job or item is None:
            return None
        item.state, item.problem, self._job = state, problem, 0
        return item

    def _on_done(self, job: int, words: list, seconds: float) -> None:
        if item := self._finish(job, DONE if words else EMPTY):
            item.position = item.total = seconds
            item.lines = make_lines([tuple(w) for w in words], item.parts, item.settings)
            self._go_on()

    def _on_failed(self, job: int, message: str) -> None:
        if self._finish(job, FAILED, message if message.startswith("В файле") else "Не удалось прочитать файл"):
            log.warning("File failed: %s", message)
            self._go_on()

    def _on_cancelled(self, job: int) -> None:
        if self._finish(job, STOPPED):
            self._go_on()

    def _go_on(self) -> None:
        self._next()
        self.changed.emit()


def save_all(items: list[Item], folder: Path, kind: str, formatted: bool = False) -> int:
    """Save every finished text into a folder without replacing a file. Raises `OSError`."""
    count = 0
    for item in items:
        if item.state != DONE:
            continue
        suffix = export.KINDS[kind][1]
        target, number = folder / f"{item.path.stem}.{suffix}", 2
        while target.exists():
            target, number = folder / f"{item.path.stem} ({number}).{suffix}", number + 1
        export.save(str(target), kind, item.lines, item.path.name, item.blocks if formatted else [])
        count += 1
    return count
