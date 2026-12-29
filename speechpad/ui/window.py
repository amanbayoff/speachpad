"""The main window, the first-start wizard, the messages above all windows and the tray."""

import logging
import sys

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from speechpad import APP_NAME, packs
from speechpad.i18n import UI_LANGUAGES, tr
from speechpad.ui import own_text, theme
from speechpad.ui.ai_page import AiPage
from speechpad.ui.answer import AnswerWindow, TextWindow
from speechpad.ui.dialogs import NewsDialog, UpdateDialog, teach_new
from speechpad.ui.files_page import FilesPage
from speechpad.ui.frame import Dialog, Framed
from speechpad.ui.glass import Glass, Roll
from speechpad.ui.list_pages import CommandsPage, LanguagesPage, ProfilesPage
from speechpad.ui.menu_page import MenuPage
from speechpad.ui.pages import ConverterPage, HistoryPage, HomePage, StatsPage
from speechpad.ui.palette import Palette
from speechpad.ui.settings_pages import (
    HOTKEY_MODES,
    AboutPage,
    DictationPage,
    HotkeysPage,
    LookPage,
    MicrophonePage,
    MicrophoneTest,
    ModelsPage,
    StoragePage,
    WakePage,
    hotkey_field,
    model_rows,
)
from speechpad.ui.widgets import Button, Card, Choice, NavButton, button, label, paint, restyle, row, write
from speechpad.win import tray
from speechpad.win.autostart import IN_TRAY

log = logging.getLogger(__name__)

MAIN = [
    ("home", "Главная", "home", HomePage),
    ("history", "История", "clock", HistoryPage),
    ("files", "Файлы", "file", FilesPage),
    ("converter", "Конвертер", "swap", ConverterPage),
    ("stats", "Статистика", "chart", StatsPage),
]
SETTINGS = [
    ("dictation", "Диктовка", "pen", DictationPage),
    ("hotkeys", "Горячие клавиши", "keyboard", HotkeysPage),
    ("menu", "Меню", "apps", MenuPage),
    ("languages", "Языки и текст", "globe", LanguagesPage),
    ("commands", "Команды и словарь", "command", CommandsPage),
    ("profiles", "Профили программ", "window", ProfilesPage),
    ("microphone", "Микрофон и звук", "mic", MicrophonePage),
    ("wake", "Слово пробуждения", "wave", WakePage),
    ("models", "Модели и память", "chip", ModelsPage),
    ("ai", "ИИ", "spark", AiPage),
    ("storage", "Хранение данных", "storage", StoragePage),
    ("look", "Вид и запуск", "look", LookPage),
    ("about", "О программе", "info", AboutPage),
]
PAGES = MAIN + SETTINGS
KEYS = [key for key, *_ in PAGES]


