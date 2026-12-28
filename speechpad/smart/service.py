"""The formatting for the program: one thread that owns the process with the model, and signals for the windows.

Whatever goes wrong, `done` always comes, and then the caller inserts the plain text. A video card that fails is never
the end: the same text is done once more by the processor.
"""

import itertools
import logging
import os
import queue
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

import psutil
from PySide6.QtCore import QObject, Signal

from speechpad import packs
from speechpad.i18n import tr
from speechpad.paths import models_folder
from speechpad.smart import engine, prompts
from speechpad.smart import ready as ready_text
from speechpad.smart.engine import CPU, Device, Failure, Outcome, Writer

log = logging.getLogger(__name__)
WEAK_MEMORY = 4.5 * 2**30  # With less the settings warn the person.
NEEDED_MEMORY = 2.0 * 2**30  # Free memory for the weights, which are read from the file, and for the work.
MOST_FAILURES = 2  # So many times in a row a video card may fail before it is left alone until the next start.


def program() -> Path:
    """The process with the model. On Windows it comes with the model and from nowhere else."""
    if sys.platform != "win32" and os.environ.get("SPEECHPAD_FORMAT_PROGRAM"):
        return Path(os.environ["SPEECHPAD_FORMAT_PROGRAM"])
    return models_folder() / packs.SMART.folder / "speechpad-format.exe"


def model() -> Path:
    """The file with the weights."""
    return models_folder() / packs.SMART.items[0].name


def ready() -> bool:
    """Whether everything was downloaded."""
    return packs.installed(packs.SMART)


def memory_is_short() -> bool:
    """Whether speech recognition and formatting have to take turns in the memory."""
    return psutil.virtual_memory().available < NEEDED_MEMORY


def explain(why: str) -> str:
    """Say in the language of the interface why there is no formatted text."""
    if why == "cancelled":
        return tr("форматирование отменено")
    if why in ("time", "hang"):
        return tr("компьютер не успел за отведённое время")
    if why in ("start", "model", "device"):
        return tr("модель не запустилась")
    if why == "memory":
        return tr("не хватило памяти")
    if why in ("ended", "compute", "broken"):
        return tr("модель остановилась из-за ошибки")
    return tr("ответ модели не прошёл проверку")


def refusal(text: str) -> str:
    """Return why a text that somebody has written cannot be formatted, or nothing."""
    if ready_text.is_table(text):
        return tr("Это таблица: её текст не изменяется")
    words = ready_text.words(text)
    if words < ready_text.LEAST:
        return tr("Для форматирования нужно хотя бы {count} слов подряд", count=ready_text.LEAST)
    return ""


@dataclass
class _Request:
    kind: str  # `text`, `warm`, `unload`, `cards` or `end`.
    number: int = 0
    text: str = ""
    lang: str = ""
    style: str = prompts.KEEP
    wish: str = "auto"
    reserved: int = 0
    written: bool = False
    title: bool = True
    stop: threading.Event = field(default_factory=threading.Event)


