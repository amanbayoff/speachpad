"""Windows with a title bar in the style of Windows 11.

On Windows the native frame stays underneath: shadow, round corners, animations, snapping and Alt+Space keep
working, only its title bar is given to our own widget.
"""

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from speechpad.i18n import tr
from speechpad.ui import theme

WINDOWS = sys.platform == "win32"
_WM_NCCALCSIZE, _WM_NCHITTEST = 0x0083, 0x0084
_CLIENT, _CAPTION = 1, 2
# Codes of the edges by (left, right, top, bottom).
_EDGES = {
    (1, 0, 0, 0): 10, (0, 1, 0, 0): 11, (0, 0, 1, 0): 12, (1, 0, 1, 0): 13,
    (0, 1, 1, 0): 14, (0, 0, 0, 1): 15, (1, 0, 0, 1): 16, (0, 1, 0, 1): 17,
}  # fmt: skip
_BORDER = 6
_CAPTION_STYLE, _RESIZABLE_STYLE = 0x00C80000, 0x00070000  # Caption + system menu; sizing frame + both boxes.


class CaptionButton(QAbstractButton):
    """Minimise, maximise or close."""

    def __init__(self, kind: str, title: str, action, height: int):
        super().__init__()
        self.kind = kind
        self.setFixedSize(46, height)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName(title)
        self.setToolTip(title)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.clicked.connect(lambda: action())

    def sizeHint(self) -> QSize:  # noqa: N802
        """Fixed size."""
        return self.size()

    def paintEvent(self, _event) -> None:  # noqa: N802
        """Draw the hover colour and a thin symbol."""
        painter = QPainter(self)
        color = QColor(theme.colors["text" if self.isActiveWindow() else "off"])
        if self.underMouse() and self.isEnabled():
            if self.kind == "close":
                painter.fillRect(self.rect(), QColor("#B3271E" if self.isDown() else "#C42B1C"))
                color = QColor("white")
            else:
                painter.fillRect(self.rect(), QColor(theme.colors["line" if self.isDown() else "subtle"]))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(color, 1.0))
        center = QPointF(self.width() // 2 + 0.5, self.height() // 2 + 0.5)
        box = QRectF(center.x() - 5, center.y() - 5, 10, 10)
        if self.kind == "minimize":
            painter.drawLine(QPointF(box.left(), center.y()), QPointF(box.right(), center.y()))
        elif self.kind == "close":
            painter.drawLine(box.topLeft(), box.bottomRight())
            painter.drawLine(box.topRight(), box.bottomLeft())
        elif self.window().isMaximized():
            painter.drawRoundedRect(QRectF(box.left(), box.top() + 2, 8, 8), 1.5, 1.5)
            painter.drawPolyline(
                [box.topLeft() + QPointF(2.5, 0), box.topRight() - QPointF(1, 0), box.topRight() + QPointF(0, 1)]
            )
            painter.drawLine(box.topRight() + QPointF(0, 1), box.topRight() + QPointF(0, 7.5))
        else:
            painter.drawRoundedRect(box, 1.5, 1.5)


class TitleBar(QWidget):
    """Icon, title and the caption buttons."""

    def __init__(self, window: QWidget, resizable: bool):
        super().__init__(window)
        height = 40 if resizable else 36
        self.setFixedHeight(height)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 0, 0)
        layout.setSpacing(0)
        picture = QLabel()
        picture.setPixmap(theme.app_icon().pixmap(16, 16))
        self.title = QLabel(window.windowTitle())
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setObjectName("caption")
        window.windowTitleChanged.connect(self.title.setText)
        layout.addWidget(picture)
        layout.addSpacing(12)
        layout.addWidget(self.title)
        layout.addStretch(1)
        self.buttons = []
        if resizable:
            self.buttons += [
                CaptionButton("minimize", tr("Свернуть"), window.showMinimized, height),
                CaptionButton("maximize", tr("Развернуть"), self.toggle_maximized, height),
            ]
        self.buttons.append(CaptionButton("close", tr("Закрыть"), window.close, height))
        for item in self.buttons:
            layout.addWidget(item)
        self._resizable = resizable

    def toggle_maximized(self) -> None:
        """Fill the screen or go back."""
        window = self.window()
        window.showNormal() if window.isMaximized() else window.showMaximized()

    def update_state(self) -> None:
        """Follow the activation and the size of the window."""
        for item in self.buttons:
            if item.kind == "maximize":
                item.setAccessibleName(tr("Восстановить") if self.window().isMaximized() else tr("Развернуть"))
                item.setToolTip(item.accessibleName())
            item.update()

    def is_empty_at(self, point: QPoint) -> bool:
        """Whether the window can be dragged by this point."""
        return self.rect().contains(point) and not isinstance(self.childAt(point), QAbstractButton)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        """Drag the window where the system does not do it itself."""
        if not WINDOWS and event.button() == Qt.MouseButton.LeftButton:
            self.window().windowHandle().startSystemMove()


