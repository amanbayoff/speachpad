"""Colours, style sheet and icons of the design."""

from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

LIGHT = {
    "bg": "#F3F5F8", "surface": "#FFFFFF", "surface2": "#F7F8FA", "text": "#20242B", "muted": "#737D8C",
    "line": "#E2E6EC", "accent": "#2878E8", "accent2": "#EAF2FF", "hover": "#1F68D0", "active": "#1557B5",
    "green": "#179B68", "red": "#D94A4A", "amber": "#C88720", "off": "#9CA4B0",
}  # fmt: skip
DARK = {
    "bg": "#171A20", "surface": "#22262E", "surface2": "#292E38", "text": "#EDF0F5", "muted": "#9CA6B5",
    "line": "#383F4B", "accent": "#69A5FF", "accent2": "#263B59", "hover": "#5593EE", "active": "#4381DC",
    "green": "#4BC392", "red": "#FF7777", "amber": "#E8B65C", "off": "#5B6473",
}  # fmt: skip
colors = dict(LIGHT)

_ICONS = {
    "home": "M3 10.5 12 3l9 7.5M5.5 9v11h13V9M10 20v-6h4v6",
    "tune": "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.5v5M9 14.5v5",
    "chip": "M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4",
    "command": "M4 5h16v11H11l-4 4v-4H4zM8 9h8M8 12h5",
    "clock": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M12 7v5l3.5 2",
    "file": "M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6",
    "swap": "M4 8h15l-4-4M20 16H5l4 4",
    "mic": "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3M9 21h6",
    "chart": "M4 20h16M7 17v-6M12 17V6M17 17v-9",
    "info": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M12 11v5M12 7.6v.2",
    "stop": "M7 7h10v10H7z",
    "edit": "M4 20l1-4L16 5l3 3L8 19zM14 7l3 3",
    "delete": "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13",
    "play": "M8 5l11 7-11 7z",
    "upload": "M12 16V5M7.5 9.5 12 5l4.5 4.5M4 19h16",
}


def icon_pixmap(name: str, color: str, size: int, filled: bool = False) -> QPixmap:
    """Draw an icon in one colour, sharp on every screen scale."""
    fill = color if filled else "none"
    svg = (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'><path d='{_ICONS[name]}' fill='{fill}' "
        f"stroke='{color}' stroke-width='1.7' stroke-linecap='round' stroke-linejoin='round'/></svg>"
    )
    ratio = QGuiApplication.instance().devicePixelRatio()
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, size * ratio, size * ratio))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def icon(name: str, color: str | None = None, size: int = 18, filled: bool = False) -> QIcon:
    """Return an icon in a theme colour."""
    return QIcon(icon_pixmap(name, color or colors["muted"], size, filled))


def app_icon(recording: bool = False) -> QIcon:
    """The logo: a white microphone on the accent colour, red while recording."""
    result = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(LIGHT["red"] if recording else LIGHT["accent"]))
        painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.24, size * 0.24)
        svg = (
            f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'><path d='{_ICONS['mic']}' fill='none' "
            "stroke='#fff' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/></svg>"
        )
        inner = size * 0.16
        QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(inner, inner, size - 2 * inner, size - 2 * inner))
        painter.end()
        result.addPixmap(pixmap)
    return result


def is_dark(theme: str) -> bool:
    """Resolve the `system` theme."""
    if theme == "system":
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    return theme == "dark"


def apply(app, theme: str) -> None:
    """Set the colours and the style sheet for the whole app."""
    dark = is_dark(theme)
    scheme = {"system": Qt.ColorScheme.Unknown, "dark": Qt.ColorScheme.Dark, "light": Qt.ColorScheme.Light}[theme]
    app.styleHints().setColorScheme(scheme)  # Also colours the native title bar.
    colors.update(DARK if dark else LIGHT)
    folder = (Path(__file__).parent / "icons").as_posix()
    chevron = f"{folder}/chevron-{'dark' if dark else 'light'}.svg"
    values = {**colors, "chevron": chevron, "check": f"{folder}/check.svg"}
    sheet = _SHEET
    for key in sorted(values, key=len, reverse=True):
        sheet = sheet.replace(f"@{key}", values[key])
    app.setStyleSheet(sheet)