class Formatter(QObject):
    """Formats texts one after another."""

    done = Signal(int, object, str)  # The number, the `Outcome` or `None`, and what went wrong.
    state_changed = Signal()
    cards_found = Signal(list)

    def __init__(self):
        super().__init__()
        self.device: Device | None = None  # Where the model is loaded now.
        self.last_device: Device | None = None  # Where it worked the last time.
        self.gpu_problem = ""  # Why the video card is left alone until the next start.
        self._failures = 0
        self._requests: queue.SimpleQueue = queue.SimpleQueue()
        self._open: dict[int, _Request] = {}
        self._lock = threading.Lock()
        self._numbers = itertools.count(-1, -1)
        self._thread: threading.Thread | None = None
        self._writer: Writer | None = None
        self._loaded_for = ""
        self._tried = CPU  # Where the last process was meant to work, also when it did not start.
        self._closed = False
        self._warming: _Request | None = None

    @property
    def loaded(self) -> bool:
        """Whether the model is in memory."""
        return self.device is not None

    @property
    def busy(self) -> bool:
        """Whether a text is being formatted."""
        return bool(self._open)

    def _put(self, request: _Request) -> None:
        if self._closed:
            return
        self._requests.put(request)
        if self._thread is None:
            self._thread = threading.Thread(target=self._work, daemon=True, name="formatter")
            self._thread.start()

    def new_number(self) -> int:
        """Return a number for a text that was not dictated just now: a dictation has a positive one."""
        return next(self._numbers)

    def ask(
        self,
        number: int,
        text: str,
        lang: str,
        style: str,
        wish: str,
        reserved: int = 0,
        written: bool = False,
        title: bool = True,
    ) -> None:
        """Format a text. The answer comes with the signal `done`.

        Args:
            number: Comes back with the answer.
            text: The dictation. Uzbek in any alphabet.
            lang: Its language.
            style: `keep` or `rewrite`.
            wish: `auto`, `cpu` or `gpu`.
            reserved: Video memory that must stay free for speech recognition.
            written: Whether somebody has written the text: then its lines, lists and marks stay.
            title: Whether the text may get a title.

        """
        request = _Request("text", number, text, lang, style, wish, reserved, written, title)
        with self._lock:
            self._open[number] = request
            warming = self._warming  # The thread sets it to `None` when it is ready.
            if warming and warming.wish != wish:
                warming.stop.set()
        self._put(request)

    def warm(self, lang: str, style: str, wish: str, reserved: int = 0) -> None:
        """Load the model and let it read its instruction while the person still speaks."""
        if self._warming is None and not self.busy:
            self._warming = _Request("warm", lang=lang, style=style, wish=wish, reserved=reserved)
            self._put(self._warming)

    def cancel(self, numbers: set[int] | None = None) -> None:
        """Stop these texts, or everything that is going on or waits."""
        with self._lock:
            for number, request in self._open.items():
                if numbers is None or number in numbers:
                    request.stop.set()
            if numbers is None and (warming := self._warming):
                warming.stop.set()

    def unload(self, wait: bool = False) -> None:
        """Give the memory back as soon as nothing is going on, or stop everything and wait for it."""
        if wait:
            self.cancel()
        if self._thread is not None:
            if warming := self._warming:
                warming.stop.set()
            request = _Request("unload")
            self._put(request)
            if wait:
                request.stop.wait(5)

    def find_cards(self) -> None:
        """Look for video cards; the answer comes with the signal `cards_found`."""
        self._put(_Request("cards"))

    def close(self) -> None:
        """End the process. Nothing comes back any more."""
        self.cancel()
        self._put(_Request("end"))
        self._closed = True
        if self._thread is not None:
            self._thread.join(3)

    # The thread --------------------------------------------------------------------------------

    def _tell(self, signal, *values) -> None:
        if self._closed:
            return
        try:
            signal.emit(*values)
        except RuntimeError:  # The program is closing.
            pass

    def _work(self) -> None:
        while True:
            request = self._requests.get()
            if request.kind == "end":
                self._drop()
                return
            try:
                self._do(request)
            except Exception:  # The thread must live: a text without an answer would wait for ever.
                log.exception("The formatting failed")
                self._drop()
                if request.kind == "text":
                    self._answer(request, None, "ended")

    def _do(self, request: _Request) -> None:
        if request.kind == "unload":
            self._drop()
            request.stop.set()  # Somebody may wait for it.
        elif request.kind == "cards":
            self._tell(self.cards_found, engine.devices(program()))
        elif request.kind == "warm":
            try:
                if not request.stop.is_set():
                    self._get_writer(request, gpu=True).warm(request.lang, request.style, request.stop)
            except Failure as failure:
                # The text itself will find out what is wrong and take the processor.
                log.info("Not warmed up: %s", failure.why)
                if self._writer and not self._writer.alive:
                    self._drop()
            finally:
                self._warming = None
        else:
            self._answer(request, *self._format(request))

    def _answer(self, request: _Request, outcome: Outcome | None, why: str) -> None:
        with self._lock:
            self._open.pop(request.number, None)
        self._tell(self.done, request.number, outcome, why)

    def _format(self, request: _Request) -> tuple[Outcome | None, str]:
        """Return the formatted text, or why there is none."""
        trouble = ""  # Of the video card.
        for gpu in (True, False):
            if request.stop.is_set():
                return None, "cancelled"
            device = CPU
            try:
                writer = self._get_writer(request, gpu)
                device = writer.device
                if request.written:
                    outcome = ready_text.write(writer, request.text, request.lang, request.stop, request.title)
                else:
                    outcome = engine.write(writer, request.text, request.lang, request.style, request.stop)
            except Failure as failure:
                if self._writer and not self._writer.alive:
                    self._drop()
                if failure.why == "cancelled":
                    return None, "cancelled"
                on_card = gpu and (device is not CPU or self._tried is not CPU)
                log.warning("No formatted text from %s: %s", "the video card" if on_card else "the processor", failure)
                if not on_card:
                    return None, failure.why
                trouble = failure.why
                self._drop()
                if trouble != "check":  # A wrong answer may be the fault of the model: the processor will show it.
                    self._card_failed(trouble)
                continue
            if trouble == "check":
                self._card_failed(trouble)
            elif device is not CPU:
                self._failures = 0
            self.last_device = device
            log.info(
                "Formatted %d words in %.1f s on %s", len(request.text.split()), outcome.seconds, device.name or "CPU"
            )
            return outcome, ""
        return None, trouble

    def _card_failed(self, why: str) -> None:
        self._failures += 1
        if self._failures >= MOST_FAILURES and not self.gpu_problem:
            self.gpu_problem = why
            log.warning("The video card is not used for formatting any more")

    def _get_writer(self, request: _Request, gpu: bool) -> Writer:
        """Return the running process, or start the right one."""
        wish = "cpu" if not gpu or self.gpu_problem else request.wish
        if self._writer and self._writer.alive and self._loaded_for == wish:
            self._tried = self._writer.device
            return self._writer
        self._drop()
        cards = engine.devices(program()) if wish != "cpu" else []
        self._tried = engine.choose(wish, cards, request.reserved)
        self._writer = Writer(program(), model(), self._tried, request.stop)
        self._loaded_for = wish
        self.device = self._tried
        log.info("Formatting model loaded in %.1f s on %s", self._writer.load_seconds, self._tried.name or "CPU")
        self._tell(self.state_changed)
        return self._writer

    def _drop(self) -> None:
        writer, self._writer, self.device = self._writer, None, None
        if writer:
            writer.close()
            self._tell(self.state_changed)