class MainWindow(Framed, QMainWindow):
    """Side bar and pages. A page is created when it is opened for the first time."""

    def __init__(self, app, tray):
        super().__init__()
        self.app, self.tray = app, tray
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(940, 570)
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(min(1180, area.width() - 40), min(780, area.height() - 40))
        whole = QWidget()
        rows = QVBoxLayout(whole)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        rows.addWidget(self.make_frame(resizable=True))
        layout = QHBoxLayout()
        layout.setSpacing(0)
        rows.addLayout(layout, 1)
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(278)
        around = QVBoxLayout(side)
        around.setContentsMargins(0, 0, 0, 0)
        self.menu = QScrollArea(widgetResizable=True)  # A low window shows a part of the entries.
        self.menu.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.menu.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        entries = QWidget()
        entries.setObjectName("scrollBody")
        self.menu.setWidget(entries)
        around.addWidget(self.menu)
        menu = QVBoxLayout(entries)
        menu.setContentsMargins(8, 4, 8, 10)
        menu.setSpacing(2)
        self.stack = QStackedWidget()
        self.stack.setObjectName("pages")
        self.group = QButtonGroup(self)
        self.pages: list = [None] * len(PAGES)
        self.children_box = QWidget()
        children = QVBoxLayout(self.children_box)
        children.setContentsMargins(0, 0, 0, 0)
        children.setSpacing(2)
        self.settings_button = Button(tr("  Настройки"))
        self.settings_button.setObjectName("nav")
        self.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_button.clicked.connect(self._open_settings)
        for index, (_, title, picture, _) in enumerate(PAGES):
            child = index >= len(MAIN)
            item = NavButton(tr(title), picture, child)
            self.group.addButton(item, index)
            (children if child else menu).addWidget(item)
            self.stack.addWidget(QWidget())
        line = QFrame()
        line.setObjectName("line")
        menu.addSpacing(4)
        menu.addWidget(line)
        menu.addSpacing(4)
        menu.addWidget(self.settings_button)
        menu.addWidget(self.children_box)
        menu.addStretch(1)
        # `toggled`, not `clicked`: screen readers only toggle the button.
        self.group.idToggled.connect(lambda index, on: on and self._show_page(index))
        layout.addWidget(side)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(whole)
        self.current = -1
        self._last_settings = len(MAIN)
        self.open("home")

    def paint_icons(self) -> None:
        """Draw the menu icons in the colours of the theme."""
        for item in self.group.buttons():
            item.paint_icon()
        self.settings_button.setIcon(theme.icon("settings", theme.colors["text"]))
        self.settings_button.setIconSize(self.group.button(0).iconSize())

    def page(self, key: str):
        """Return a page, creating it when needed."""
        index = KEYS.index(key)
        if self.pages[index] is None:
            kind = PAGES[index][3]
            page = kind(self.app, self.show_news) if kind is AboutPage else kind(self.app)
            self.pages[index] = page
            placeholder = self.stack.widget(index)
            self.stack.removeWidget(placeholder)
            placeholder.deleteLater()
            self.stack.insertWidget(index, page)
        return self.pages[index]

    def open(self, key: str) -> None:
        """Show a page by its key. `smart` is the part of the AI page that works without internet."""
        if key in ("smart", "ai"):
            self.page("ai").choose("offline" if key == "smart" else "online")
        self._show_page(KEYS.index("ai" if key == "smart" else key))

    def _open_settings(self) -> None:
        if self.current < len(MAIN):
            self._show_page(self._last_settings)

    def _show_page(self, index: int) -> None:
        if index == self.current:
            return
        page = self.page(KEYS[index])
        previous, self.current = self.current, index
        inside = index >= len(MAIN)
        if inside:
            self._last_settings = index
        self.children_box.setVisible(inside)
        self.stack.setCurrentIndex(index)
        self.group.button(index).setChecked(True)
        QTimer.singleShot(0, self._reveal)
        self.paint_icons()
        if previous >= 0:
            self.pages[previous].hidden()
        if self.isVisible():
            page.shown()

    def _reveal(self) -> None:
        """Scroll the menu so that the chosen entry is visible."""
        self.menu.ensureWidgetVisible(self.group.button(self.current), 0, 12)

    def show_front(self) -> None:
        """Show the window above the others."""
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def rebuild(self) -> None:
        """Redraw icons after the theme changed; the style sheet does the rest."""
        self.paint_icons()
        page = self.pages[self.current]
        page.refresh()
        if isinstance(page, HistoryPage):
            page.reload()

    def show_news(self, notes: dict[str, list[str]]) -> None:
        """Show what changed."""
        NewsDialog(self, notes).exec()

    def showEvent(self, event) -> None:  # noqa: N802
        """Wake the page up."""
        super().showEvent(event)
        self.pages[self.current].shown()

    def hideEvent(self, event) -> None:  # noqa: N802
        """Let the page stop its timers."""
        super().hideEvent(event)
        self.pages[self.current].hidden()
        self.app.used()

    def closeEvent(self, event) -> None:  # noqa: N802
        """Go to the tray or quit."""
        if self.app.settings["close_to_tray"] and self.tray.isVisible():
            event.ignore()
            self.hide()
            self.tray.first_hide()
        else:
            event.accept()
            QGuiApplication.exit(0)


