"""The main window, the first-start wizard, the floating indicator, the tray and dialogs."""

import logging

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from speechpad import APP_NAME, packs
from speechpad.app import megabytes
from speechpad.ui import theme
from speechpad.ui.pages import ConverterPage, FilesPage, HistoryPage, HomePage, StatsPage
from speechpad.ui.settings_pages import (
    AboutPage,
    CommandsPage,
    GeneralPage,
    MicrophonePage,
    MicrophoneTest,
    PackRow,
    SystemPage,
    hotkey_field,
)
from speechpad.ui.widgets import button, label, restyle, row

log = logging.getLogger(__name__)

PAGES = [
    ("Главная", "home", HomePage),
    ("Основные", "tune", GeneralPage),
    ("Система", "chip", SystemPage),
    ("Команды", "command", CommandsPage),
    ("История", "clock", HistoryPage),
    ("Файлы", "file", FilesPage),
    ("Конвертер", "swap", ConverterPage),
    ("Микрофон", "mic", MicrophonePage),
    ("Статистика", "chart", StatsPage),
    ("О программе", "info", AboutPage),
]


class MainWindow(QMainWindow):
    """Side bar and pages. A page is created when it is opened for the first time."""

    def __init__(self, app, tray):
        super().__init__()
        self.app, self.tray = app, tray
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(980, 640)
        self.resize(1180, 760)
        body = QWidget()
        layout = QHBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(220)
        menu = QVBoxLayout(side)
        menu.setContentsMargins(12, 18, 12, 14)
        menu.setSpacing(3)
        brand = label("", "brand")
        brand.setTextFormat(Qt.TextFormat.RichText)
        brand.setText(f"Speech<span style='color:{theme.LIGHT['accent']}'>Pad</span>")
        brand.setContentsMargins(10, 0, 0, 12)
        menu.addWidget(brand)
        self.stack = QStackedWidget()
        self.stack.setObjectName("pages")
        self.group = QButtonGroup(self)
        self.pages: list = [None] * len(PAGES)
        for index, (title, _, _) in enumerate(PAGES):
            item = QPushButton("  " + title, checkable=True)
            item.setObjectName("nav")
            item.setCursor(Qt.CursorShape.PointingHandCursor)
            self.group.addButton(item, index)
            menu.addWidget(item)
            self.stack.addWidget(QWidget())
        menu.addStretch(1)
        # `toggled`, not `clicked`: screen readers only toggle the button.
        self.group.idToggled.connect(lambda index, on: on and self.open(index))
        layout.addWidget(side)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(body)
        self.current = -1
        self.toast = Toast(self)
        self.paint_icons()
        self.open(0)

    def paint_icons(self) -> None:
        """Draw the menu icons in the colours of the theme."""
        for index, (_, picture, _) in enumerate(PAGES):
            chosen = index == self.current
            self.group.button(index).setIcon(theme.icon(picture, theme.colors["accent" if chosen else "muted"]))

    def open(self, index: int) -> None:
        """Show a page."""
        if index == self.current:
            return
        if self.pages[index] is None:
            kind = PAGES[index][2]
            page = kind(self.app, self.show_news) if kind is AboutPage else kind(self.app)
            self.pages[index] = page
            placeholder = self.stack.widget(index)
            self.stack.removeWidget(placeholder)
            placeholder.deleteLater()
            self.stack.insertWidget(index, page)
        previous, self.current = self.current, index
        self.stack.setCurrentIndex(index)
        self.group.button(index).setChecked(True)
        self.paint_icons()
        if previous >= 0:
            self.pages[previous].hidden()
        if self.isVisible():
            self.pages[index].shown()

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

    def closeEvent(self, event) -> None:  # noqa: N802
        """Go to the tray or quit."""
        if self.app.settings["close_to_tray"] and self.tray.isVisible():
            event.ignore()
            self.hide()
            self.tray.first_hide()
        else:
            event.accept()
            QGuiApplication.instance().quit()

    def resizeEvent(self, event) -> None:  # noqa: N802
        """Keep the message in its corner."""
        super().resizeEvent(event)
        self.toast.place()


