"""Takes the text that is selected in any program, changes it and puts it back in its place.

The text comes through the clipboard with Ctrl+C, and the person gets the old content of the clipboard back. Nothing
here waits: the steps are generators, and a timer goes on with them only while there is something to do.
"""

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QMimeData, QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication

from speechpad.i18n import tr
from speechpad.smart import markup, ready, service
from speechpad.text.change import next_case, other_alphabet
from speechpad.win import desktop
from speechpad.win.hotkey import SELECTED

log = logging.getLogger(__name__)
FORMAT, ALPHABET, CASE = SELECTED.values()
TICK_MS = 10
KEY_SECONDS = 1.0  # So long the person may still hold the hotkey.
COPY_SECONDS = 1.5  # A program that has not copied until then has no selected text.
QUICK_SECONDS = 0.25  # The menu does not wait longer for a selected text. It may still come later.
BACK_SECONDS = 1.5  # The window where the person was has to be in front again until then.
SELECT_SECONDS = 0.12  # The program puts the text in its place before it is selected again.
MOST = 200_000  # Characters.
MOST_SELECTED = 1000  # A longer text is not selected again: that needs a key press for every character.
_WAIT = object()  # The next step comes when the formatter has answered.

# Only a program for tables has these. "Link Source Descriptor" and the like are not among them: Word adds them to every
# text that it copies.
_TABLE = re.compile(r'value="(?:Biff\d*|XML Spreadsheet)"', re.I)
_COMMENT = re.compile(r"<!--.*?-->|<style\b.*?</style>", re.S)
_CELL = re.compile(r"<t[dh][\s>]")
_WEB = 'value="Chromium Web Custom MIME Data Format"'
_LINE = ('value="MSDEVLineSelect"', 'value="VisualStudioEditorOperationsLineCutCopyClipboardTag"')
# These copy the whole line when nothing is selected, and most of them do not say so.
_EDITORS = {
    "code", "code - insiders", "vscodium", "cursor", "windsurf", "sublime_text", "notepad++", "devenv", "zed",
    "idea64", "pycharm64", "webstorm64", "phpstorm64", "clion64", "rider64", "goland64", "rubymine64", "datagrip64",
    "rustrover64", "studio64",
}  # fmt: skip


class Table(str):
    """The text of cells. Something can be made out of it, but the table itself is never changed."""


class Refused(Exception):
    """Nothing is changed. The text is for the person."""

    def __init__(self, text: str, kind: str = "info"):
        super().__init__(text)
        self.kind = kind


def _nothing() -> Refused:
    return Refused(tr("Сначала выделите текст"))


def _no_terminal() -> Refused:
    return Refused(tr("В терминале это не работает: Ctrl+C остановил бы запущенную программу"))


def _changed() -> Refused:
    return Refused(tr("Окно или выделение изменилось, текст не изменён"), "warning")


def _changed_with_text() -> Refused:
    return Refused(
        tr("Окно или выделение изменилось. Готовый текст в буфере обмена: вставьте его, где нужно."), "warning"
    )


@dataclass
class Place:
    """Where the person was when the menu was opened, and what was selected there."""

    window: int = 0
    focus: int = 0
    text: str = ""
    why: str = ""  # Why there is no text to work on.
    terminal: bool = False
    own: object = None  # A field of our own window: see `ui/own_text.py`.

    @property
    def table(self) -> bool:
        """Whether cells are selected: then a result goes only into a window."""
        return isinstance(self.text, Table)


def _whole_line(data: QMimeData, text: str, program: str) -> bool:
    """Whether an editor has copied the line of the cursor because nothing was selected."""
    names = data.formats()
    if any(mark in name for name in names for mark in _LINE):
        return True
    for name in names:
        if _WEB in name:
            raw = bytes(data.data(name)).replace(b"\0", b"")
            if b"isFromEmptySelection" in raw:
                return re.search(rb'isFromEmptySelection"?\s*:\s*true', raw) is not None
    return program.removesuffix(".exe") in _EDITORS and text.count("\n") == 1 and text.endswith("\n")


def _is_table(names: list[str], text: str, page: str) -> bool:
    if any(_TABLE.search(name) for name in names) or "google-sheets" in page:
        return True
    if "<table" not in page or not ("\t" in text or "\n" in text.strip()):
        return False
    return len(_CELL.findall(_COMMENT.sub("", page))) > 1  # One cell is only the frame around a text.


