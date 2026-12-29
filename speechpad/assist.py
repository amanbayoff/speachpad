"""Behind the menu that opens above any program: what is offered there, and what happens when something is chosen."""

import logging
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Signal

from speechpad import actions
from speechpad.actions import ONLINE
from speechpad.history import blocks_of
from speechpad.i18n import tr
from speechpad.selection import ALPHABET, CASE, FORMAT, Place
from speechpad.smart import service
from speechpad.text import snippets
from speechpad.win import desktop

log = logging.getLogger(__name__)
_CHANGES = {"text.alphabet": ALPHABET, "text.case": CASE, "text.format": FORMAT}
MOST_WORDS = 5  # A longer selection is not a word for the dictionary.
RECENT = 10
TITLE = 70  # Characters of a text in a list.


@dataclass
class Row:
    """One line of the menu as the person sees it now."""

    id: str
    title: str
    icon: str = ""
    hint: str = ""  # Its hotkey, or why it does not work now.
    more: bool = False
    enabled: bool = True
    value: object = None  # What was chosen from a list.


def short(text: str) -> str:
    """Return the beginning of a text in one line."""
    line = " ".join(text[: 4 * TITLE].split())
    return line if len(line) <= TITLE else line[: TITLE - 1].rstrip() + "…"


class Assist(QObject):
    """The state of the menu. The window only shows it."""

    opened = Signal(str)  # The menu is wanted, with this list open. It comes again when the text is there late.
    closed = Signal()  # The menu has to go.
    page = Signal(str)  # A page of the main window is wanted.
    word = Signal(str)  # A word for the dictionary.

    def __init__(self, app):
        super().__init__(app)
        self._app = app
        self.place = Place()
        self.shown = False  # Whether the menu is open.
        self._inside = ""
        self._next = None  # What to do as soon as nobody waits for the clipboard any more.
        app.selection.idle.connect(self._go_on)

    @property
    def busy(self) -> bool:
        """Whether something of the person would be lost if the program ended now."""
        return self.shown or self._next is not None

    # The menu ----------------------------------------------------------------------------------

    def open(self, inside: str = "") -> None:
        """Open the menu above the program in front, or close it when it is open already."""
        if self.shown:
            self.leave()
            return
        if self._app.recording or self._app.recognising:
            self._app.notice.emit(tr("Сначала закончите диктовку"), "info")
            return
        self._inside = inside
        self._next = None
        self._app.selection.look(0, self._looked, copy=not inside)

    def _looked(self, place: Place, _last: bool) -> None:
        self.place = place
        if self._next is None and (self.shown or not self._app.recording):
            self.shown = True
            self.opened.emit(self._inside)

    def leave(self) -> int:
        """Close the menu without doing anything. Returns the window where the person was, or 0."""
        if not self.shown:
            return 0
        self.shown = False
        self._app.selection.settle()
        self.closed.emit()
        return self.place.window if self.place.own is None else 0

    def rows(self, part: str) -> list[Row]:
        """Return the lines of one part of the menu for the place where the person is."""
        app, place = self._app, self.place
        if part == ONLINE:
            return [self._row(actions.CONNECT)]
        found = []
        for action in actions.ordered(app.settings, part):
            if action.id not in app.settings["menu_hidden"] and self._possible(action):
                found.append((not action.text, self._row(action)))
        if place.text:  # What changes the selected text comes first.
            found.sort(key=lambda pair: pair[0])
        return [row for _, row in found]

    def _row(self, action: actions.Action) -> Row:
        row = Row(action.id, tr(action.title), action.icon, actions.key_of(self._app.settings, action), action.more)
        if action.id == "text.format" and not service.ready():
            row.hint = tr("нужна модель")
        return row

    def _possible(self, action: actions.Action) -> bool:
        app, text = self._app, self.place.text
        if action.text:
            return bool(text) and (action.id != "text.word" or len(text.split()) <= MOST_WORDS and len(text) <= 100)
        if action.id == "talk.paste":
            return bool(app.last.text or app.history.search(limit=1))
        if action.id == "talk.undo":
            return app.can_undo
        if action.id == "insert.snippets":
            return bool(app.settings["snippets"])
        if action.id == "insert.recent":
            return bool(app.history.search(limit=1))
        return True

    def inside(self, name: str) -> list[Row]:
        """Return the lines of a list."""
        if name == "insert.snippets":
            found = self._app.settings["snippets"]
            return [Row(name, short(s["phrase"]), "command", short(s["text"]), value=s["text"]) for s in found]
        if name == "insert.recent":
            found = self._app.history.search(limit=RECENT)
            return [Row(name, short(r["text"]), "clock", value=(r["text"], blocks_of(r))) for r in found]
        return []

    @staticmethod
    def title(name: str) -> str:
        """Return the heading of a list."""
        return tr(actions.BY_ID[name].title)

    def service(self) -> str:
        """Say which service would get a text."""
        return ""

    def state(self) -> str:
        """Say in one line what the menu has found."""
        place = self.place
        if place.text:
            return tr("Выделено слов: {count}", count=len(place.text.split()))
        if place.terminal:
            return tr("Терминал: действия с текстом здесь не работают, Ctrl+C остановил бы программу")
        nothing = place.why == tr("Сначала выделите текст")
        return tr("Текст не выделен: результат вставится у курсора") if nothing else place.why

    # What was chosen ---------------------------------------------------------------------------

    def choose(self, row: Row) -> None:
        """The person has chosen a line of the menu."""
        place = self.place
        self.shown = False
        self.closed.emit()
        self._soon(lambda: self._do(row.id, place, row.value))

    def press(self, name: str) -> None:
        """The hotkey of a single action: it needs no menu."""
        if self.shown:
            self.leave()
        if self._app.recording or self._app.recognising:
            self._app.notice.emit(tr("Сначала закончите диктовку"), "info")
            return
        action = actions.BY_ID.get(name)
        if action is None:
            return
        if action.more:
            self.open(name)
            return
        self._next = None
        self._app.selection.look(0, lambda place, last: self._pressed(action, place, last), copy=action.text)

    def _pressed(self, action: actions.Action, place: Place, last: bool) -> None:
        if self._next is not None:
            return
        if action.text and not place.text:
            if last:  # Else the text may still come.
                self._app.notice.emit(place.why, "info")
            return
        self._soon(lambda: self._do(action.id, place, None))

    def _soon(self, work) -> None:
        """Do something as soon as the clipboard is free again."""
        self._next = work
        self._app.selection.settle()
        if not self._app.selection.busy:
            self._go_on()

    def _go_on(self) -> None:
        if self._next is not None:
            QTimer.singleShot(0, self._run)  # The steps before have not quite ended.

    def _run(self) -> None:
        work, self._next = self._next, None
        if work is not None:
            work()

    def _do(self, name: str, place: Place, value: object) -> None:
        app = self._app
        if name in _CHANGES:
            if name == "text.format" and not service.ready():
                self.page.emit("smart")
            else:
                app.selection.use(_CHANGES[name], place)
        elif name == "text.word":
            self.word.emit(" ".join(place.text.split()))
        elif name == "talk.start":
            app.selection.back(place, app.start_recording)
        elif name == "talk.paste":
            app.selection.back(place, app.paste_last)
        elif name == "talk.undo":
            app.undo()
        elif name == "insert.snippets":
            self._insert_snippet(place, value)
        elif name == "insert.recent":
            text, blocks = value
            self.insert(place, text, blocks)
        elif name in actions.PAGES:
            self.page.emit(actions.PAGES[name])
        elif name == actions.CONNECT.id:
            self.page.emit("ai")

    def _insert_snippet(self, place: Place, text: str) -> None:
        if self._app.settings["snippet_variables"]:
            text = snippets.expand(text, desktop.clipboard_text)
        if text := snippets.clean(text):
            self.insert(place, text)
        else:
            self._app.notice.emit(tr("Фрагмент пуст: в буфере обмена нет текста"), "info")

    def insert(self, place: Place, text: str, blocks: list | None = None) -> None:
        """Write a text at the cursor, or over what is selected."""
        self._app.selection.put(place, text, blocks)