class Wizard(Dialog):
    """First start: the model, the microphone, the hotkey, a test."""

    STEPS = ("Модель", "Микрофон", "Клавиша", "Пробная запись")

    def __init__(self, app, parent=None):
        super().__init__(parent, tr("{app_name} — первый запуск", app_name=APP_NAME))
        self.app = app
        self.setFixedSize(700, 580)
        layout = self.body
        layout.setSpacing(14)
        self.pills = [label(f"{i}  {tr(name)}", "pill") for i, name in enumerate(self.STEPS, 1)]
        layout.addLayout(row(None, *self.pills, None))
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.again = False  # The language was changed: the interface shows a new wizard.
        self.language = Choice(list(UI_LANGUAGES.items()), app.settings["ui_language"], self._language, width=130)
        self.language.setAccessibleName(tr("Язык интерфейса"))
        self.count = label("", "muted")
        self.back = button(tr("Назад"), lambda: self._go(self.stack.currentIndex() - 1))
        self.skip = button(tr("Пропустить"), self._next)
        self.next = button(tr("Далее  →"), self._next, primary=True)
        layout.addLayout(row(self.language, self.back, self.skip, None, self.count, None, self.next))

        ready = app.engine.model_ready  # An offline setup brings the model with it.
        model = self._step(
            tr("Модель уже установлена") if ready else tr("Загрузите модель"),
            tr("Она распознаёт речь прямо на этом компьютере. ")
            + (tr("Интернет не нужен.") if ready else tr("Интернет нужен только сейчас.")),
        )
        self.models = model_rows(app)
        for item in self.models:
            card = Card()
            card.add(item)
            model.addWidget(card)
        if len(self.models) > 1:
            choice = tr("Достаточно одной модели. Другую можно загрузить и выбрать позже в настройках.")
            model.addWidget(label(choice, "muted", wrap=True))
        model.addStretch(1)
        microphone = self._step(
            tr("Выберите микрофон"), tr("Это устройство будет использоваться для распознавания речи.")
        )
        self.microphone = MicrophoneTest(app, record=False)
        microphone.addWidget(self.microphone)
        microphone.addStretch(1)
        key = self._step(tr("Назначьте клавишу"), tr("Она включает запись в любой программе."))
        self.key_error = label("", "error", wrap=True)
        self.key_error.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.key = hotkey_field(app, self.key_error)
        key.addWidget(self.key, 0, Qt.AlignmentFlag.AlignHCenter)
        key.addWidget(label(tr("Щёлкните по полю и нажмите нужные клавиши"), "muted"), 0, Qt.AlignmentFlag.AlignHCenter)
        key.addWidget(self.key_error)
        self.mode = Choice(
            [(key, tr(title)) for key, title in HOTKEY_MODES],
            app.settings["hotkey_mode"],
            lambda value: app.change(hotkey_mode=value),
            width=280,
        )
        self.mode.setAccessibleName(tr("Способ записи"))
        key.addWidget(self.mode, 0, Qt.AlignmentFlag.AlignHCenter)
        key.addWidget(label(tr("Во время записи Esc отменяет её"), "muted"), 0, Qt.AlignmentFlag.AlignHCenter)
        key.addStretch(1)
        test = self._step(tr("Попробуйте"), tr("Скажите что-нибудь на узбекском, казахском или русском."))
        self.test = MicrophoneTest(app, choose=False)
        test.addWidget(self.test)
        test.addStretch(1)
        app.installer.finished.connect(self._model_arrived)
        self._go(0)
        (self.next if ready else self.models[0].load).setFocus()

    def _language(self, code: str) -> None:
        if code != self.app.settings["ui_language"]:
            self.again = True
            self.app.change(ui_language=code)
            self.reject()

    def _step(self, title: str, text: str) -> QVBoxLayout:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 6, 20, 0)
        for widget in (label(title, "title"), label(text, "muted", wrap=True)):
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(widget)
        layout.addSpacing(12)
        self.stack.addWidget(page)
        return layout

    def _go(self, index: int) -> None:
        self.test.hide_test()
        self.stack.setCurrentIndex(index)
        for number, pill in enumerate(self.pills):
            restyle(pill, current=number == index, done=number < index)
        self.count.setText(tr("Шаг {value} из {len}", value=index + 1, len=len(self.STEPS)))
        if index in (1, 3):
            (self.microphone if index == 1 else self.test).fill()
        if index == 3:
            self.app.load_model()
        self._buttons()

    def _model_arrived(self, _key: str) -> None:
        if self.isVisible() and self.stack.currentIndex() == 3:
            self.app.load_model()
            self.test.fill()
        self._buttons()

    def _buttons(self) -> None:
        index = self.stack.currentIndex()
        ready = self.app.engine.model_ready
        self.back.setVisible(index > 0)
        self.language.setVisible(index == 0 and self.app.installer.current is None)
        self.skip.setVisible(index == 0 and not ready)
        self.next.setEnabled(index > 0 or ready)
        self.next.setText(tr("Готово") if index == len(self.STEPS) - 1 else tr("Далее  →"))

    def _next(self) -> None:
        index = self.stack.currentIndex() + 1
        if index == len(self.STEPS):
            self.accept()
        else:
            self._go(index)

    def done(self, result: int) -> None:
        """Remember that the wizard was seen, also when it was closed."""
        self.test.hide_test()
        if not self.again:
            self.app.change(wizard_done=True)
        super().done(result)


