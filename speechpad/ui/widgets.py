"""Small widgets shared by the pages."""

from collections.abc import Callable

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from speechpad.i18n import tr
from speechpad.ui import theme
from speechpad.win import hotkey


def label(text: str = "", name: str = "", wrap: bool = False) -> QLabel:
    """Create a label with a style name."""
    result = QLabel()
    result.setTextFormat(Qt.TextFormat.PlainText)  # Names of files and devices must never act as HTML.
    result.setText(text)
    result.setObjectName(name)
    result.setWordWrap(wrap)
    return result


class Button(QPushButton):
    """A push button that shows the focus ring only to people who use the keyboard."""

    def focusInEvent(self, event) -> None:  # noqa: N802
        """Show the ring."""
        super().focusInEvent(event)
        keys = (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason, Qt.FocusReason.ShortcutFocusReason)
        if event.reason() in keys:
            restyle(self, ring=True)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        """Hide the ring."""
        super().focusOutEvent(event)
        if self.property("ring"):
            restyle(self, ring=False)


def button(text: str, action: Callable, primary: bool = False) -> QPushButton:
    """Create a push button."""
    result = Button(text)
    result.setCursor(Qt.CursorShape.PointingHandCursor)
    if primary:
        result.setObjectName("primary")
    result.clicked.connect(lambda: action())
    return result


def row(*items, spacing: int = 8) -> QHBoxLayout:
    """Lay out widgets in a row; `None` is a stretch."""
    layout = QHBoxLayout()
    layout.setSpacing(spacing)
    for item in items:
        if item is None:
            layout.addStretch(1)
        elif isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
    return layout


def restyle(widget: QWidget, **properties) -> None:
    """Set properties used by the style sheet and refresh the widget."""
    for name, value in properties.items():
        widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def write(target: QLabel, text: str) -> None:
    """Set the text of a label only if it is new: many times a second it is not."""
    if target.text() != text:
        target.setText(text)


def paint(widget: QWidget, sheet: str) -> None:
    """Set a style sheet only if it is new: Qt reads it anew every time."""
    if widget.styleSheet() != sheet:
        widget.setStyleSheet(sheet)


class Card(QFrame):
    """A white panel with a vertical layout."""

    def __init__(self, title: str = "", spacing: int = 8):
        super().__init__()
        self.setObjectName("card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 14, 16, 14)
        self.body.setSpacing(spacing)
        if title:
            self.body.addWidget(label(title, "cardTitle"))

    def add(self, *items) -> None:
        """Add widgets or layouts."""
        for item in items:
            self.body.addWidget(item) if isinstance(item, QWidget) else self.body.addLayout(item)

    def setting(self, title: str, widget: QWidget, hint: str = "") -> None:
        """Add a line with a title on the left and a control on the right."""
        if self.body.count():
            line = QFrame()
            line.setObjectName("line")
            self.body.addWidget(line)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        name = label(title)
        name.setBuddy(widget)
        widget.setAccessibleName(title)
        texts.addWidget(name)
        if hint:
            texts.addWidget(label(hint, "muted", wrap=True))
        line = QHBoxLayout()
        line.addLayout(texts, 1)
        line.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
        self.body.addLayout(line)


class NavButton(Button):
    """An entry of the side bar. The chosen one has the short accent line of Windows 11."""

    def __init__(self, title: str, picture: str, child: bool = False):
        super().__init__("  " + title, checkable=True)
        self.picture = picture
        self.setObjectName("nav")
        self.setProperty("child", child)
        self.setIconSize(QSize(18, 18))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(lambda _: self.paint_icon())

    def paint_icon(self) -> None:
        """Draw the icon in the colours of the theme."""
        self.setIcon(theme.icon(self.picture, theme.colors["accent" if self.isChecked() else "text"]))

    def paintEvent(self, event) -> None:  # noqa: N802
        """Add the line."""
        super().paintEvent(event)
        if self.isChecked():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.colors["accent"]))
            painter.drawRoundedRect(QRectF(0, self.height() / 2 - 8, 3, 16), 1.5, 1.5)


class Page(QWidget):
    """A scrollable page with a title."""

    def __init__(self, title: str, section: str = ""):
        super().__init__()
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("scrollBody")
        self.body = QVBoxLayout(content)
        self.body.setContentsMargins(32, 22, 32, 28)
        self.body.setSpacing(10)
        self.title = label(title, "title")
        self.head = row(*([label(f"{section}  ›", "crumb")] if section else []), self.title, None)
        self.body.addLayout(self.head)
        self.body.addSpacing(4)
        scroll.setWidget(content)
        outer.addWidget(scroll)

    def group(self, title: str, *items) -> Card:
        """Add a heading and a card below it."""
        card = Card()
        card.add(*items)
        self.body.addWidget(label(title, "group"))
        self.body.addWidget(card)
        return card

    def shown(self) -> None:
        """Called when the page becomes visible."""

    def hidden(self) -> None:
        """Called when the page is left or the window is closed."""

    def refresh(self) -> None:
        """Called after settings were imported or changed elsewhere."""