class Toast(QFrame):
    """A short message in the corner of the window."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("floating")
        self.text = label("", wrap=True)
        self.text.setMinimumWidth(300)
        self.text.setMaximumWidth(360)
        self.mark = label("●")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 11, 16, 11)
        layout.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.text)
        self.timer = QTimer(self, singleShot=True, interval=6000, timeout=self.hide)
        self.hide()

    def show_text(self, text: str, kind: str) -> None:
        """Show a message for some seconds."""
        color = {"error": "red", "warning": "amber"}.get(kind, "accent")
        self.mark.setStyleSheet(f"color: {theme.colors[color]};")
        self.text.setText(text)
        self.adjustSize()
        self.place()
        self.show()
        self.raise_()
        self.timer.start()

    def place(self) -> None:
        """Move to the lower right corner."""
        self.adjustSize()
        self.move(self.parent().width() - self.width() - 22, self.parent().height() - self.height() - 22)


class NewsDialog(QDialog):
    """The changelog."""

    def __init__(self, parent, notes: dict[str, list[str]]):
        super().__init__(parent, windowTitle="Что нового")
        self.resize(560, 420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(label("Что нового", "title"))
        body = QWidget()
        body.setObjectName("scrollBody")
        texts = QVBoxLayout(body)
        texts.setContentsMargins(0, 0, 8, 0)
        for version, items in notes.items():
            texts.addWidget(label(f"Версия {version}", "cardTitle"))
            for item in items:
                texts.addWidget(label(f"•  {item}", wrap=True))
            texts.addSpacing(10)
        texts.addStretch(1)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        close = button("Понятно", self.accept, primary=True)
        close.setDefault(True)
        layout.addLayout(row(None, close))


class UpdateDialog(QDialog):
    """Offers a new version and shows what it changes."""

    def __init__(self, parent, update):
        super().__init__(parent, windowTitle="Доступно обновление")
        self.setFixedWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(label(f"Доступна версия {update.version}", "title"))
        layout.addWidget(
            label(f"Нужно загрузить {megabytes(update.size)}: только изменённые файлы.", "muted", wrap=True)
        )
        for item in [i for items in update.notes.values() for i in items][:8]:
            layout.addWidget(label(f"•  {item}", wrap=True))
        accept = button("Обновить", self.accept, primary=True)
        accept.setDefault(True)
        layout.addSpacing(6)
        layout.addLayout(row(None, button("Позже", self.reject), accept))


class Wizard(QDialog):
    """First start: the model, the microphone, the hotkey, a test."""

    STEPS = ("Модель", "Микрофон", "Клавиша", "Пробная запись")

    def __init__(self, app, parent=None):
        super().__init__(parent, windowTitle=f"{APP_NAME} — первый запуск")
        self.app = app
        self.setFixedSize(660, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)
        self.pills = [label(f"{i}  {name}", "pill") for i, name in enumerate(self.STEPS, 1)]
        layout.addLayout(row(None, *self.pills, None))
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.count = label("", "muted")
        self.back = button("Назад", lambda: self._go(self.stack.currentIndex() - 1))
        self.skip = button("Пропустить", self._next)
        self.next = button("Далее  →", self._next, primary=True)
        layout.addLayout(row(self.back, self.skip, None, self.count, None, self.next))

        model = self._step(
            "Загрузите модель", "Она распознаёт речь прямо на этом компьютере. Интернет нужен только сейчас."
        )
        self.base = PackRow(app, packs.BASE, "Обязательно. Работает на любом компьютере.")
        model.addWidget(self.base)
        if packs.supported_gpu():
            model.addSpacing(10)
            model.addWidget(PackRow(app, packs.GPU, "Необязательно. Можно загрузить позже в разделе «Система»."))
        model.addStretch(1)
        microphone = self._step("Выберите микрофон", "Это устройство будет использоваться для распознавания речи.")
        self.microphone = MicrophoneTest(app, record=False)
        microphone.addWidget(self.microphone)
        microphone.addStretch(1)
        key = self._step("Назначьте клавишу", "Одно нажатие включает запись в любой программе, второе останавливает.")
        self.key_error = label("", "error", wrap=True)
        self.key_error.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.key = hotkey_field(app, self.key_error)
        key.addWidget(self.key, 0, Qt.AlignmentFlag.AlignHCenter)
        key.addWidget(label("Щёлкните по полю и нажмите нужные клавиши", "muted"), 0, Qt.AlignmentFlag.AlignHCenter)
        key.addWidget(self.key_error)
        key.addStretch(1)
        test = self._step("Попробуйте", "Скажите что-нибудь на узбекском, казахском или русском.")
        self.test = MicrophoneTest(app, choose=False)
        test.addWidget(self.test)
        test.addStretch(1)
        app.installer.finished.connect(lambda _: self._buttons())
        self._go(0)
        self.base.load.setFocus()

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
        self.count.setText(f"Шаг {index + 1} из {len(self.STEPS)}")
        if index in (1, 3):
            (self.microphone if index == 1 else self.test).fill()
        if index == 3 and packs.installed(packs.BASE):
            self.app.load_model()
        self._buttons()

    def _buttons(self) -> None:
        index = self.stack.currentIndex()
        ready = packs.installed(packs.BASE)
        self.back.setVisible(index > 0)
        self.skip.setVisible(index == 0 and not ready)
        self.next.setEnabled(index > 0 or ready)
        self.next.setText("Готово" if index == len(self.STEPS) - 1 else "Далее  →")

    def _next(self) -> None:
        index = self.stack.currentIndex() + 1
        if index == len(self.STEPS):
            self.accept()
        else:
            self._go(index)

    def done(self, result: int) -> None:
        """Remember that the wizard was seen, also when it was closed."""
        self.test.hide_test()
        self.app.change(wizard_done=True)
        super().done(result)


class Floating(QWidget):
    """The small indicator above all windows. It never takes the keyboard focus."""

    def __init__(self, app):
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.app = app
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(236, 56)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        panel = QFrame()
        panel.setObjectName("floating")
        outer.addWidget(panel)
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(14, 0, 9, 0)
        self.dot, self.text, self.time = label("●"), label("", "cardTitle"), label("", "muted")
        self.stop = button("", app.stop_recording)
        self.stop.setObjectName("floatStop")
        self.stop.setIcon(theme.icon("stop", "#FFFFFF", 16, filled=True))
        self.stop.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.stop.setAccessibleName("Остановить запись")
        for widget in (self.dot, self.text, self.time):
            layout.addWidget(widget)
        layout.addStretch(1)
        layout.addWidget(self.stop)
        self._drag: QPoint | None = None
        self._moved = False
        app.status_changed.connect(self.refresh)

    def refresh(self) -> None:
        """Show, update or hide."""
        state = self.app.status
        idle_loading = state == "loading" and not self.app.engine.busy
        if state in ("ready", "missing") or idle_loading or not self.app.settings["indicator"]:
            self.hide()
            return
        text, color = {
            "recording": ("Запись", "red"),
            "working": ("Распознавание", "accent"),
            "loading": ("Загрузка модели", "amber"),
        }[state]
        seconds = int(self.app.recorder.seconds)
        self.dot.setStyleSheet(f"color: {theme.colors[color]};")
        self.text.setText(text)
        self.time.setText(f"{seconds // 60:02}:{seconds % 60:02}" if state == "recording" else "")
        self.stop.setVisible(state == "recording")
        if not self.isVisible():
            if not self._moved:
                area = QGuiApplication.primaryScreen().availableGeometry()
                self.move(area.right() - self.width() - 18, area.bottom() - self.height() - 18)
            self.show()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        """Start dragging."""
        self._drag = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        """Move with the mouse."""
        if self._drag is not None:
            self.move(event.globalPosition().toPoint() - self._drag)
            self._moved = True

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
        self.opened = QAction(f"Открыть {APP_NAME}", self.menu)
        self.start = QAction("Начать запись", self.menu, triggered=lambda: app.start_recording())
        self.stop = QAction("Остановить запись", self.menu, triggered=app.stop_recording)
        leave = QAction("Выход", self.menu, triggered=quit_app)
        self.menu.addActions([self.opened, self.start, self.stop])
        self.menu.addSeparator()
        self.menu.addAction(leave)
        self.setContextMenu(self.menu)
        self._recording = None
        self._explained = False
        app.status_changed.connect(self.refresh)
        self.refresh()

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
            self.showMessage(APP_NAME, f"Программа работает в трее. Запись: {key}", self.normal, 4000)


class Interface:
    """Creates the windows and connects them with the controller."""

    def __init__(self, qt, app):
        self.qt, self.app = qt, app
        theme.apply(qt, app.settings["theme"])
        self._theme = app.settings["theme"]
        self.tray = Tray(app, qt.quit)
        self.window = MainWindow(app, self.tray)
        self.window.setWindowIcon(self.tray.normal)
        qt.setWindowIcon(self.tray.normal)
        self.floating = Floating(app)
        self.tray.opened.triggered.connect(self.window.show_front)
        self.tray.activated.connect(self._tray_click)
        self.tray.show()
        app.notice.connect(self._notice)
        app.settings_changed.connect(self._settings)
        app.model_needed.connect(self._model_needed)
        app.updater.found.connect(self._update_found)
        app.updater.ready.connect(self._update_ready)
        qt.styleHints().colorSchemeChanged.connect(self._system_theme)

    def _tray_click(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.window.show_front()

    def _notice(self, text: str, kind: str) -> None:
        if self.window.isVisible() and not self.window.isMinimized():
            self.window.toast.show_text(text, kind)
        else:
            icon = QSystemTrayIcon.MessageIcon.Warning if kind != "info" else QSystemTrayIcon.MessageIcon.Information
            self.tray.showMessage(APP_NAME, text, icon, 5000)

    def _settings(self) -> None:
        if self.app.settings["theme"] != self._theme:
            self._theme = self.app.settings["theme"]
            self._repaint()

    def _system_theme(self) -> None:
        if self._theme == "system":
            self._repaint()

    def _repaint(self) -> None:
        theme.apply(self.qt, self._theme)
        self.window.rebuild()

    def _model_needed(self) -> None:
        self.window.show_front()
        self.window.open(2)
        self.window.toast.show_text("Сначала загрузите модель распознавания", "info")

    def _update_found(self, update) -> None:
        dialog = UpdateDialog(self.window, update)
        if self.window.isVisible():
            if dialog.exec():
                self.window.open(9)
                self.app.updater.download()
        else:
            self.tray.showMessage(APP_NAME, f"Доступна версия {update.version}. Откройте «О программе».")

    def _update_ready(self, update) -> None:
        if self.app.in_use:  # Never interrupt a dictation or a long file; try again soon.
            QTimer.singleShot(3000, lambda: self._update_ready(update))
        elif self.app.install_update():
            self.qt.quit()

    def start(self) -> None:
        """Show the window and, when needed, the wizard or the changelog."""
        self.window.show_front()
        news = self.app.news()
        if not self.app.settings["wizard_done"]:
            Wizard(self.app, self.window).exec()
        elif news:
            self.window.show_news(news)
        self.app.started()
        self.window.pages[0].refresh()
