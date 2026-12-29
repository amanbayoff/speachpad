"""Colours, style sheet and icons of the design."""

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

# Neutral greys and one blue, like the Fluent design of Windows 11. `on` is the text on the accent colour.
LIGHT = {
    "bg": "#F3F3F3", "layer": "#F9F9F9", "surface": "#FFFFFF", "surface2": "#F6F6F6", "subtle": "#E9E9E9",
    "text": "#1B1B1B", "muted": "#5F5F5F", "line": "#E5E5E5", "edge": "#CFCFCF", "accent": "#0F6CBD",
    "accent2": "#E6F0FA", "hover": "#2B7CC4", "active": "#115EA3", "on": "#FFFFFF",
    "green": "#0F7B0F", "red": "#C42B1C", "amber": "#9D5D00", "off": "#8A8A8A", "violet": "#7A45C9",
}  # fmt: skip
DARK = {
    "bg": "#202020", "layer": "#272727", "surface": "#2D2D2D", "surface2": "#343434", "subtle": "#333333",
    "text": "#F5F5F5", "muted": "#B4B4B4", "line": "#3D3D3D", "edge": "#4A4A4A", "accent": "#60CDFF",
    "accent2": "#1D3C4C", "hover": "#58BCEA", "active": "#4FA9D3", "on": "#00243B",
    "green": "#6CCB5F", "red": "#FF99A4", "amber": "#FCE100", "off": "#7D7D7D", "violet": "#C5A6FF",
}  # fmt: skip
LOGO = {False: "#2878E8", True: "#D94A4A"}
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
    "settings": "M10.2 5.6L10.5 3.0L13.5 3.0L13.8 5.6L15.3 6.3L17.3 4.6L19.4 6.7L17.7 8.7L18.4 10.2L21.0 10.5"
    "L21.0 13.5L18.4 13.8L17.7 15.3L19.4 17.3L17.3 19.4L15.3 17.7L13.8 18.4L13.5 21.0L10.5 21.0L10.2 18.4"
    "L8.7 17.7L6.7 19.4L4.6 17.3L6.3 15.3L5.6 13.8L3.0 13.5L3.0 10.5L5.6 10.2L6.3 8.7L4.6 6.7L6.7 4.6L8.7 6.3z"
    "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6",
    "keyboard": "M3 6h18v12H3zM7 10h.1M11 10h.1M15 10h.1M8 14h8",
    "pen": "M4 20l1-4L16 5l3 3L8 19zM13 20h7",
    "list": "M4 6h.1M4 12h.1M4 18h.1M8 6h12M8 12h12M8 18h8",
    "wave": "M3 11v2M7 8v8M11 4v16M15 8v8M19 10v4",
    "apps": "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
    "spark": "M11 4l1.8 5.2L18 11l-5.2 1.8L11 18l-1.8-5.2L4 11l5.2-1.8zM18 16v4M16 18h4",
    "globe": "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18M3 12h18M12 3c5 5 5 13 0 18M12 3c-5 5-5 13 0 18",
    "storage": "M5 6c0-4 14-4 14 0v12c0 4-14 4-14 0zM5 6c0 4 14 4 14 0M5 12c0 4 14 4 14 0",
    "look": "M4 5h16v11H4zM9 20h6M12 16v4",
    "again": "M19 12a7 7 0 1 1-2-5l2 2M19 4v5h-5",
    "book": "M5 4h11a2 2 0 0 1 2 2v14H7a2 2 0 0 1-2-2zM5 18a2 2 0 0 1 2-2h11M9 8h5",
    "cancel": "M7 7l10 10M17 7 7 17",
    "down": "M6 9l6 6 6-6",
    "up": "M6 15l6-6 6 6",
    "stop": "M7 7h10v10H7z",
    "edit": "M4 20l1-4L16 5l3 3L8 19zM14 7l3 3",
    "delete": "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13",
    "play": "M8 5l11 7-11 7z",
    "case": "M3 18 7.5 6 12 18M4.5 14h6M20.5 11v7M20.5 14.5a3 3 0 1 0-6 0 3 3 0 0 0 6 0",
    "window": "M3 5h18v14H3zM3 9h18M6 7h.1M8.5 7h.1",
    "check": "M5 12.5l4.5 4.5L19 7.5",
    "undo": "M9 5 4 10l5 5M4 10h10a5 5 0 0 1 0 10h-3",
    "plug": "M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4",
    "right": "M9 6l6 6-6 6",
    "left": "M15 6l-6 6 6 6",
    "search": "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13M15.5 15.5 20 20",
    "upload": "M12 16V5M7.5 9.5 12 5l4.5 4.5M4 19h16",
}


def icon_pixmap(name: str, color: str, size: int, filled: bool = False) -> QPixmap:
    """Return an icon in one colour, sharp on every screen scale."""
    return _draw_icon(name, color, size, filled, QGuiApplication.instance().devicePixelRatio())