class Overlay(QWidget):
    """A small panel above all windows, in the middle of the lower edge. It never takes the keyboard focus."""

    MARGIN = 28
    PANEL, NAME = QFrame, "floating"

    def __init__(self, title: str):
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        panel = self.PANEL()
        panel.setObjectName(self.NAME)
        outer.addWidget(panel)
        self.line = QHBoxLayout(panel)

    def place(self, above: int = 0) -> None:
        """Move to the middle of the screen where the person works, `above` pixels higher than usual."""
        area = (QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()).availableGeometry()
        left = area.left() + (area.width() - self.width()) // 2
        self.move(left, area.bottom() + 1 - self.height() - self.MARGIN - above)


class Toast(Overlay):
    """A short message for some seconds. A click closes it."""

    def __init__(self, floating: QWidget):
        super().__init__(tr("SpeechPad: сообщение"))
        self._floating = floating
        self._above = 0
        self._action = None
        self.mark = label("●")
        self.text = label("", wrap=True)
        self.line.setContentsMargins(16, 12, 18, 12)
        self.line.setSpacing(10)
        self.line.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)
        self.line.addWidget(self.text, 1)
        self.timer = QTimer(self, singleShot=True, timeout=self.hide)

    def show_text(self, text: str, kind: str = "info", action=None) -> None:
        """Show a message; `action` runs when it is clicked."""
        self._action = action
        color = {"error": "red", "warning": "amber"}.get(kind, "accent")
        self.mark.setStyleSheet(f"color: {theme.colors[color]};")
        self.text.setText(text)
        self.text.ensurePolished()
        width = min(420, max(self.text.fontMetrics().horizontalAdvance(part) for part in text.split("\n")) + 4)
        self.text.setFixedSize(width, self.text.heightForWidth(width))
        self.line.activate()  # Else the panel keeps the width of the message before.
        self.layout().activate()
        self.resize(self.layout().sizeHint())
        self._settle()
        self.show()
        self.raise_()
        self.timer.start(4000 if kind == "info" and not action else 8000)

    def _settle(self) -> None:
        # The indicator has the same place, unless the person moved it away.
        self._above = self._room()
        self.place(self._above)

    def _room(self) -> int:
        return self._floating.height() + 10 if self._floating.isVisible() and not self._floating.moved else 0

    def make_room(self) -> None:
        """Move up when a recording starts, or its text appears, while the message is still there."""
        if self.isVisible() and self._above < self._room():
            self._settle()

    def mousePressEvent(self, _event) -> None:  # noqa: N802
        """Close, and do what the message offers."""
        self.hide()
        if self._action:
            self._action()