def text_of(data: QMimeData, program: str = "") -> str:
    """Return the selected text out of what a program has copied: a `Table` when it comes from cells.

    Raises `Refused` for everything else.
    """
    names = data.formats()
    plain = any(name.startswith("text/plain") for name in names)
    if any(url.isLocalFile() for url in data.urls()) or not plain and (names or data.hasImage()):
        raise Refused(tr("Выделен не текст, ничего не изменено"))
    text = data.text()
    if not text.strip() or _whole_line(data, text, program):
        raise _nothing()
    page = data.html().lower() if data.hasHtml() else ""
    if len(text) > MOST:
        raise Refused(tr("Выделенный текст слишком длинный. Выделите его по частям."))
    return Table(text) if _is_table(names, text, page) else text


class Selection(QObject):
    """Changes the selected text of the program in front, one request at a time."""

    idle = Signal()  # Nothing is going on any more.

    def __init__(self, app):
        super().__init__(app)
        self._app = app
        self._steps = None
        self._number = 0
        self.formatting = False  # The model works on the text.
        self._window = self._focus = 0
        self._own = None  # The field when the text is in our own window.
        self.own_text: Callable = lambda: None  # Finds that field. The windows bring it with them.
        self._settled = False  # Nobody waits for a copied text any more.
        self._saved: QMimeData | None = None  # The clipboard of the person while something else is in it.
        self._timer = QTimer(self, interval=TICK_MS, timeout=self._go)
        app.formatter.done.connect(self._answered)

    @property
    def busy(self) -> bool:
        """Whether a text is being changed."""
        return self._steps is not None

    def start(self, action: str, window: int = 0) -> None:
        """Change the selected text. `window` is where the person was when the background program noticed the hotkey."""
        if self.busy:  # The hotkey was pressed twice.
            return
        self._begin(self._change(action, window))

    def _begin(self, steps) -> bool:
        if self.busy:
            return False
        self._own, self._settled, self._steps = None, False, steps
        self._go()
        if self.busy and not self.formatting:
            self._timer.start()
        return True

    # For the menu ------------------------------------------------------------------------------

    def look(self, window: int, show: Callable[[Place, bool], None], copy: bool = True) -> bool:
        """Find out where the person is and what is selected there. `show` gets it, twice when the text
        comes late: first without it and `False`, then as it is and `True`."""
        return self._begin(self._look(window, show, copy))

    def settle(self) -> None:
        """Do not wait for a selected text any longer."""
        self._settled = True

    def use(self, action: str, place: Place) -> bool:
        """Change the text that was found by `look`."""
        return self._begin(self._use(action, place))

    def put(self, place: Place, text: str, blocks: list | None = None) -> bool:
        """Write a text over the selected one, or at the cursor when nothing was selected."""
        return self._begin(self._put(place, text, blocks or []))

    def back(self, place: Place, then: Callable[[], None]) -> bool:
        """Go back to the window of the person and do something there."""
        return self._begin(self._return(place, then))

    def cancel(self) -> None:
        """Stop the formatting. The text stays as it is."""
        if self.formatting:
            self._app.formatter.cancel({self._number})
            self._answered(self._number, None, "cancelled")

    def _answered(self, number: int, outcome, why: str) -> None:
        if self.formatting and number == self._number:
            self.formatting = False
            self._go((outcome, why))
            if self.busy:
                self._timer.start()
            self._app.formatting_changed()

    def _go(self, value=None) -> None:
        try:
            if self._steps.send(value) is _WAIT:
                self._timer.stop()
            return
        except StopIteration:
            pass
        except Refused as reason:
            self._app.notice.emit(str(reason), reason.kind)
        except Exception:  # Whatever happens, the clipboard comes back and the next hotkey works.
            log.exception("The selected text was not changed")
            self._app.notice.emit(tr("Не удалось изменить текст"), "error")
        self._timer.stop()
        self._steps, self.formatting = None, False
        self._give_back()
        self._app.used()
        self.idle.emit()

    def _give_back(self) -> None:
        saved, self._saved = self._saved, None
        if saved is not None:
            desktop.give_back(saved)

    # The steps ---------------------------------------------------------------------------------

    def _change(self, action: str, window: int):
        app = self._app
        if app.recording or app.recognising:
            raise Refused(tr("Сначала закончите диктовку"))
        self._window = desktop.foreground()
        if not self._window or window and window != self._window:
            raise _nothing()
        if desktop.is_ours(self._window):
            self._own = self.own_text()
            if self._own is None or not self._own.text.strip():
                raise Refused(tr("Для текста внутри SpeechPad есть страница «Конвертер»"))
        elif self.is_terminal(self._window):
            raise _no_terminal()
        if action == FORMAT:
            self._need_model()
        self._focus = desktop.focus(self._window)
        text = yield from self._copied()
        if action == FORMAT:
            yield from self._format(text)
            return
        new = self._new(action, text)
        if isinstance(text, Table):
            self._show(action, new, [])
            return
        self._paste(new)
        if action == CASE and self._focus and not self._own and len(new) <= MOST_SELECTED:
            yield from self._select_again(new)

    def _new(self, action: str, text: str) -> str:
        new = next_case(text) if action == CASE else other_alphabet(text, self._app.settings["uz_alphabet"])
        if new == text:
            raise Refused(tr("В этом тексте нечего менять"))
        return new

    def _show(self, action: str, text: str, blocks: list) -> None:
        """The result of a table: the person copies it."""
        title = {FORMAT: tr("Отформатировать"), ALPHABET: tr("Сменить алфавит"), CASE: tr("Сменить регистр")}[action]
        self._app.text_shown.emit(
            title, tr("Выделена таблица: она не изменена, а результат здесь."), text, blocks, True
        )

    def _need_model(self) -> None:
        if not service.ready():
            self._app.smart_model_needed.emit()
            raise Refused(tr("Модель форматирования не загружена"), "warning")

    def is_terminal(self, window: int) -> bool:
        """Whether Ctrl+C would stop a program in this window, and a new line would start one."""
        profile = self._app.profile(window)
        return desktop.is_terminal(window) or bool(profile and profile["paste"] == "ctrl_shift_v")

    def _look(self, window: int, show: Callable[[Place, bool], None], copy: bool):
        self._window = desktop.foreground()
        self._focus = desktop.focus(self._window)
        place = Place(self._window, self._focus, why=str(_nothing()))
        if self._window and desktop.is_ours(self._window):
            place.own = self.own_text()
            if place.own and place.own.text.strip():
                place.text, place.why = place.own.text[:MOST], ""
        elif self._window and self.is_terminal(self._window):
            place.terminal, place.why = True, str(_no_terminal())
        elif self._window and copy:
            try:
                place.text = yield from self._copied(lambda: show(place, False))
                place.why = ""
            except Refused as reason:
                place.why = str(reason)
        show(place, True)

    def _enter(self, place: Place) -> None:
        self._window, self._focus, self._own = place.window, place.focus, place.own

    def _back(self):
        """Bring the window of the person to the front again."""
        if self._own:
            self._own.focus()
            return
        end, asked = time.monotonic() + BACK_SECONDS, False
        while not self._same_place:
            if desktop.foreground() != self._window and not asked:
                asked = desktop.bring(self._window)
                if not asked:  # It is closed.
                    raise _nothing()
            if time.monotonic() > end:
                raise _nothing()
            yield

    def _use(self, action: str, place: Place):
        self._enter(place)
        if action == FORMAT:
            self._need_model()
            try:
                yield from self._back()
            except Refused:
                raise _changed() from None
            yield from self._format(place.text)
            return
        new = self._new(action, place.text)
        if place.table:
            self._show(action, new, [])
            return
        yield from self._exchange(place.text, new, [], back=True)
        if action == CASE and self._focus and not self._own and len(new) <= MOST_SELECTED:
            yield from self._select_again(new)

    def _put(self, place: Place, text: str, blocks: list):
        self._enter(place)
        if place.text and not place.table:
            yield from self._exchange(place.text, text, blocks, back=True)
            return
        try:
            yield from self._back()
        except Refused:
            self._leave(text, blocks)
        if self._own:
            self._paste(text)
            return
        if place.terminal:  # It would run every line as a command.
            text, blocks = " ".join(text.split()), []
        if not self._app.type_text(text, blocks):
            self._leave(text, blocks)

    def _return(self, place: Place, then: Callable[[], None]):
        self._enter(place)
        try:
            yield from self._back()
        except Refused:
            pass  # It is closed: what comes next tells the person what is missing.
        then()

    def _leave(self, text: str, blocks: list) -> None:
        """There is no place for a text any more: the person gets it in the clipboard."""
        self._saved = None
        self._app.copy(text, blocks)
        raise _changed_with_text() from None

    def _exchange(self, old: str, new: str, blocks: list, back: bool = False):
        """Write a new text over the old one, but only if the old one is still selected in the same place."""
        app = self._app
        try:
            if back:
                yield from self._back()
            if app.recording or app.recognising or not self._same_place or (yield from self._copied()) != old:
                raise _nothing()
        except Refused:
            self._leave(new, blocks)
        self._paste(new, markup.to_html(blocks) if markup.structured(blocks) else "")

    def _free_keys(self):
        end = time.monotonic() + KEY_SECONDS
        while not desktop.keys_are_free():
            if time.monotonic() > end:
                desktop.free_keys()
                return
            yield

    @property
    def _same_place(self) -> bool:
        if self._own:
            return self._own.same
        return desktop.foreground() == self._window and desktop.focus(self._window) == self._focus

    def _copied(self, late: Callable[[], None] | None = None):
        """Press Ctrl+C and return the text. From here on `_saved` holds the clipboard of the person.

        `late` is called once when the text does not come at once.
        """
        if self._own:
            return self._own.text
        yield from self._free_keys()
        if not desktop.clipboard_answers():
            raise Refused(tr("Буфер обмена занят другой программой. Попробуйте ещё раз."), "warning")
        if not self._same_place:
            raise _nothing()
        lent = desktop.lent()
        saved = desktop.borrow()
        if lent:  # Our last text is still in the clipboard: it must go in any case.
            self._saved = saved
        number = desktop.clipboard_number()
        begin = time.monotonic()
        end = begin + COPY_SECONDS
        desktop.press_copy()
        while (now := desktop.clipboard_number()) == number:
            if time.monotonic() > end or self._settled:
                raise _nothing()
            if late and time.monotonic() > begin + QUICK_SECONDS:
                late()
                late = None
            yield
        self._saved = saved
        while True:  # A program puts one format after another there.
            yield
            yield
            before, now = now, desktop.clipboard_number()
            if now == before or time.monotonic() > end:
                break
        if not desktop.clipboard_answers():
            raise Refused(tr("Буфер обмена занят другой программой. Попробуйте ещё раз."), "warning")
        return text_of(QGuiApplication.clipboard().mimeData(), desktop.program(self._window))

    def _paste(self, text: str, html: str = "") -> None:
        if self._own:
            if not self._own.put(text):
                self._app.copy(text, [])
                raise Refused(tr("Этот текст нельзя изменить здесь. Готовый текст в буфере обмена."))
            return
        if not self._same_place:
            raise _nothing()
        saved, self._saved = self._saved, None
        done = desktop.insert(text, False, self._app.settings["restore_clipboard"], html, saved)
        if not done:
            raise Refused(tr("Windows не разрешила вставку. Текст не изменён."), "error")
        self._app.changed_text(self._window)

    def _select_again(self, text: str):
        end = time.monotonic() + SELECT_SECONDS
        while time.monotonic() < end:
            yield
        yield from self._free_keys()
        if self._same_place:
            desktop.select_back(len(text))

    def _format(self, text: str):
        app = self._app
        self._give_back()  # The model needs some time, and the person may need the clipboard.
        if problem := service.refusal(text):
            raise Refused(problem)
        if (words := ready.words(text)) > ready.MOST:
            raise Refused(
                tr(
                    "Текст слишком длинный: {words} слов из {most}. Выделите его по частям.",
                    words=words,
                    most=ready.MOST,
                )
            )
        self.formatting = True
        app.formatting_changed()  # Esc works from the first moment, and the work in the background makes room.
        self._number = app.format_text(text)
        outcome, why = yield _WAIT
        if why == "cancelled":
            raise Refused(tr("Форматирование отменено, текст не изменён"))
        if outcome is None:
            raise Refused(tr("Текст не изменён: {reason}", reason=service.explain(why)), "warning")
        blocks = outcome.blocks
        body = markup.to_plain(blocks)
        core = text.strip()
        if body == core.replace("\r\n", "\n"):
            raise Refused(tr("Текст уже в порядке"))
        start = text.index(core)
        plain = text[:start] + body + text[start + len(core) :]
        if isinstance(text, Table):
            self._show(FORMAT, plain, blocks)
            return
        yield from self._exchange(text, plain, blocks)
