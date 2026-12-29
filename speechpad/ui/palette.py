"""The menu above any program: on the left what works without internet, on the right what an AI service does."""

import sys

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from speechpad.actions import OFFLINE, ONLINE
from speechpad.assist import Row
from speechpad.i18n import tr
from speechpad.tasks import ASK
from speechpad.ui import theme
from speechpad.ui.widgets import label, row
from speechpad.win import desktop

_ROW = Qt.ItemDataRole.UserRole
WIDTH, LINE, LINES = 660, 34, 11
GAP = 8  # Between the text cursor and the menu.


class _Line(QStyledItemDelegate):
    """Draws the icon, the title and the hint of a line."""

    def sizeHint(self, _option, _index) -> QSize:  # noqa: N802
        """All lines have the same height."""
        return QSize(100, LINE)

    def paint(self, painter: QPainter, option, index) -> None:
        """Draw one line."""
        found: Row = index.data(_ROW)
        area = option.rect.adjusted(2, 1, -2, -1)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = theme.colors
        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(colors["accent2"]))
            painter.drawRoundedRect(area, 5, 5)
        text = colors["text" if found.enabled else "off"]
        if found.icon:
            top = area.top() + (area.height() - 18) // 2
            painter.drawPixmap(area.left() + 8, top, theme.icon_pixmap(found.icon, text, 18))
        right = area.right() - 10
        if found.more:
            painter.drawPixmap(
                right - 14, area.top() + (area.height() - 16) // 2, theme.icon_pixmap("right", colors["muted"], 16)
            )
            right -= 22
        font, small = QFont(option.font), QFont(option.font)
        small.setPixelSize(12)
        left, middle = area.left() + 36, Qt.AlignmentFlag.AlignVCenter
        painter.setFont(font)
        needed = min(painter.fontMetrics().horizontalAdvance(found.title), right - left)
        if found.hint:
            painter.setFont(small)
            room = max(right - left - needed - 14, 0)
            hint = painter.fontMetrics().elidedText(found.hint, Qt.TextElideMode.ElideRight, room)
            painter.setPen(QColor(colors["muted"]))
            painter.drawText(
                QRect(left, area.top(), right - left, area.height()), middle | Qt.AlignmentFlag.AlignRight, hint
            )
        painter.setFont(font)
        painter.setPen(QColor(text))
        title = painter.fontMetrics().elidedText(found.title, Qt.TextElideMode.ElideRight, right - left)
        painter.drawText(
            QRect(left, area.top(), right - left, area.height()), middle | Qt.AlignmentFlag.AlignLeft, title
        )
        painter.restore()


class _Part(QFrame):
    """One of the two parts: a title that says where the work is done, and its lines."""

    def __init__(self, title: str, name: str, chosen, touched):
        super().__init__()
        self.setObjectName("palettePart")
        body = QVBoxLayout(self)
        body.setContentsMargins(6, 8, 6, 6)
        body.setSpacing(4)
        self.title, self.note = label(title, name), label("", "muted")
        head = row(self.title, None, self.note)
        head.setContentsMargins(8, 0, 6, 0)
        body.addLayout(head)
        self.list = QListWidget()
        self.list.setAccessibleName(title)
        self.list.setItemDelegate(_Line(self.list))
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # The search has the keyboard all the time.
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMouseTracking(True)
        self.list.itemClicked.connect(lambda item: chosen(item.data(_ROW)))
        self.list.itemEntered.connect(lambda item: touched(self, self.list.row(item)))
        body.addWidget(self.list, 1)
        self.empty = label("", "muted", wrap=True)
        self.empty.setContentsMargins(8, 2, 8, 6)
        body.addWidget(self.empty)

    def fill(self, rows: list[Row], empty: str = "") -> None:
        """Show these lines."""
        self.list.clear()
        for found in rows:
            item = QListWidgetItem(found.title)
            item.setData(_ROW, found)
            item.setData(
                Qt.ItemDataRole.AccessibleTextRole, f"{found.title}. {found.hint}" if found.hint else found.title
            )
            if not found.enabled:
                item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(item)
        self.empty.setText(empty)
        self.empty.setVisible(bool(empty) and not rows)
        self.list.setVisible(bool(rows) or not empty)