class Floating(Overlay):
    """The indicator of a recording. It grows when there is a text to show while the person speaks."""

    SMALL, LARGE, LINES = (290, 52), 480, 2
    PANEL, NAME = Glass, "glass"

    def __init__(self, app):
        super().__init__(tr("SpeechPad: запись"))
        self.app = app
        self.setFixedSize(*self.SMALL)
        self.line.setContentsMargins(16, 0, 10, 0)
        self.line.setSpacing(0)
        column = QVBoxLayout()
        column.setSpacing(0)
        self.line.addLayout(column)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        column.addLayout(controls)
        self.dot, self.text, self.time = label("●"), label("", "cardTitle"), label("", "muted")
        self.stop = self._tool("floatStop", "stop", tr("Остановить запись"), app.stop_recording)
        self.cancel = self._tool("floatCancel", "cancel", tr("Отменить"), app.escape)
        for widget in (self.dot, self.text, self.time):
            controls.addWidget(widget)
        controls.addStretch(1)
        controls.addWidget(self.stop)
        controls.addWidget(self.cancel)
        self.preview = Roll(self.LINES)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.preview.hide()
        column.addWidget(self.preview)
        self._drag: QPoint | None = None
        self.moved = False
        self.paint_icons()
        app.status_changed.connect(self.refresh)
        app.settings_changed.connect(self.refresh)
        app.recording_tick.connect(self._tick)

    @staticmethod
    def _tool(name: str, picture: str, title: str, action) -> QPushButton:
        result = button("", action)
        result.setObjectName(name)
        result.setProperty("picture", picture)
        result.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        result.setAccessibleName(title)
        result.setToolTip(title)
        return result

    def paint_icons(self) -> None:
        """Draw the icons in the colours of the theme."""
        self.stop.setIcon(theme.icon("stop", theme.colors["on"], 16, filled=True))
        self.cancel.setIcon(theme.icon("cancel", theme.colors["text"], 16))

    def refresh(self) -> None:
        """Show, update or hide."""
        state = self.app.status
        idle_loading = state == "loading" and not self.app.engine.busy
        if state in ("ready", "missing") or idle_loading or not self.app.settings["indicator"]:
            self.hide()
            return
        text, color = {
            "recording": (tr("Запись"), "red"),
            "working": (tr("Распознавание"), "accent"),
            "loading": (tr("Загрузка модели"), "amber"),
            "formatting": (tr("Форматирование"), "accent"),
            "correcting": (tr("Исправление текста"), "accent"),
        }[state]
        paint(self.dot, f"color: {theme.colors[color]};")
        write(self.text, text)
        self._tick()
        self.stop.setVisible(state == "recording")
        self.cancel.setVisible(state in ("recording", "working", "formatting", "correcting"))
        self._show_preview(self.app.preview)
        if not self.isVisible():
            if not self.moved:
                self.place()
            self.show()

    def _tick(self) -> None:
        """Follow the time of a recording."""
        seconds = int(self.app.recorder.seconds)
        write(self.time, f"{seconds // 60:02}:{seconds % 60:02}" if self.app.recording else "")

    def _show_preview(self, text: str) -> None:
        self.preview.setText(text)
        if bool(text) == self.preview.isVisibleTo(self):
            return
        width, height = self.SMALL
        if text:
            self.preview.ensurePolished()
            lines = self.preview.fontMetrics().lineSpacing() * self.LINES
            self.preview.setFixedHeight(lines)
            width, height = self.LARGE, height + lines + 12
        self.line.setContentsMargins(16, 0, 10, 12 if text else 0)
        self.preview.setVisible(bool(text))
        old = self.geometry()
        self.setFixedSize(width, height)
        if self.moved:  # Keep the lower edge and the middle where the person has put them.
            self.move(old.center().x() - width // 2, old.bottom() + 1 - height)
        elif self.isVisible():
            self.place()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        """Start dragging."""
        self._drag = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        """Move with the mouse."""
        if self._drag is not None:
            self.move(event.globalPosition().toPoint() - self._drag)
            self.moved = True

    def mouseReleaseEvent(self, _event) -> None:  # noqa: N802
        """Stop dragging."""
        self._drag = None


class Tray(QSystemTrayIcon):
    """The icon near the clock."""

    def __init__(self, app, quit_app):
        self.normal, self.red = theme.app_icon(), theme.app_icon(recording=True)
        super().__init__(self.normal)
        self.app = app
        self.setToolTip(APP_NAME)
        self.menu = QMenu()
        self.opened, self.start, self.stop, self.leave = (QAction(self.menu) for _ in range(4))
        self.start.triggered.connect(lambda: app.start_recording())
        self.stop.triggered.connect(app.stop_recording)
        self.leave.triggered.connect(quit_app)
        self.menu.addActions([self.opened, self.start, self.stop])
        self.menu.addSeparator()
        self.menu.addAction(self.leave)
        self.translate()
        self.setContextMenu(self.menu)
        self._recording = None
        self._explained = False
        app.status_changed.connect(self.refresh)
        self.refresh()

    def translate(self) -> None:
        """Write the menu in the language of the interface."""
        self.opened.setText(tr("Открыть {app_name}", app_name=APP_NAME))
        self.start.setText(tr("Начать запись"))
        self.stop.setText(tr("Остановить запись"))
        self.leave.setText(tr("Выход"))

    def refresh(self) -> None:
        """Follow the recording state."""
        if self.app.recording != self._recording:
            self._recording = self.app.recording
            self.setIcon(self.red if self._recording else self.normal)
            self.start.setEnabled(not self._recording)
            self.stop.setEnabled(self._recording)

    def first_hide(self) -> None:
        """Explain once per start where the window went."""
        if not self._explained:
            self._explained = True
            key = self.app.settings["hotkey"]
            self.app.notice.emit(
                tr("{app_name} работает в трее возле часов. Запись: {key}", app_name=APP_NAME, key=key), "info"
            )


class Interface:
    """Creates the windows and connects them with the controller."""

    def __init__(self, qt, app):
        self.qt, self.app = qt, app
        theme.apply(qt, app.settings["theme"])
        self._theme = app.settings["theme"]
        self._language = app.settings["ui_language"]
        self.tray = Tray(app, self.quit)
        qt.setWindowIcon(self.tray.normal)
        self._make_windows()
        self.tray.opened.triggered.connect(lambda: self.window.show_front())
        self.tray.activated.connect(self._tray_click)
        self.tray.show()
        app.settings_changed.connect(self._settings)
        app.model_needed.connect(self._model_needed)
        app.window_wanted.connect(self._show_window)
        app.smart_model_needed.connect(self._smart_model_needed)
        app.rest_wanted.connect(self._rest)
        app.assist.page.connect(self._show_page)
        app.assist.word.connect(self._teach)
        app.assist.talking.connect(self._talk)
        app.assist.silent.connect(self._silent)
        self.answers: dict = {}  # The windows of the tasks for an AI service.
        app.text_shown.connect(self._show_text)
        self.texts: list[TextWindow] = []
        app.selection.own_text = own_text.find
        app.successor.ready.connect(self._successor_ready)
        self.about_to_rest = lambda: None
        app.updater.found.connect(self._update_found)
        app.updater.ready.connect(self._update_ready)
        qt.styleHints().colorSchemeChanged.connect(self._system_theme)

    def _make_windows(self) -> None:
        self.window = MainWindow(self.app, self.tray)
        self.window.setWindowIcon(self.tray.normal)
        self.floating = Floating(self.app)
        self.toast = Toast(self.floating)
        self.palette = Palette(self.app)
        self.app.notice.connect(self.toast.show_text)
        self.app.status_changed.connect(self.toast.make_room)  # After the indicator has followed it.

    def translate(self) -> None:
        """Build the windows anew after another language was chosen; everything shown is kept by the controller."""
        if self.app.settings["ui_language"] == self._language:
            return
        self._language = self.app.settings["ui_language"]
        self.app.assist.leave()
        self.app.assist.end_all()
        old = self.window, self.floating, self.toast, self.palette
        place, shown, key = old[0].saveGeometry(), old[0].isVisible(), KEYS[old[0].current]
        self.tray.translate()
        self._make_windows()
        self.window.restoreGeometry(place)
        self.window.open(key)
        if shown:
            self.window.show_front()
        self.app.notice.disconnect(old[2].show_text)
        self.app.status_changed.disconnect(old[2].make_room)
        self.app.assist.opened.disconnect(old[3].open)
        self.app.assist.closed.disconnect(old[3].hide)
        for widget in old:
            widget.hide()
            widget.deleteLater()
        self.app.status_changed.emit()

    def _show_window(self) -> None:
        self.window.show_front()

    def _show_page(self, key: str) -> None:
        if QApplication.activeModalWidget() is None:  # Else a question is waiting for its answer.
            self.window.show_front()
            self.window.open(key)

    def _talk(self, talk) -> None:
        self.answers[talk] = AnswerWindow(self.app, talk)
        self.answers[talk].present()

    def _silent(self, talk) -> None:
        self.answers.pop(talk).finish()

    def _show_text(self, title: str, note: str, text: str, blocks: list, active: bool) -> None:
        window = TextWindow(self.app, title, note, text, blocks)
        self.texts.append(window)  # Python would delete it at once.
        window.finished.connect(lambda _: self.texts.remove(window))
        window.present(active)

    def _teach(self, word: str) -> None:
        if QApplication.activeModalWidget() is None:
            teach_new(self.app, word)

    @staticmethod
    def quit() -> None:
        """End the program. `quit()` of Qt asks the window first, and that one only hides into the tray."""
        QGuiApplication.exit(0)

    def _tray_click(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.window.show_front()

    def _settings(self) -> None:
        if self.app.settings["theme"] != self._theme:
            self._theme = self.app.settings["theme"]
            self._repaint()
        if QApplication.activeModalWidget() is None:  # The wizard asks for it itself when it is closed.
            QTimer.singleShot(0, self.translate)  # The page that made the change is still working.

    def _system_theme(self) -> None:
        if self._theme == "system":
            self._repaint()

    def _repaint(self) -> None:
        theme.apply(self.qt, self._theme)
        self.window.rebuild()
        self.floating.paint_icons()
        self.floating.refresh()

    def _model_needed(self) -> None:
        self.window.show_front()
        self.window.open("models")
        only_cpu = self.app.settings["device"] == "cpu" and packs.installed(packs.GPU)
        self.toast.show_text(
            tr("В настройках выбран процессор. Загрузите его модель или выберите «Авто».")
            if only_cpu
            else tr("Сначала загрузите модель распознавания"),
            "warning",
        )

    def _smart_model_needed(self) -> None:
        self.window.open("smart")  # The window itself stays where it is: a recording is running.

    def _update_found(self, update) -> None:
        if self.window.isVisible():
            self._offer(update)
        else:
            text = tr("Доступна версия {version}. Нажмите, чтобы посмотреть.", version=update.version)
            self.toast.show_text(text, "info", lambda: self._offer(update))

    def _offer(self, update) -> None:
        self.window.show_front()
        if UpdateDialog(self.window, update).exec():
            self.window.open("about")
            self.app.updater.download()

    def _update_ready(self, update) -> None:
        if self.app.in_use:  # Never interrupt a dictation or a long file; try again soon.
            QTimer.singleShot(3000, lambda: self._update_ready(update))
        elif self.app.install_update():
            self.quit()

    def join(self, waiting: str) -> None:
        """Take over a recording that the background program has started when a hotkey was pressed."""
        handoff = tray.join(waiting) if waiting else None
        if handoff is None:
            return
        if handoff.quit:
            handoff.stop()
            handoff.close()
            QTimer.singleShot(0, self.quit)
        else:
            # Now it has released the hotkeys: `started` can take them before the first text is typed.
            QTimer.singleShot(0, lambda: self.app.take_over(handoff))

    def _can_rest(self) -> bool:
        return self.app.may_rest and not self.window.isVisible() and QApplication.activeModalWidget() is None

    def _rest(self) -> None:
        """Nobody has used the program for some time: prepare the small one that keeps the icon and the hotkeys."""
        if not self._can_rest() or not self.app.successor.available:
            self.app.used()  # Look again later.
        elif not self.app.successor.waiting:
            self.app.engine.unload()
            self.app.successor.prepare()

    def _successor_ready(self, good: bool) -> None:
        if not good:
            return  # Then the usual icon stays, as in the versions before.
        if not self._can_rest() or self.app.engine.ending:
            self.app.successor.dismiss()
            self.app.used()
            return
        logging.info("Nobody uses the program: the background program keeps the icon")
        tray.keep_clipboard()
        self.tray.hide()
        self.about_to_rest()
        self.app.close()
        self.app.successor.go()
        self.quit()

    def start(self, waiting: str = "") -> None:
        """Show the window and, when needed, the wizard or the changelog. Windows starts us into the tray.

        `waiting` is the name of a recording that is going on already: then the window would only be in the way.
        """
        if waiting and self.app.settings["wizard_done"]:
            self.join(waiting)
            self.app.started()
            return
        news = self.app.news()
        if IN_TRAY not in sys.argv or news or not self.app.settings["wizard_done"]:
            self.window.show_front()
        if not self.app.settings["wizard_done"]:
            again = True
            while again:
                wizard = Wizard(self.app, self.window)
                wizard.exec()
                again = wizard.again
                self.translate()
        elif news:
            self.window.show_news(news)
        self.app.started()
        self.window.page("home").refresh()
