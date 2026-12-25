"""The look of the recording indicator: a panel of glass and a text whose old lines roll away."""

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPixmap, QTextLayout, QTextOption
from PySide6.QtWidgets import QFrame, QLabel

from speechpad.ui import theme

RADIUS = 20.0
ROLL_MS = 260


def _shade(color: str, alpha: int) -> QColor:
    result = QColor(color)
    result.setAlpha(alpha)
    return result


class Glass(QFrame):
    """A see-through panel with a bright rim and a soft shine. It is painted only when something changes."""

    def paintEvent(self, _event) -> None:  # noqa: N802
        """Draw the body, the shine and the rim."""
        dark = QColor(theme.colors["surface"]).lightness() < 128
        rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        radius = min(RADIUS, rect.height() / 2)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        body = QLinearGradient(rect.topLeft(), rect.bottomRight())
        body.setColorAt(0.0, _shade(theme.colors["surface"], 232))
        body.setColorAt(0.55, _shade(theme.colors["surface"], 214))
        body.setColorAt(1.0, _shade(theme.colors["accent2"], 226))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(body)
        painter.drawRoundedRect(rect, radius, radius)

        shine = QLinearGradient(rect.topLeft(), QPointF(rect.left(), rect.top() + min(rect.height() * 0.6, 40)))
        shine.setColorAt(0.0, QColor(255, 255, 255, 38 if dark else 170))
        shine.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setBrush(shine)
        painter.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), radius - 1.5, radius - 1.5)

        # Light catches the upper left and the lower right edge; between them the edge is dim.
        rim = QLinearGradient(rect.topLeft(), rect.bottomRight())
        rim.setColorAt(0.0, QColor(255, 255, 255, 150 if dark else 255))
        rim.setColorAt(0.45, _shade(theme.colors["edge"], 150))
        rim.setColorAt(1.0, QColor(255, 255, 255, 110 if dark else 255))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(rim, 1.5))
        painter.drawRoundedRect(rect, radius, radius)
        if not dark:  # A white rim alone is lost on a white page.
            painter.setPen(QPen(QColor(0, 0, 0, 40), 1))
            painter.drawRoundedRect(rect.adjusted(-0.5, -0.5, 0.5, 0.5), radius + 0.5, radius + 0.5)


class Roll(QLabel):
    """The last lines of a growing text. A line that has no room any more slides up and fades away.

    It is a label, so that screen readers and the Windows test can read the text; it paints itself.
    """

    def __init__(self, count: int):
        super().__init__()
        self.setObjectName("preview")
        self._count = count
        self.lines: list[str] = []  # All lines of the text; the last `count` of them are on the screen.
        self.animation = QVariantAnimation(self, duration=ROLL_MS, startValue=1.0, endValue=0.0)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(lambda _: self.update())
        self._picture = QPixmap()  # Kept between two paintings: an animation needs many of them.
        self._fade: tuple[int, QLinearGradient] | None = None
        self._rolled = 0  # How many lines the running animation moves.

    def visible_lines(self) -> list[str]:
        """Return the lines that are on the screen when nothing moves."""
        return self.lines[-self._count :]

    def setText(self, text: str) -> None:  # noqa: N802
        """Take a new text; it rolls when it got more lines than there is room for."""
        if text == self.text():
            return
        super().setText(text)
        before = self.lines
        self.lines = self._wrap(text)
        added = len(self.lines) - len(before)
        if not text:
            self.animation.stop()
        elif before and added > 0 and len(self.lines) > self._count and self.isVisible():
            self._rolled = min(added, self._count)
            self.animation.stop()
            self.animation.start()
        self.update()

    def resizeEvent(self, _event) -> None:  # noqa: N802
        """Wrap again for the new width."""
        self.lines = self._wrap(self.text())

    def _wrap(self, text: str) -> list[str]:
        if not text or self.width() <= 0:
            return []
        layout = QTextLayout(text, self.font())
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        result = []
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(self.width())
            result.append(text[line.textStart() : line.textStart() + line.textLength()].rstrip())
        layout.endLayout()
        return result

    def paintEvent(self, _event) -> None:  # noqa: N802
        """Draw the newest lines at the lower edge; lines on their way out fade at the upper edge."""
        if not self.lines:
            return
        picture = self._empty_picture()
        moving = self.animation.state() == QVariantAnimation.State.Running
        shift = self.animation.currentValue() if moving else 0.0
        step, ascent = self.fontMetrics().lineSpacing(), self.fontMetrics().ascent()
        painter = QPainter(picture)
        painter.setFont(self.font())
        painter.setPen(QColor(theme.colors["text"]))
        shown = self.lines[-(self._count + (self._rolled if moving else 0)) :]
        offset = shift * self._rolled * step
        top = self.height() - len(shown) * step + offset
        for number, line in enumerate(shown):
            painter.drawText(QPointF(0, top + number * step + ascent), line)
        if moving:  # The upper edge of the area dissolves what leaves through it.
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            painter.fillRect(QRectF(0, 0, self.width(), self.height()), self._fading(step))
        painter.end()
        QPainter(self).drawPixmap(0, 0, picture)

    def _empty_picture(self) -> QPixmap:
        """Return the picture to paint on, a new one only for another size or screen."""
        ratio = self.devicePixelRatioF()
        width, height = round(self.width() * ratio), round(self.height() * ratio)
        picture = self._picture
        if (picture.width(), picture.height(), picture.devicePixelRatioF()) != (width, height, ratio):
            picture = self._picture = QPixmap(width, height)
            picture.setDevicePixelRatio(ratio)
        picture.fill(Qt.GlobalColor.transparent)
        return picture

    def _fading(self, step: int) -> QLinearGradient:
        if self._fade is None or self._fade[0] != step:
            fade = QLinearGradient(0, 0, 0, step * 0.8)
            fade.setColorAt(0.0, QColor(0, 0, 0, 0))
            fade.setColorAt(1.0, QColor(0, 0, 0, 255))
            self._fade = step, fade
        return self._fade[1]