class Palette(QWidget):
    """The menu window. It takes the keyboard, and closes as soon as it loses it."""

    def __init__(self, app):
        super().__init__(
            None,
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.app, self.assist = app, app.assist
        self.setWindowTitle(tr("SpeechPad: меню"))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = QFrame()
        panel.setObjectName("palette")
        outer.addWidget(panel)
        body = QVBoxLayout(panel)
        body.setContentsMargins(12, 12, 12, 8)
        body.setSpacing(8)
        self.search = QLineEdit(objectName="paletteSearch")
        self.search.setAccessibleName(tr("Поиск действия"))
        self.search.installEventFilter(self)
        self.search.textChanged.connect(self._filter)
        self.glass = self.search.addAction(theme.icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.state = label("", "muted")
        self.state.setContentsMargins(4, 0, 4, 0)
        body.addWidget(self.search)
        body.addWidget(self.state)
        self.offline = _Part(tr("SpeechPad · без интернета"), "offlineTitle", self._choose, self._touch)
        self.online = _Part(tr("ИИ · через интернет"), "onlineTitle", self._choose, self._touch)
        self.single = _Part("", "cardTitle", self._choose, self._touch)  # A list that was opened.
        self.parts = [self.offline, self.online]
        grid = QGridLayout()
        grid.setSpacing(8)
        grid.addWidget(self.offline, 0, 0)
        grid.addWidget(self.online, 0, 1)
        grid.addWidget(self.single, 0, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        body.addLayout(grid, 1)
        self.help = label("", "muted")
        self.help.setContentsMargins(4, 0, 4, 0)
        body.addWidget(self.help)
        self.inside = ""  # The list that is open.
        self._anchor = QRect()
        app.assist.opened.connect(self.open)
        app.assist.closed.connect(self.hide)

    # Showing -----------------------------------------------------------------------------------

    def open(self, inside: str) -> None:
        """Show the menu for the place where the person is. It comes again when the selected text is there late."""
        fresh = not self.isVisible()
        if fresh:
            self.glass.setIcon(theme.icon("search"))
            self.search.clear()
            self.inside = inside
        self._fill()
        if not fresh:
            return
        self._put_near(self.assist.place)
        # Else a dialog of ours that is open would keep the keyboard for itself.
        modal = QApplication.activeModalWidget() is not None
        self.setWindowModality(Qt.WindowModality.ApplicationModal if modal else Qt.WindowModality.NonModal)
        self.show()
        self.raise_()
        if sys.platform == "win32":
            desktop.bring(int(self.winId()))
        self.activateWindow()
        self.search.setFocus()

    def _put_near(self, place) -> None:
        """Move next to the text cursor, or to the mouse when Windows does not know where the cursor is."""
        self.setFixedWidth(WIDTH)
        many = max(part.list.count() for part in self.parts)
        self.setFixedHeight(170 + LINE * min(max(many, 7), LINES))
        found = desktop.caret(place.window)
        if place.own is None and found:
            top, bottom = (logical(QPoint(found[0], y)) for y in (found[1], found[2]))
        elif place.own is not None:
            field = place.own.field
            area = field.inputMethodQuery(Qt.InputMethodQuery.ImCursorRectangle)
            area = area.toRect() if hasattr(area, "toRect") else area
            holder = field.viewport() if hasattr(field, "viewport") else field
            top, bottom = holder.mapToGlobal(area.topLeft()), holder.mapToGlobal(area.bottomLeft())
        else:
            top = bottom = QCursor.pos()
        self.move(position(top, bottom, self.size()))

    def event(self, event) -> bool:
        """A click outside takes the keyboard away: the menu closes."""
        if event.type() == QEvent.Type.WindowDeactivate and self.isVisible():
            self.assist.leave()
        return super().event(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        """Also when the system hides it."""
        super().hideEvent(event)
        self.assist.leave()

    # Lines -------------------------------------------------------------------------------------

    def _fill(self) -> None:
        inside = bool(self.inside)
        self.single.setVisible(inside)
        for part in self.parts:
            part.setVisible(not inside)
        self.state.setText(self.assist.state())
        self.search.setPlaceholderText(tr("Поиск") if inside else tr("Что сделать?"))
        self.help.setText(
            tr("Enter — выбрать · ← — назад · Esc — закрыть")
            if inside
            else tr("↑ ↓ — выбрать · ← → — раздел · Enter — выполнить · Esc — закрыть")
        )
        self._filter()

    def _filter(self, *_) -> None:
        wanted = self.search.text().strip().lower()
        nothing = tr("Ничего не найдено")
        fits = lambda found: all(word in f"{found.title} {found.hint}".lower() for word in wanted.split())  # noqa: E731
        if self.inside:
            self.single.title.setText(self.assist.title(self.inside))
            self.single.fill([r for r in self.assist.inside(self.inside) if fits(r)], nothing)
        else:
            self.offline.fill([r for r in self.assist.rows(OFFLINE) if fits(r)], nothing)
            wish = self.assist.wish(self.search.text())
            found = [r for r in self.assist.rows(ONLINE) if fits(r)]
            self.online.fill([*found, *([wish] if wish else [])], nothing)
            self.online.note.setText(self.assist.service())
        # Enter after a typing mistake must not send a text: the line that sends the search is marked by hand.
        self._touch(next((p for p in self._visible() if self._first(p) >= 0 and not self._sends(p)), None))

    @staticmethod
    def _sends(part: _Part) -> bool:
        found = part.list.item(Palette._first(part)).data(_ROW)
        return found.id == ASK and found.value is not None

    def _visible(self) -> list[_Part]:
        return [self.single] if self.inside else self.parts

    @staticmethod
    def _first(part: _Part, start: int = 0, step: int = 1) -> int:
        """Return the next line that can be chosen, or -1."""
        line = start
        while 0 <= line < part.list.count():
            if part.list.item(line).data(_ROW).enabled:
                return line
            line += step
        return -1

    def _touch(self, part: _Part | None, line: int | None = None) -> None:
        """Mark one line; only one part has a mark."""
        for other in (self.offline, self.online, self.single):
            if other is not part:
                other.list.setCurrentRow(-1)
        if part is None:
            return
        line = self._first(part) if line is None else line
        if line >= 0 and part.list.item(line).data(_ROW).enabled:
            part.list.setCurrentRow(line)

    @property
    def current(self) -> tuple[_Part, int]:
        """The part and the number of the marked line."""
        parts = self._visible()
        return next(((p, p.list.currentRow()) for p in parts if p.list.currentRow() >= 0), (parts[0], -1))

    def _step(self, step: int) -> None:
        part, line = self.current
        after = self._first(part, line + step, step)
        parts = self._visible()
        if after < 0 and len(parts) > 1:  # Behind the last line the other part begins.
            part = parts[(parts.index(part) + 1) % 2]
            after = self._first(part, 0 if step > 0 else part.list.count() - 1, step)
        if after >= 0:
            self._touch(part, after)

    def _side(self, part: _Part) -> None:
        if (line := self._first(part, min(max(self.current[1], 0), max(part.list.count() - 1, 0)))) >= 0:
            self._touch(part, line)
        elif self._first(part) >= 0:
            self._touch(part)

    def _choose(self, found: Row) -> None:
        if not found.enabled:
            return
        if found.more and not self.inside:
            self.inside = found.id
            self.search.clear()
            self._fill()
        else:
            self.assist.choose(found)

    def _enter(self) -> None:
        part, line = self.current
        if line >= 0:
            self._choose(part.list.item(line).data(_ROW))

    def _back(self) -> None:
        self.inside = ""
        self.search.clear()
        self._fill()

    def eventFilter(self, _watched, event) -> bool:  # noqa: N802
        """The keys work while the search has the focus."""
        if event.type() != QEvent.Type.KeyPress:
            return False
        key, empty = event.key(), not self.search.text()
        if key == Qt.Key.Key_Escape:
            self.assist.leave()
        elif key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            self._step(1 if key == Qt.Key.Key_Down else -1)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._enter()
        elif key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            if not self.inside:
                self._side(self.online if self.current[0] is self.offline else self.offline)
        elif self.inside and empty and key in (Qt.Key.Key_Left, Qt.Key.Key_Backspace):
            self._back()
        elif not self.inside and empty and key == Qt.Key.Key_Left:
            self._side(self.offline)
        elif not self.inside and empty and key == Qt.Key.Key_Right:
            part, line = self.current
            if line >= 0 and part.list.item(line).data(_ROW).more:
                self._enter()
            else:
                self._side(self.online)
        else:
            return False
        return True


def logical(point: QPoint, screens=None) -> QPoint:
    """Turn a point in pixels, as Windows gives it, into one of Qt: every screen has its own scale."""
    for screen in screens or QGuiApplication.screens():
        area, ratio = screen.geometry(), screen.devicePixelRatio()
        size = QSize(round(area.width() * ratio), round(area.height() * ratio))
        if QRect(area.topLeft(), size).contains(point):  # The corner is the same in both.
            return area.topLeft() + (point - area.topLeft()) / ratio
    return QCursor.pos()


def position(top: QPoint, bottom: QPoint, size: QSize, area: QRect | None = None) -> QPoint:
    """Return the corner of the menu: below the cursor, above it when there is no room, always inside of the screen."""
    if area is None:
        screen = QGuiApplication.screenAt(bottom) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
    y = bottom.y() + GAP
    if y + size.height() > area.bottom():
        above = top.y() - GAP - size.height()
        y = above if above >= area.top() else area.bottom() + 1 - size.height()
    x = min(bottom.x(), area.right() + 1 - size.width())
    return QPoint(max(x, area.left()), max(y, area.top()))