class Toggle(QCheckBox):
    """The switch from the design."""

    def __init__(self, checked: bool, changed: Callable[[bool], None]):
        super().__init__()
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(changed)

    def select(self, checked: bool) -> None:
        """Show a value without a signal."""
        self.blockSignals(True)
        self.setChecked(checked)
        self.blockSignals(False)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        """Fixed size."""
        return QSize(44, 26)

    def hitButton(self, _pos) -> bool:  # noqa: N802
        """The whole switch reacts."""
        return True

    def paintEvent(self, _event) -> None:  # noqa: N802
        """Draw the track and the knob."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(1.0 if self.isEnabled() else 0.4)
        track = QRectF(2, (self.height() - 20) / 2, 38, 20)
        on = self.isChecked()
        edge = "text" if self.hasFocus() else "accent" if on else "off"
        painter.setPen(QPen(QColor(theme.colors[edge]), 1.5 if self.hasFocus() else 1))
        painter.setBrush(QColor(theme.colors["accent" if on else "surface2"]))
        painter.drawRoundedRect(track, 10, 10)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.colors["on" if on else "muted"]))
        painter.drawEllipse(QRectF(track.right() - 16 if on else track.left() + 4, track.top() + 4, 12, 12))


class Choice(QComboBox):
    """A list of `(value, title)` pairs. The mouse wheel does not change it by accident."""

    def __init__(self, items: list[tuple[object, str]], value, changed: Callable[[object], None], width: int = 210):
        super().__init__()
        self.setMinimumWidth(width)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.fill(items, value)
        self.activated.connect(lambda _: changed(self.currentData()))

    def fill(self, items: list[tuple[object, str]], value) -> None:
        """Replace the items."""
        self.clear()
        for data, title in items:
            self.addItem(title, data)
        self.select(value)

    def select(self, value) -> None:
        """Select a value without a signal."""
        self.setCurrentIndex(max(0, self.findData(value)))

    def wheelEvent(self, event) -> None:  # noqa: N802
        """Leave the wheel to the page."""
        event.ignore()


class MicButton(QAbstractButton):
    """The big round record button with a ring that follows the voice."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(144, 144)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Начать или остановить запись"))
        self.recording = False
        self.level = 0.0

    def show_state(self, recording: bool, level: float = 0.0) -> None:
        """Update the look. It is painted only when something is new."""
        if (recording, level) != (self.recording, self.level):
            self.recording, self.level = recording, level
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        """Draw the ring, the circle and the icon."""
        c = theme.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(1.0 if self.isEnabled() else 0.4)
        painter.setPen(Qt.PenStyle.NoPen)
        ring = QColor(c["red"] if self.recording else c["accent"])
        ring.setAlpha(45)
        painter.setBrush(ring)
        grow = 7 + 9 * self.level if self.recording else 9
        painter.drawEllipse(QRectF(self.rect()).center(), 56 + grow, 56 + grow)
        hover = "active" if self.isDown() else "hover" if self.underMouse() else "accent"
        painter.setBrush(QColor(c["red"] if self.recording else c[hover]))
        if self.hasFocus():
            painter.setPen(QPen(QColor(c["text"]), 2))
        painter.drawEllipse(QRectF(self.rect()).center(), 56, 56)
        pixmap = theme.icon_pixmap("stop" if self.recording else "mic", c["on"], 44, filled=self.recording)
        painter.drawPixmap(50, 50, pixmap)

    def enterEvent(self, event) -> None:  # noqa: N802
        """Repaint for the hover colour."""
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        """Repaint for the normal colour."""
        self.update()
        super().leaveEvent(event)


class HotkeyEdit(QLineEdit):
    """Click, press a combination, done."""

    captured = Signal(str)
    _listening = False  # Qt sends events before __init__ has finished.

    def __init__(self, value: str):
        super().__init__(value)
        self.setPlaceholderText(tr("Не задана"))
        self.setReadOnly(True)
        self.setFixedWidth(210)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.value = value
        self.started: Callable[[], None] = lambda: None
        self.finished: Callable[[], None] = lambda: None

    def mousePressEvent(self, _event) -> None:  # noqa: N802
        """Start listening."""
        if not self._listening:
            self._listening = True
            self.started()  # The old hotkey must not fire while a new one is chosen.
            self.setText(tr("Нажмите клавиши…"))

    def show_value(self, value: str) -> None:
        """Show a combination."""
        self.value = value
        if not self._listening:
            self.setText(value)

    def _stop(self) -> None:
        if self._listening:
            self._listening = False
            self.setText(self.value)
            self.finished()

    def focusOutEvent(self, event) -> None:  # noqa: N802
        """Cancel when the user clicks elsewhere."""
        self._stop()
        super().focusOutEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        """Read the combination."""
        if not self._listening:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Space):
                self.mousePressEvent(None)
            else:
                super().keyPressEvent(event)
            return
        if event.key() == Qt.Key.Key_Escape:
            self._stop()
            return
        flags = event.modifiers()
        modifiers = {
            name
            for name, flag in (
                ("Ctrl", Qt.KeyboardModifier.ControlModifier),
                ("Alt", Qt.KeyboardModifier.AltModifier),
                ("Shift", Qt.KeyboardModifier.ShiftModifier),
                ("Win", Qt.KeyboardModifier.MetaModifier),
            )
            if flags & flag
        }
        vk = event.nativeVirtualKey()
        if vk in hotkey.MODIFIER_KEYS:
            self.setText("+".join(m for m in ("Ctrl", "Win", "Alt", "Shift") if m in modifiers) + "+…")
            return
        text = hotkey.describe(modifiers, vk)
        self._listening = False
        self.setText(self.value)
        self.captured.emit(text if text and hotkey.parse(text) else "")

    def event(self, event) -> bool:
        """Tab must be readable as a key too."""
        if self._listening and event.type() == event.Type.KeyPress:
            self.keyPressEvent(event)
            return True
        return super().event(event)