@lru_cache(maxsize=256)
def _draw_icon(name: str, color: str, size: int, filled: bool, ratio: float) -> QPixmap:
    fill = color if filled else "none"
    svg = (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'><path d='{_ICONS[name]}' fill='{fill}' "
        f"stroke='{color}' stroke-width='1.7' stroke-linecap='round' stroke-linejoin='round'/></svg>"
    )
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
        painter.setBrush(QColor(LOGO[recording]))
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
    app.styleHints().setColorScheme(scheme)  # Also colours native dialogs.
    colors.update(DARK if dark else LIGHT)
    folder = (Path(__file__).parent / "icons").as_posix()
    chevron = f"{folder}/chevron-{'dark' if dark else 'light'}.svg"
    values = {**colors, "chevron": chevron, "check": f"{folder}/check{'-dark' if dark else ''}.svg"}
    sheet = _SHEET
    for key in sorted(values, key=len, reverse=True):
        sheet = sheet.replace(f"@{key}", values[key])
    app.setStyleSheet(sheet)


_SHEET = """
* { font-family: "Segoe UI Variable Text", "Segoe UI", "Noto Sans", sans-serif; font-size: 14px; color: @text; }
QMainWindow, QDialog { background: @bg; }
#pages { background: @layer; border: none; border-top: 1px solid @line; border-left: 1px solid @line;
    border-top-left-radius: 8px; }
#page { background: transparent; }
QToolTip { background: @surface; color: @text; border: 1px solid @line; padding: 5px 7px; font-size: 12px; }
QLabel { background: transparent; }
#sidebar { background: transparent; border: none; }
#caption { font-size: 12px; }
#title { font-size: 26px; font-weight: 600; }
#subtitle { font-size: 19px; font-weight: 600; }
#crumb { font-size: 26px; color: @muted; }
#group { font-weight: 600; padding-top: 6px; }
#cardTitle { font-weight: 600; }
#muted { color: @muted; font-size: 12px; }
#ok { color: @green; font-size: 12px; font-weight: 600; }
#error { color: @red; font-size: 12px; }
#big { font-size: 24px; font-weight: 600; }
#card { background: @surface; border: 1px solid @line; border-radius: 8px; }
#card[hover="true"]:hover { background: @surface2; }
#line { background: @line; max-height: 1px; min-height: 1px; border: none; }
#pill { background: @surface2; color: @muted; border: 1px solid @line; border-radius: 10px; padding: 0 10px;
        min-height: 20px; max-height: 20px; font-size: 12px; }
#pill[current="true"] { background: @accent; color: @on; border-color: @accent; font-weight: 600; }
#pill[done="true"] { color: @green; border-color: @green; }
QPushButton { outline: none; background: @surface; border: 1px solid @line; border-bottom-color: @edge; border-radius: 4px;
    min-height: 30px; padding: 0 12px; }
QPushButton:hover { background: @surface2; }
QPushButton:pressed { background: @surface2; color: @muted; border-bottom-color: @line; }
QPushButton[ring="true"] { border: 2px solid @text; padding: 0 11px; min-height: 28px; }
QPushButton:disabled { color: @off; background: @surface2; border-color: @line; }
QPushButton::menu-indicator { image: none; width: 0; }
QPushButton#primary { background: @accent; border-color: @accent; color: @on; }
QPushButton#primary:hover { background: @hover; border-color: @hover; }
QPushButton#primary:pressed { background: @active; border-color: @active; }
QPushButton#primary[ring="true"] { border-color: @text; }
QPushButton#primary:disabled { background: @edge; border-color: @edge; color: @surface; }
QPushButton#danger { color: @red; }
QPushButton#danger:disabled { color: @off; }
QPushButton#nav { background: transparent; border: none; border-radius: 4px; text-align: left; padding: 0 12px;
    min-height: 36px; }
QPushButton#nav[child="true"] { padding-left: 36px; min-height: 32px; }
QPushButton#nav:hover, QPushButton#nav:checked { background: @subtle; }
QPushButton#nav[ring="true"] { border: 2px solid @text; padding: 0 10px; min-height: 32px; }
QPushButton#nav:checked { font-weight: 600; }
QPushButton#chip { border-radius: 14px; min-height: 28px; padding: 0 14px; }
QPushButton#chip:checked { background: @accent; color: @on; border-color: @accent; }
QPushButton#chip:checked:disabled { background: @edge; color: @surface; border-color: @edge; }
QToolButton { background: transparent; border: none; border-radius: 4px; padding: 5px; }
QToolButton:hover { background: @subtle; }
QLineEdit, QTextEdit, QPlainTextEdit { background: @surface; border: 1px solid @line; border-bottom-color: @off;
    border-radius: 4px; padding: 5px 10px; selection-background-color: @accent; selection-color: @on; }
QLineEdit { min-height: 20px; }
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus { border-bottom: 2px solid @accent; padding-bottom: 4px; }
QLineEdit[error="true"] { border: 1px solid @red; }
QTextEdit#plain { border: none; padding: 0; background: transparent; font-size: 15px; }
QComboBox { background: @surface; border: 1px solid @line; border-bottom-color: @edge; border-radius: 4px;
    padding: 0 11px; min-height: 30px; }
QComboBox:hover { background: @surface2; }
QComboBox:focus { border-color: @accent; }
QComboBox::drop-down { border: none; width: 28px; }
QComboBox::down-arrow { image: url(@chevron); width: 12px; height: 12px; }
QComboBox:disabled { color: @off; }
QComboBox QAbstractItemView { background: @surface; border: 1px solid @line; outline: none; padding: 4px;
    selection-background-color: @subtle; selection-color: @text; }
QComboBox QAbstractItemView::item { min-height: 30px; padding-left: 8px; border-radius: 4px; }
QCheckBox { spacing: 9px; min-height: 30px; background: transparent; }
QCheckBox::indicator { width: 18px; height: 18px; border: 1px solid @off; border-radius: 4px; background: @surface2; }
QCheckBox::indicator:hover { background: @subtle; }
QCheckBox::indicator:checked { background: @accent; border-color: @accent; image: url(@check); }
QCheckBox:focus { color: @accent; }
QScrollArea, #scrollBody { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: @edge; border-radius: 3px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: @off; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QProgressBar { background: @line; border: none; border-radius: 2px; min-height: 4px; max-height: 4px; }
QProgressBar::chunk { background: @accent; border-radius: 2px; }
QProgressBar[state="ok"]::chunk { background: @accent; }
QProgressBar[state="high"]::chunk { background: @red; }
QProgressBar#level { min-height: 8px; max-height: 8px; border-radius: 4px; }
QProgressBar#level::chunk { border-radius: 4px; }
QSlider { min-height: 24px; }
QSlider::groove:horizontal { height: 4px; background: @off; border-radius: 2px; }
QSlider::sub-page:horizontal { background: @accent; border-radius: 2px; }
QSlider::sub-page:horizontal:disabled { background: @off; }
QSlider::handle:horizontal { width: 10px; height: 10px; margin: -8px 0; border-radius: 10px; background: @accent;
    border: 5px solid @surface2; }
QSlider::handle:horizontal:disabled { background: @off; }
QListWidget { background: @surface; border: 1px solid @line; border-radius: 4px; outline: none; padding: 4px; }
QListWidget::item { min-height: 30px; padding-left: 8px; border-radius: 4px; }
QListWidget::item:hover { background: @surface2; }
QListWidget::item:selected { background: @subtle; color: @text; }
QDateEdit { background: @surface; border: 1px solid @line; border-bottom-color: @edge; border-radius: 4px;
    padding: 0 8px; min-height: 30px; min-width: 110px; }
QDateEdit::drop-down { border: none; width: 24px; }
QDateEdit::down-arrow { image: url(@chevron); width: 12px; height: 12px; }
QCalendarWidget QWidget { background: @surface; alternate-background-color: @surface2; }
QCalendarWidget QAbstractItemView { selection-background-color: @accent; selection-color: @on; }
QCalendarWidget QAbstractItemView:disabled { color: @off; }
QTableWidget { background: @surface; border: 1px solid @line; border-radius: 4px; gridline-color: transparent;
    outline: none; }
QTableWidget::item { padding: 0 10px; border-bottom: 1px solid @line; }
QTableWidget::item:hover { background: @surface2; }
QTableWidget::item:selected { background: @subtle; color: @text; }
QTableWidget:disabled { color: @off; }
QHeaderView { background: transparent; border: none; }
QHeaderView::section { background: @surface2; color: @muted; border: none; border-bottom: 1px solid @line;
    padding: 8px 10px; font-weight: 600; font-size: 12px; }
#drop { background: @surface; border: 1px dashed @off; border-radius: 8px; }
#drop[over="true"] { background: @accent2; border: 2px solid @accent; }
#preview { font-size: 14px; }
#palette { background: @bg; border: 1px solid @edge; border-radius: 10px; }
#paletteSearch { font-size: 16px; min-height: 28px; }
#palettePart { background: @surface; border: 1px solid @line; border-radius: 8px; }
#palettePart QListWidget { background: transparent; border: none; padding: 0; }
#offlineTitle { font-weight: 600; color: @green; }
QPushButton#offlineTab, QPushButton#onlineTab { font-weight: 600; padding: 6px 16px; }
QPushButton#offlineTab:checked { color: @green; border: 2px solid @green; }
QPushButton#onlineTab:checked { color: @violet; border: 2px solid @violet; }
#onlineTitle { font-weight: 600; color: @violet; }
#floating { background: @surface; border: 1px solid @edge; border-radius: 8px; }
QPushButton#floatStop, QPushButton#floatCancel { border: none; border-radius: 15px; min-height: 30px; max-height: 30px;
    min-width: 36px; max-width: 36px; padding: 0; }
QPushButton#floatStop { background: @accent; }
QPushButton#floatStop:hover { background: @hover; }
QPushButton#floatCancel { background: transparent; }
QPushButton#floatCancel:hover { background: @subtle; }
QMenu { background: @surface; border: 1px solid @edge; padding: 4px; }
QMenu::item { padding: 7px 26px 7px 12px; border-radius: 4px; }
QMenu::item:selected { background: @subtle; }
QMenu::item:disabled { color: @off; }
QMenu::separator { height: 1px; background: @line; margin: 4px 0; }
"""