class Framed:
    """Mix-in for a top-level widget: put our title bar into its native frame."""

    bar: TitleBar | None = None
    _resizable = True

    def make_frame(self, resizable: bool) -> TitleBar:
        """Create the title bar. The caller puts it at the top of its layout."""
        self._resizable = resizable
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        if WINDOWS:
            self._native_frame()
        self.bar = TitleBar(self, resizable)
        return self.bar

    def _native_frame(self) -> None:
        user, handle = ctypes.windll.user32, wintypes.HWND(int(self.winId()))
        user.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        user.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
        style = user.GetWindowLongPtrW(handle, -16) | _CAPTION_STYLE | (_RESIZABLE_STYLE if self._resizable else 0)
        user.SetWindowLongPtrW(handle, -16, style)
        dwm = ctypes.windll.dwmapi
        dwm.DwmExtendFrameIntoClientArea(handle, ctypes.byref((ctypes.c_int * 4)(-1, -1, -1, -1)))  # The shadow.
        dwm.DwmSetWindowAttribute(handle, 33, ctypes.byref(ctypes.c_int(2)), 4)  # Round corners, Windows 11 only.
        user.SetWindowPos(handle, None, 0, 0, 0, 0, 0x0037)  # Keep the place, read the new frame.

    def nativeEvent(self, _kind, message):  # noqa: N802
        """Give the area of the native title bar to our widget and tell Windows what each point means."""
        if not WINDOWS or self.bar is None:
            return False, 0
        event = wintypes.MSG.from_address(int(message))
        if event.message == _WM_NCCALCSIZE:
            if ctypes.windll.user32.IsZoomed(wintypes.HWND(event.hWnd)):
                self._fit_maximized(event)
            return True, 0
        if event.message == _WM_NCHITTEST:
            return True, self._point_kind(event)
        return False, 0

    @staticmethod
    def _fit_maximized(event) -> None:
        """A maximised window is larger than the screen by its frame; keep the contents inside."""
        user = ctypes.windll.user32
        dpi = user.GetDpiForWindow(wintypes.HWND(event.hWnd))
        padding = user.GetSystemMetricsForDpi(92, dpi)
        across, down = (user.GetSystemMetricsForDpi(i, dpi) + padding for i in (32, 33))
        area = wintypes.RECT.from_address(event.lParam)
        area.left, area.right = area.left + across, area.right - across
        area.top, area.bottom = area.top + down, area.bottom - down
        state = (ctypes.c_size_t * 8)(ctypes.sizeof(ctypes.c_size_t) * 6)
        if ctypes.windll.shell32.SHAppBarMessage(4, ctypes.byref(state)) & 1:
            area.bottom -= 2  # A taskbar that hides itself needs an edge to come back.

    def _point_kind(self, event) -> int:
        x, y = (ctypes.c_short(event.lParam >> shift & 0xFFFF).value for shift in (0, 16))
        area = wintypes.RECT()
        user, handle = ctypes.windll.user32, wintypes.HWND(event.hWnd)
        user.GetWindowRect(handle, ctypes.byref(area))
        ratio = self.devicePixelRatioF()
        if self._resizable and not user.IsZoomed(handle):
            edge = _BORDER * ratio
            touched = (x < area.left + edge, x >= area.right - edge, y < area.top + edge, y >= area.bottom - edge)
            if kind := _EDGES.get(tuple(map(int, touched))):
                return kind
        origin = wintypes.POINT(0, 0)
        user.ClientToScreen(handle, ctypes.byref(origin))
        point = QPoint(int((x - origin.x) / ratio), int((y - origin.y) / ratio))
        return _CAPTION if self.bar.is_empty_at(point) else _CLIENT

    def changeEvent(self, event) -> None:  # noqa: N802
        """Repaint the caption buttons."""
        super().changeEvent(event)
        if self.bar and event.type() in (QEvent.Type.WindowStateChange, QEvent.Type.ActivationChange):
            self.bar.update_state()


class Dialog(Framed, QDialog):
    """A dialog with our title bar. Its contents go into `self.body`."""

    def __init__(self, parent, title: str, resizable: bool = False):
        super().__init__(parent, windowTitle=title)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.make_frame(resizable))
        self.body = QVBoxLayout()
        self.body.setContentsMargins(24, 8, 24, 24)
        self.body.setSpacing(12)
        outer.addLayout(self.body, 1)

    def exec(self) -> int:
        """Show it and wait. Its parent would keep it until the end of the program, so it is deleted soon after."""
        result = super().exec()
        self.deleteLater()
        return result