_SHEET = """
* { font-family: "Segoe UI Variable Text", "Segoe UI", "Noto Sans", sans-serif; font-size: 13px; color: @text; }
QMainWindow, QDialog, #pages, #page { background: @bg; }
QToolTip { background: @surface; color: @text; border: 1px solid @line; padding: 4px; }
QLabel { background: transparent; }
#sidebar { background: @surface; border: none; border-right: 1px solid @line; }
#brand { font-size: 18px; font-weight: 700; }
#title { font-size: 23px; font-weight: 600; }
#cardTitle { font-size: 14px; font-weight: 600; }
#muted { color: @muted; font-size: 12px; }
#ok { color: @green; font-size: 12px; font-weight: 600; }
#error { color: @red; font-size: 12px; }
#big { font-size: 22px; font-weight: 600; }
#card { background: @surface; border: 1px solid @line; border-radius: 12px; }
#card[hover="true"]:hover { border-color: @accent; }
#line { background: @line; max-height: 1px; min-height: 1px; border: none; }
#pill { background: @surface2; color: @muted; border: 1px solid @line; border-radius: 11px; padding: 2px 10px;
        font-size: 12px; }
#pill[current="true"] { background: @accent2; color: @accent; border-color: @accent2; font-weight: 600; }
#pill[done="true"] { color: @green; border-color: @green; }
QPushButton { background: @surface; border: 1px solid @line; border-radius: 9px; min-height: 34px; padding: 0 14px; }
QPushButton:hover { background: @surface2; border-color: @accent; }
QPushButton:pressed { background: @accent2; }
QPushButton:focus { border: 2px solid @accent; padding: 0 13px; min-height: 32px; }
QPushButton:disabled { color: @off; background: @surface2; border-color: @line; }
QPushButton#primary { background: @accent; border-color: @accent; color: white; font-weight: 600; }
QPushButton#primary:hover { background: @hover; border-color: @hover; }
QPushButton#primary:pressed { background: @active; }
QPushButton#primary:disabled { background: @line; border-color: @line; color: @muted; }
QPushButton#nav { background: transparent; border: none; border-radius: 8px; text-align: left; padding: 0 12px;
                  min-height: 38px; color: @muted; }
QPushButton#nav:hover { background: @surface2; }
QPushButton#nav:focus { background: @surface2; }
QPushButton#nav:checked { background: @accent2; color: @accent; font-weight: 600; }
QPushButton#chip { border-radius: 14px; min-height: 28px; padding: 0 14px; color: @muted; }
QPushButton#chip:checked { background: @accent2; color: @accent; border-color: @accent; font-weight: 600; }
QToolButton { background: transparent; border: none; border-radius: 6px; padding: 5px; }
QToolButton:hover { background: @accent2; }
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox { background: @surface; border: 1px solid @line; border-radius: 7px;
    padding: 6px 9px; selection-background-color: @accent; selection-color: white; }
QLineEdit { min-height: 22px; }
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus { border: 2px solid @accent; padding: 5px 8px; }
QLineEdit[error="true"] { border: 1px solid @red; }
QTextEdit#plain { border: none; padding: 0; background: transparent; font-size: 14px; }
QComboBox { background: @surface; border: 1px solid @line; border-radius: 7px; padding: 0 10px; min-height: 32px; }
QComboBox:hover { border-color: @accent; }
QComboBox:focus { border: 2px solid @accent; padding: 0 9px; min-height: 30px; }
QComboBox::drop-down { border: none; width: 26px; }
QComboBox::down-arrow { image: url(@chevron); width: 12px; height: 12px; }
QComboBox:disabled { color: @off; }
QComboBox QAbstractItemView { background: @surface; border: 1px solid @line; outline: none; padding: 4px;
    selection-background-color: @accent2; selection-color: @accent; }
QCheckBox { spacing: 9px; min-height: 28px; background: transparent; }
QCheckBox::indicator { width: 17px; height: 17px; border: 1px solid @off; border-radius: 5px; background: @surface; }
QCheckBox::indicator:hover { border-color: @accent; }
QCheckBox::indicator:checked { background: @accent; border-color: @accent; image: url(@check); }
QCheckBox:focus { color: @accent; }
QScrollArea, #scrollBody { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: @line; border-radius: 3px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: @off; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QProgressBar { background: @line; border: none; border-radius: 3px; min-height: 7px; max-height: 7px; }
QProgressBar::chunk { background: @accent; border-radius: 3px; }
QProgressBar[state="ok"]::chunk { background: @green; }
QProgressBar[state="high"]::chunk { background: @red; }
QProgressBar#level { min-height: 12px; max-height: 12px; border-radius: 6px; }
QProgressBar#level::chunk { border-radius: 6px; }
QSlider::groove:horizontal { height: 5px; background: @line; border-radius: 2px; }
QSlider::sub-page:horizontal { background: @accent; border-radius: 2px; }
QSlider::sub-page:horizontal:disabled { background: @off; }
QSlider::handle:horizontal { width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; background: @accent; }
QSlider::handle:horizontal:disabled { background: @off; }
QTableWidget { background: @surface; border: 1px solid @line; border-radius: 9px; gridline-color: transparent;
    outline: none; }
QTableWidget::item { padding: 0 10px; border-bottom: 1px solid @line; }
QTableWidget::item:hover { background: @surface2; }
QTableWidget::item:selected { background: @accent2; color: @text; }
QTableWidget:disabled { color: @off; }
QHeaderView { background: transparent; border: none; }
QHeaderView::section { background: @surface2; color: @muted; border: none; border-bottom: 1px solid @line;
    padding: 8px 10px; font-weight: 600; font-size: 12px; }
#drop { background: @accent2; border: 2px dashed @accent; border-radius: 12px; }
#drop[over="true"] { border-style: solid; }
#floating { background: @surface; border: 1px solid @line; border-radius: 12px; }
QPushButton#floatStop { background: @accent; border: none; border-radius: 8px; min-height: 28px; max-height: 28px;
    min-width: 34px; max-width: 34px; padding: 0; }
QPushButton#floatStop:hover { background: @hover; }
QMenu { background: @surface; border: 1px solid @line; padding: 5px; }
QMenu::item { padding: 7px 26px 7px 12px; border-radius: 4px; }
QMenu::item:selected { background: @accent2; }
QMenu::item:disabled { color: @off; }
"""
