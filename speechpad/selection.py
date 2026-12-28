"""Takes the text that is selected in any program, changes it and puts it back in its place.

The text comes through the clipboard with Ctrl+C, and the person gets the old content of the clipboard back. Nothing
here waits: the steps are generators, and a timer goes on with them only while there is something to do.
"""

import logging
import re
import time

from PySide6.QtCore import QMimeData, QObject, QTimer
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
SELECT_SECONDS = 0.12  # The program puts the text in its place before it is selected again.
MOST = 200_000  # Characters.
MOST_SELECTED = 1000  # A longer text is not selected again: that needs a key press for every character.
_WAIT = object()  # The next step comes when the formatter has answered.

_TABLE = re.compile(r'value="(?:Biff\d*|XML Spreadsheet|Csv|Link Source Descriptor)"', re.I)
_WEB = 'value="Chromium Web Custom MIME Data Format"'
_LINE = ('value="MSDEVLineSelect"', 'value="VisualStudioEditorOperationsLineCutCopyClipboardTag"')
# These copy the whole line when nothing is selected, and most of them do not say so.
_EDITORS = {
    "code", "code - insiders", "vscodium", "cursor", "windsurf", "sublime_text", "notepad++", "devenv", "zed",
    "idea64", "pycharm64", "webstorm64", "phpstorm64", "clion64", "rider64", "goland64", "rubymine64", "datagrip64",
    "rustrover64", "studio64",
}  # fmt: skip


class Refused(Exception):
    """Nothing is changed. The text is for the person."""

    def __init__(self, text: str, kind: str = "info"):
        super().__init__(text)
        self.kind = kind


def _nothing() -> Refused:
    return Refused(tr("Сначала выделите текст"))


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


def text_of(data: QMimeData, program: str = "") -> str:
    """Return the selected text out of what a program has copied. Raises `Refused` for everything else."""
    names = data.formats()
    plain = any(name.startswith("text/plain") for name in names)
    if any(url.isLocalFile() for url in data.urls()) or not plain and (names or data.hasImage()):
        raise Refused(tr("Выделен не текст, ничего не изменено"))
    text = data.text()
    if not text.strip() or _whole_line(data, text, program):
        raise _nothing()
    page = data.html().lower() if data.hasHtml() else ""
    cells = "<table" in page and ("\t" in text or "\n" in text.strip())
    if any(_TABLE.search(name) for name in names) or "google-sheets" in page or cells:
        raise Refused(tr("Это таблица: её текст не изменяется"))
    if len(text) > MOST:
        raise Refused(tr("Выделенный текст слишком длинный. Выделите его по частям."))
    return text


class Selection(QObject):
    """Changes the selected text of the program in front, one request at a time."""

    def __init__(self, app):
        super().__init__(app)
        self._app = app
        self._steps = None
        self._number = 0
        self.formatting = False  # The model works on the text.
        self._window = self._focus = 0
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
        self._steps = self._change(action, window)
        self._go()
        if self.busy and not self.formatting:
            self._timer.start()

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
            raise Refused(tr("Для текста внутри SpeechPad есть страница «Конвертер»"))
        profile = app.profile(self._window)
        if desktop.is_terminal(self._window) or profile and profile["paste"] == "ctrl_shift_v":
            raise Refused(tr("В терминале это не работает: Ctrl+C остановил бы запущенную программу"))
        if action == FORMAT and not service.ready():
            app.smart_model_needed.emit()
            raise Refused(tr("Модель форматирования не загружена"), "warning")
        self._focus = desktop.focus(self._window)
        text = yield from self._copied()
        if action == FORMAT:
            yield from self._format(text)
            return
        new = next_case(text) if action == CASE else other_alphabet(text, app.settings["uz_alphabet"])
        if new == text:
            raise Refused(tr("В этом тексте нечего менять"))
        self._paste(new)
        if action == CASE and self._focus and len(new) <= MOST_SELECTED:
            yield from self._select_again(new)

    def _free_keys(self):
        end = time.monotonic() + KEY_SECONDS
        while not desktop.keys_are_free():
            if time.monotonic() > end:
                desktop.free_keys()
                return
            yield

    @property
    def _same_place(self) -> bool:
        return desktop.foreground() == self._window and desktop.focus(self._window) == self._focus

    def _copied(self):
        """Press Ctrl+C and return the text. From here on `_saved` holds the clipboard of the person."""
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
        end = time.monotonic() + COPY_SECONDS
        desktop.press_copy()
        while (now := desktop.clipboard_number()) == number:
            if time.monotonic() > end:
                raise _nothing()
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
        if "\t" in text.strip():
            raise Refused(tr("Это таблица: её текст не изменяется"))
        words = ready.words(text)
        if words < ready.LEAST:
            raise Refused(tr("Для форматирования нужно хотя бы {count} слов подряд", count=ready.LEAST))
        if words > ready.MOST:
            raise Refused(
                tr(
                    "Текст слишком длинный: {words} слов из {most}. Выделите его по частям.",
                    words=words,
                    most=ready.MOST,
                )
            )
        self._number, self.formatting = app.format_text(text), True
        app.formatting_changed()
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
        try:
            if app.recording or app.recognising or not self._same_place or (yield from self._copied()) != text:
                raise _nothing()
        except Refused:
            self._saved = None
            app.copy(plain, blocks)
            raise Refused(
                tr("Окно или выделение изменилось. Готовый текст в буфере обмена: вставьте его, где нужно."), "warning"
            ) from None
        self._paste(plain, markup.to_html(blocks) if markup.structured(blocks) else "")
