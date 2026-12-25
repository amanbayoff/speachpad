"""The section "Настройки": one page for each category."""

import logging

import psutil
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from speechpad import APP_NAME, VERSION, audio, packs, updater
from speechpad.app import megabytes
from speechpad.engine.gpu import gpu_info, gpu_problem
from speechpad.languages import LANGUAGES
from speechpad.paths import data_dir
from speechpad.text import snippets
from speechpad.text.commands import ACTIONS, whole_command
from speechpad.ui import theme
from speechpad.ui.dialogs import MULTILINE, EntryDialog, confirm
from speechpad.ui.frame import Dialog
from speechpad.ui.widgets import Button, Card, Choice, HotkeyEdit, Page, Toggle, button, label, restyle, row
from speechpad.win import autostart

log = logging.getLogger(__name__)
COMMAND_LANGUAGES = [("uz", "Узбекский"), ("ru", "Русский"), ("kk", "Казахский")]
KEEP = [(1, "1 день"), (7, "7 дней"), (30, "30 дней"), (90, "90 дней"), (0, "Всегда")]
HOTKEY_MODES = [("toggle", "Нажать и ещё раз нажать"), ("hold", "Удерживать, пока говорю")]


def hotkey_field(app, error) -> HotkeyEdit:
    """Create the hotkey field; `error` is a label for problems."""
    field = HotkeyEdit(app.settings["hotkey"])
    field.started = app.hotkey.unregister
    field.finished = lambda: app.hotkey.register(app.settings["hotkey"])

    def captured(text: str) -> None:
        problem = app.set_hotkey(text)
        field.show_value(app.settings["hotkey"])
        error.setText(problem)
        error.setVisible(bool(problem))
        restyle(field, error=bool(problem))
        if not text:
            field.finished()

    field.captured.connect(captured)
    return field


class SettingsPage(Page):
    """A category of the settings. Its controls follow the settings by themselves."""

    def __init__(self, app, title: str):
        super().__init__(title, "Настройки")
        self.app = app
        self._controls: list[tuple[str, Toggle | Choice]] = []
        app.settings_changed.connect(self.refresh)

    def toggle(self, card: Card, key: str, title: str, hint: str = "") -> Toggle:
        """Add a switch for a setting."""
        return self._add(
            card, key, title, hint, Toggle(self.app.settings[key], lambda on: self.app.change(**{key: on}))
        )

    def choice(self, card: Card, key: str, title: str, items: list, hint: str = "") -> Choice:
        """Add a list for a setting."""
        change = lambda value: self.app.change(**{key: value})  # noqa: E731
        return self._add(card, key, title, hint, Choice(items, self.app.settings[key], change, 250))

    def _add(self, card, key, title, hint, control):
        card.setting(title, control, hint)
        self._controls.append((key, control))
        return control

    def refresh(self) -> None:
        """Show the settings."""
        for key, control in self._controls:
            control.select(self.app.settings[key])


class DictationPage(SettingsPage):
    """The hotkey and what happens around a recording."""

    def __init__(self, app):
        super().__init__(app, "Диктовка")
        card = self.group("Клавиша записи")
        self.key_error = label("", "error")
        self.key_error.hide()
        self.key = hotkey_field(app, self.key_error)
        card.setting("Глобальная клавиша", self.key, "Работает в любой программе. Щёлкните по полю и нажмите клавиши")
        card.add(self.key_error)
        self.choice(
            card,
            "hotkey_mode",
            "Способ записи",
            HOTKEY_MODES,
            "Удерживать: запись идёт, пока клавиша нажата, и текст вставляется, когда вы её отпустите",
        )
        self.toggle(
            card, "escape_cancels", "Отмена клавишей Esc", "Во время записи Esc останавливает её, текст не вставляется"
        )
        card = self.group("Подсказки во время записи")
        self.toggle(card, "indicator", "Индикатор записи", "Маленькая панель внизу экрана, её можно перетащить")
        self.preview = self.toggle(
            card,
            "preview",
            "Текст во время речи",
            "Серый черновик в индикаторе. Он может меняться; вставляется только итоговый текст после записи",
        )
        self.toggle(card, "sound", "Звуковой сигнал", "Короткий звук в начале и в конце записи")
        self.body.addStretch(1)
        self.refresh()

    def refresh(self) -> None:
        """Show the settings."""
        super().refresh()
        self.key.show_value(self.app.settings["hotkey"])
        self.preview.setEnabled(self.app.settings["indicator"])


class LanguagesPage(SettingsPage):
    """What is spoken and how it is written."""

    def __init__(self, app):
        super().__init__(app, "Языки и текст")
        search = QLineEdit(placeholderText="Поиск языка…", clearButtonEnabled=True)
        search.textChanged.connect(self._filter)
        self.grid = QGridLayout()
        self.boxes: dict[str, QCheckBox] = {}
        for code, name in LANGUAGES.items():
            box = QCheckBox(f"{name} ({code})")
            box.clicked.connect(lambda _, c=code: self._language(c))
            self.boxes[code] = box
        hint = "Отмечайте только нужные языки. Модель считает это подсказкой: речь на другом языке она тоже может записать."
        self.group("Языки распознавания", search, self.grid, label(hint, "muted", wrap=True))
        self._filter("")
        card = self.group("Текст")
        self.toggle(card, "auto_language", "Автоматическое определение языка", "Среди отмеченных языков")
        alphabets = [
            ("old", "Старая латиница (oʻ gʻ sh ch)"),
            ("new", "Новая латиница (ö ğ ş ç)"),
            ("cyrillic", "Кириллица"),
        ]
        self.choice(card, "uz_alphabet", "Алфавит узбекского языка", alphabets)
        outputs = [("e2e", "Текст с пунктуацией"), ("raw", "Сырой текст")]
        self.choice(card, "output", "Режим вывода", outputs)
        self.body.addStretch(1)
        self.refresh()

    def _filter(self, text: str) -> None:
        for box in self.boxes.values():
            self.grid.removeWidget(box)
            box.hide()
        matching = [b for b in self.boxes.values() if text.strip().lower() in b.text().lower()]
        for index, box in enumerate(matching):
            self.grid.addWidget(box, index // 3, index % 3)
            box.show()

    def _language(self, code: str) -> None:
        chosen = [c for c, box in self.boxes.items() if box.isChecked()]
        if chosen:
            self.app.set_languages(chosen)
        else:  # At least one language stays.
            self.boxes[code].setChecked(True)

    def refresh(self) -> None:
        """Show the settings."""
        super().refresh()
        for code, box in self.boxes.items():
            box.setChecked(code in self.app.settings["languages"])


class LookPage(SettingsPage):
    """Theme, start with Windows, tray."""

    def __init__(self, app):
        super().__init__(app, "Вид и запуск")
        card = self.group("Оформление")
        self.choice(card, "theme", "Тема", [("system", "Как в Windows"), ("light", "Светлая"), ("dark", "Тёмная")])
        card.setting("Язык интерфейса", label("Русский", "pill"))
        card = self.group("Запуск")
        self.autostart = Toggle(autostart.enabled(), self._autostart)
        self.autostart.setEnabled(autostart.available())
        card.setting("Запускать вместе с Windows", self.autostart, "Программа сразу ждёт клавишу и не открывает окно")
        self.toggle(card, "close_to_tray", "Сворачивать в трей при закрытии", "Клавиша записи продолжает работать")
        self.body.addStretch(1)

    def shown(self) -> None:
        """The task manager may have changed the start in the meantime."""
        self.autostart.select(autostart.enabled())

    def _autostart(self, on: bool) -> None:
        if not autostart.switch(on):
            self.autostart.select(not on)
            self.app.notice.emit("Windows не разрешила изменить автозапуск", "error")


class StoragePage(SettingsPage):
    """What is kept on the disk and for how long."""

    def __init__(self, app):
        super().__init__(app, "Хранение данных")
        card = self.group("История")
        self.choice(card, "audio_days", "Срок хранения аудио", KEEP)
        self.choice(card, "text_days", "Срок хранения текста", KEEP)
        self.clear = clear_button(app, self)
        card.setting("Удалить все тексты и аудио", self.clear, "Статистика слов сохранится")
        self.used = label("", "muted")
        card.add(self.used)
        card = self.group("Настройки приложения")
        buttons = QWidget()
        inner = row(button("Экспорт", self._export), button("Импорт", self._import))
        inner.setContentsMargins(0, 0, 0, 0)
        buttons.setLayout(inner)
        card.setting("Резервная копия настроек", buttons, "Сохраните настройки в файл или восстановите их из файла")
        self.error = label("", "error")
        self.error.hide()
        card.add(self.error)
        card.setting("Журнал системы", button("Открыть журнал", self._log), "Помогает найти причину ошибки")
        self.body.addStretch(1)
        app.history_changed.connect(lambda: self.isVisible() and self.shown())

    def shown(self) -> None:
        """Count what is stored."""
        texts, files, size = self.app.history.size()
        self.used.setText(
            f"Сейчас хранится: текстов {texts}, аудио {files}" + (f" ({megabytes(size)})" if size else "")
        )
        self.clear.setEnabled(bool(texts or files))

    def _log(self) -> None:
        dialog = Dialog(self, "Журнал системы", resizable=True)
        dialog.resize(820, 540)
        view = QPlainTextEdit(readOnly=True)
        path = data_dir() / "speechpad.log"
        if path.exists():
            view.setPlainText("\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-1000:]))
        view.moveCursor(view.textCursor().MoveOperation.End)
        folder = button("Открыть папку", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir()))))
        dialog.body.addWidget(view, 1)
        dialog.body.addLayout(row(folder, None, button("Закрыть", dialog.accept)))
        dialog.exec()

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт настроек", "SpeechPad-settings.json", "JSON (*.json)")
        if path:
            try:
                self.app.settings.export_to(path)
            except OSError as error:
                self._error(f"Файл не сохранён: {error.strerror}")
            else:
                self._error("")
                self.app.notice.emit("Настройки сохранены", "info")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Импорт настроек", "", "JSON (*.json)")
        if path:
            try:
                self.app.import_settings(path)
            except ValueError as error:
                self._error(str(error))
            else:
                self._error("")
                self.app.notice.emit("Настройки восстановлены", "info")

    def _error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))


class PackRow(QWidget):
    """One downloadable pack with its button and progress."""

    def __init__(self, app, pack: packs.Pack, hint: str):
        super().__init__()
        self.app, self.pack = app, pack
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.state = label("", "muted")
        self.load = button("Загрузить", self._load, primary=True)
        self.stop = button("Остановить", app.installer.cancel)
        self.delete = button("Удалить", self._delete)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(label(pack.title))
        texts.addWidget(label(hint, "muted", wrap=True))
        texts.addWidget(self.state)
        line = row(texts, self.load, self.stop, self.delete)
        line.setStretch(0, 1)
        layout.addLayout(line)
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        self.error = label("", "error", wrap=True)
        layout.addWidget(self.bar)
        layout.addWidget(self.error)
        app.installer.progress.connect(self._progress)
        app.installer.finished.connect(lambda _: self.refresh())
        app.installer.failed.connect(self._failed)
        self.refresh()

    def refresh(self) -> None:
        """Show the buttons that make sense now."""
        busy, ready = self.app.installer.current == self.pack.key, packs.installed(self.pack)
        self.load.setVisible(not busy and not ready)
        self.load.setEnabled(self.app.installer.current is None)
        self.stop.setVisible(busy)
        self.delete.setVisible(ready)
        self.bar.setVisible(busy)
        self.error.setVisible(bool(self.error.text()) and not busy)
        if not busy:
            self.state.setText("Загружено" if ready else f"Не загружено · {megabytes(packs.remaining(self.pack))}")

    def _load(self) -> None:
        self.error.setText("")
        self.app.installer.start(self.pack)
        self.bar.setMaximum(0)
        self.state.setText("Подключение…")
        self.refresh()

    def _delete(self) -> None:
        if self.app.recording or self.app.engine.busy:
            self.app.notice.emit("Сейчас идёт распознавание", "info")
            return
        self.app.engine.unload()
        try:
            packs.remove(self.pack)
        except OSError:
            log.exception("Pack was not deleted")
            self.app.notice.emit("Не все файлы удалены: они заняты другой программой", "error")
        self.refresh()
        self.app.status_changed.emit()

    def _progress(self, key: str, done: float, total: float) -> None:
        if key != self.pack.key:
            return
        self.bar.setMaximum(1000)
        self.bar.setValue(round(1000 * done / total))
        finishing = done >= total
        self.state.setText("Проверка файлов…" if finishing else f"{megabytes(done)} из {megabytes(total)}")

    def _failed(self, key: str, message: str) -> None:
        if key == self.pack.key:
            self.error.setText(message)
        self.refresh()


def model_rows(app) -> list[PackRow]:
    """The model for the processor, and the one for the video card where it can work."""
    rows = [PackRow(app, packs.BASE, "Работает на любом компьютере.")]
    if packs.supported_gpu() or packs.installed(packs.GPU):
        rows.append(PackRow(app, packs.GPU, "Для видеокарт с памятью от 4 ГБ: быстрее, точность та же."))
    return rows


class ModelsPage(SettingsPage):
    """Model files, device and memory."""

    def __init__(self, app):
        super().__init__(app, "Модели и память")
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.meters = []
        for title in ("Оперативная память", "Видеопамять"):
            card = Card(spacing=5)
            value, bar, note = label("", "big"), QProgressBar(textVisible=False, maximum=100), label("", "muted")
            card.add(label(title, "muted"), value, bar, note)
            cards.addWidget(card, 1)
            self.meters.append((value, bar, note))
        self._timer = QTimer(self, interval=1500, timeout=self._measure)

        s, change = app.settings, app.change
        card = self.group("Модели распознавания")
        self.packs = model_rows(app)
        card.add(label("Достаточно одной модели. После загрузки интернет не требуется.", "muted", wrap=True))
        card.add(*self.packs)
        devices = [("auto", "Авто"), ("cpu", "Процессор"), ("gpu", "Видеокарта")]
        hint = "Авто: видеокарта, если её модель загружена и она свободна, иначе процессор"
        self.choice(card, "device", "Устройство распознавания", devices, hint)
        self.bench = label("", "muted", wrap=True)
        self.bench.hide()
        self.test = button("Начать тест", self._bench)
        card.setting("Тест скорости", self.test, "Измеряет, как быстро этот компьютер распознаёт речь")
        card.add(self.bench)

        self.body.addWidget(label("Память", "group"))
        self.body.addLayout(cards)
        card = Card()
        card.setting(
            "Освободить память сейчас", button("Освободить", app.free_memory), "Модель загрузится снова при записи"
        )
        loads = [("start", "При запуске программы"), ("first", "При первой записи")]
        self.choice(card, "load", "Загрузка модели в память", loads)
        unloads = [(5, "Через 5 минут"), (15, "Через 15 минут"), (30, "Через 30 минут"), (0, "Никогда")]
        self.choice(card, "unload_minutes", "Выгружать модель без работы", unloads)
        self.toggle(
            card, "free_gpu_fullscreen", "Освобождать видеокарту в играх", "И в других полноэкранных программах"
        )
        self.toggle(card, "ram_unload", "Выгружать при нехватке памяти", "Когда оперативная память заполнена до порога")
        self.percent = QSlider(Qt.Orientation.Horizontal, minimum=50, maximum=98, value=s["ram_percent"])
        self.percent.setFixedWidth(160)
        self.percent.setAccessibleName("Порог заполнения памяти")
        self.percent_text = label("", "pill")
        self.percent.valueChanged.connect(lambda v: self.percent_text.setText(f"{v} %"))
        self.percent.sliderReleased.connect(lambda: change(ram_percent=self.percent.value()))
        self.percent.actionTriggered.connect(lambda _: QTimer.singleShot(0, self._percent))
        holder = QWidget()
        inner = row(self.percent, self.percent_text)
        inner.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(inner)
        card.setting("Порог заполнения памяти", holder)
        self.body.addWidget(card)
        self.body.addStretch(1)
        app.engine.bench.connect(self._bench_done)
        app.engine.failed.connect(lambda *_: self.test.setEnabled(True))
        self.refresh()

    def _percent(self) -> None:
        if not self.percent.isSliderDown() and self.percent.value() != self.app.settings["ram_percent"]:
            self.app.change(ram_percent=self.percent.value())

    def refresh(self) -> None:
        """Show the settings."""
        super().refresh()
        s = self.app.settings
        self.percent.setValue(s["ram_percent"])
        self.percent_text.setText(f"{s['ram_percent']} %")
        self.percent.setEnabled(s["ram_unload"])

    def shown(self) -> None:
        """Measure only while the page is visible."""
        for pack in self.packs:
            pack.refresh()
        self._measure()
        self._timer.start()

    def hidden(self) -> None:
        """Stop measuring."""
        self._timer.stop()

    def _measure(self) -> None:
        giga = lambda n: f"{n / 2**30:.1f}".replace(".", ",")  # noqa: E731
        memory = psutil.virtual_memory()
        own = psutil.Process().memory_info().rss
        model = 0
        if self.app.engine.pid:
            try:
                model = psutil.Process(self.app.engine.pid).memory_info().rss
            except psutil.Error:
                pass
        s = self.app.settings
        self._meter(0, memory.total - memory.available, memory.total, s["ram_percent"] if s["ram_unload"] else 90)
        self.meters[0][2].setText(f"Программа {megabytes(own)}, модель {megabytes(model) if model else 'не в памяти'}")
        info = gpu_info()
        value, bar, note = self.meters[1]
        if info is None:
            value.setText("—")
            bar.setValue(0)
            note.setText("Видеокарта NVIDIA не найдена")
        else:
            self._meter(1, info.used, info.total, 95)
            problem = gpu_problem(info) if self.app.engine.device != "gpu" else None
            note.setText(f"{info.name}. {problem}" if problem else info.name)
        value.setToolTip("" if info is None else f"{giga(info.free)} ГБ свободно")

    def _meter(self, index: int, used: int, total: int, limit: int) -> None:
        value, bar, _ = self.meters[index]
        percent = round(100 * used / total)
        value.setText(f"{used / 2**30:.1f} / {total / 2**30:.0f} ГБ".replace(".", ","))
        bar.setValue(percent)
        state = "high" if percent >= limit else "ok"
        if bar.property("state") != state:
            restyle(bar, state=state)

    def _bench(self) -> None:
        if not self.app.engine.model_ready:
            self.app.model_needed.emit()
            return
        self.test.setEnabled(False)
        self.bench.setText("Идёт тест…")
        self.bench.show()
        self.app.load_model()
        self.app.engine.run_bench()

    def _bench_done(self, seconds: float, took: float, device: str, memory: float) -> None:
        self.test.setEnabled(True)
        name = "видеокарте" if device == "gpu" else "процессоре"
        text = (
            f"{seconds:.0f} с речи распознано за {took:.2f} с на {name}: быстрее речи в {seconds / took:.0f} раз; "
            f"загрузка модели {self.app.engine.load_seconds:.1f} с, память {megabytes(memory)}"
        )
        self.bench.setText(text.replace(".", ","))


def clear_button(app, parent) -> QPushButton:
    """The button that deletes the whole history after a question."""

    def ask() -> None:
        texts, files, size = app.history.size()
        what = f"Будут удалены все тексты ({texts}) и аудиозаписи ({files}{', ' + megabytes(size) if size else ''})."
        if confirm(parent, "Очистить историю?", what + " Вернуть их будет нельзя.", "Удалить всё"):
            app.clear_history()

    result = button("Очистить историю", ask)
    result.setObjectName("danger")
    return result


class CommandsPage(SettingsPage):
    """Voice commands, snippets and the personal dictionary."""

    def __init__(self, app):
        super().__init__(app, "Команды и словарь")
        card = self.group("Голосовые команды")
        hint = "Знаки и переносы работают внутри фразы. «Отменить ввод» и «Копировать» — только если сказаны отдельно."
        self.toggle(card, "commands_enabled", "Выполнять команды из речи", hint)
        self.chips = {}
        for code, name in COMMAND_LANGUAGES:
            chip = Button(name, checkable=True)
            chip.setObjectName("chip")
            chip.clicked.connect(self._languages)
            self.chips[code] = chip
        self.add_command = button("＋ Добавить", lambda: self._edit("commands", None))
        card.add(row(*self.chips.values(), None, self.add_command))
        self.commands = self._table(["Фраза", "Действие", "Язык"])
        card.add(self.commands)
        card = self.group("Фрагменты")
        self.add_snippet = button("＋ Добавить фрагмент", lambda: self._edit("snippets", None))
        hint = "Скажите только эту фразу, и вставится весь сохранённый текст: адрес, реквизиты, подпись."
        line = row(label(hint, "muted", wrap=True), self.add_snippet)
        line.setStretch(0, 1)
        card.add(line)
        self.snippets = self._table(["Фраза", "Текст"])
        self.snippets.setWordWrap(False)
        card.add(self.snippets)
        card = self.group("Личный словарь")
        add_word = button("＋ Добавить слово", lambda: self._edit("dictionary", None))
        hint = "Слова, которые модель пишет неправильно: имена, названия, термины."
        line = row(label(hint, "muted", wrap=True), add_word)
        line.setStretch(0, 1)
        card.add(line)
        self.words = self._table(["Как распознаётся", "Правильное написание"])
        card.add(self.words)
        self.body.addStretch(1)
        self.refresh()

    @staticmethod
    def _table(titles: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(titles) + 1)
        table.setHorizontalHeaderLabels([*titles, ""])
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(38)
        table.setShowGrid(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(len(titles), QHeaderView.ResizeMode.Fixed)
        header.resizeSection(len(titles), 84)
        return table

    def _languages(self) -> None:
        self.app.change(command_languages=[c for c, chip in self.chips.items() if chip.isChecked()])

    def refresh(self) -> None:
        """Fill the tables."""
        super().refresh()
        s = self.app.settings
        for code, chip in self.chips.items():
            chip.setChecked(code in s["command_languages"])
            chip.setEnabled(s["commands_enabled"])
        names = {"all": "Все", **dict(COMMAND_LANGUAGES)}
        shown = [
            (i, (c["phrase"], ACTIONS[c["action"]], names.get(c["lang"], c["lang"])))
            for i, c in enumerate(s["commands"])
            if c["lang"] == "all" or c["lang"] in s["command_languages"]
        ]
        self._fill(self.commands, "commands", shown, 330)
        self.commands.setEnabled(s["commands_enabled"])
        self.add_command.setEnabled(s["commands_enabled"])
        saved = [(i, (r["phrase"], " ".join(r["text"].split())[:200])) for i, r in enumerate(s["snippets"])]
        self._fill(self.snippets, "snippets", saved, 260)
        self.add_snippet.setEnabled(len(saved) < snippets.MAX_SNIPPETS)
        self._fill(
            self.words, "dictionary", [(i, (d["heard"], d["write"])) for i, d in enumerate(s["dictionary"])], 260
        )

    def _fill(self, table: QTableWidget, key: str, rows: list, height: int) -> None:
        table.setRowCount(len(rows))
        for line, (index, texts) in enumerate(rows):
            for column, text in enumerate(texts):
                table.setItem(line, column, QTableWidgetItem(text))
            holder = QWidget()
            tools = QHBoxLayout(holder)
            tools.setContentsMargins(0, 0, 8, 0)
            tools.setSpacing(2)
            for picture, tip, action in (("edit", "Изменить", self._edit), ("delete", "Удалить", self._delete)):
                tool = QToolButton(icon=theme.icon(picture, size=17), toolTip=tip)
                tool.setAccessibleName(tip)
                tool.setCursor(Qt.CursorShape.PointingHandCursor)
                tool.clicked.connect(lambda _, a=action, i=index: a(key, i))
                tools.addWidget(tool)
            table.setCellWidget(line, len(texts), holder)
        table.setFixedHeight(min(height, 38 * max(1, len(rows)) + 40))

    def _edit(self, key: str, index: int | None) -> None:
        rows = list(self.app.settings[key])
        hint, check = "", None
        if key == "commands":
            old = rows[index] if index is not None else {"phrase": "", "action": "newline", "lang": "all"}
            fields = [
                ("phrase", "Фраза", old["phrase"], None),
                ("action", "Действие", old["action"], list(ACTIONS.items())),
                ("lang", "Язык", old["lang"], [("all", "Все"), *COMMAND_LANGUAGES]),
            ]
        elif key == "snippets":
            old = rows[index] if index is not None else {"phrase": "", "text": ""}
            fields = [("phrase", "Фраза", old["phrase"], None), ("text", "Текст", old["text"], MULTILINE)]
            hint = "Например, фраза «manzil», а текст — ваш полный адрес. Текст хранится только на этом компьютере."
            others = [r for i, r in enumerate(rows) if i != index]
            check = lambda values: self._snippet_problem(values, others)  # noqa: E731
        else:
            old = rows[index] if index is not None else {"heard": "", "write": ""}
            fields = [
                ("heard", "Как распознаётся", old["heard"], None),
                ("write", "Правильное написание", old["write"], None),
            ]
        dialog = EntryDialog(self, "Изменить" if index is not None else "Добавить", fields, hint, check)
        if dialog.exec():
            if index is None:
                rows.append(dialog.values())
            else:
                rows[index] = dialog.values()
            self.app.change(**{key: rows})

    def _snippet_problem(self, values: dict, others: list[dict]) -> str:
        s, phrase = self.app.settings, snippets.key(values["phrase"])
        if not phrase:
            return "Во фразе должны быть буквы или цифры"
        if len(values["phrase"]) > snippets.MAX_PHRASE or len(values["text"]) > snippets.MAX_TEXT:
            return f"Слишком длинно: фраза до {snippets.MAX_PHRASE} знаков, текст до {snippets.MAX_TEXT}"
        if whole_command(phrase, s["commands"], s["command_languages"]):
            return "Эта фраза уже занята голосовой командой"
        if any(snippets.same(phrase, snippets.key(r["phrase"])) for r in others):
            return "Фрагмент с такой фразой уже есть"
        return ""

    def _delete(self, key: str, index: int) -> None:
        rows = list(self.app.settings[key])
        del rows[index]
        self.app.change(**{key: rows})


class MicrophoneTest(QWidget):
    """Device list, level and a test recording. Used on the page and in the wizard."""

    def __init__(self, app, choose: bool = True, record: bool = True):
        super().__init__()
        self.app = app
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.choice = Choice([], None, lambda name: app.change(microphone=name))
        self.choice.setAccessibleName("Устройство ввода")
        self.none = label("Микрофоны не найдены. Подключите устройство и обновите список.", "error", wrap=True)
        self.level = QProgressBar(textVisible=False, maximum=100)
        self.level.setObjectName("level")
        self.signal = label("", "muted")
        self.start = button("●  Начать тестовую запись", self._start, primary=True)
        self.stop = button("Остановить", app.stop_recording)
        self.text = label("", "muted", wrap=True)
        self.text.setMinimumHeight(40)
        if choose:
            card = Card("Устройство ввода")
            card.add(row(self.choice, button("Обновить", lambda: self.fill(True))))
            card.body.itemAt(1).layout().setStretch(0, 1)
            layout.addWidget(card)
        if record:
            card = Card("Проверка микрофона")
            card.add(label("Нажмите кнопку и произнесите короткую фразу.", "muted"))
            card.add(row(label("Уровень входящего сигнала"), None, self.signal), self.level)
            card.add(row(self.start, self.stop, None), self.text)
            layout.addWidget(card)
        layout.addWidget(self.none)
        app.status_changed.connect(self._status)
        self.tested = False
        self._testing = self._found = False

    def fill(self, refresh: bool = False) -> None:
        """List the devices."""
        names = audio.microphones(refresh and not self.app.recording)
        self.choice.fill([("", "По умолчанию"), *((n, n) for n in names)], self.app.settings["microphone"])
        self.none.setVisible(not names)
        self._found = bool(names)
        if not self._testing and not self.tested:
            ready = self.app.engine.model_ready
            self.text.setText(
                "Результат тестовой записи появится здесь."
                if ready
                else "Модель ещё не загружена, поэтому проверится только микрофон: слышит ли он вас."
            )
        self._status()

    def _start(self) -> None:
        self._testing = self.app.start_recording(self._done)
        self.text.setText(
            "Говорите… Затем нажмите «Остановить»."
            if self._testing
            else "Микрофон не включился. Проверьте подключение и доступ: Параметры Windows → Конфиденциальность → Микрофон."
        )
        self._status()

    def _done(self, text: str, note: str) -> None:
        self._testing, self.tested = False, True
        self.text.setText(text or note or "Речь не распознана. Проверьте микрофон и повторите.")

    def _status(self) -> None:
        if not self.isVisible():
            return
        recording, level = self.app.recording, self.app.recorder.level
        self.level.setValue(round(100 * level))
        self.signal.setText(("Сигнал обнаружен" if level > audio.HEARD else "Тихо") if recording else "")
        self.stop.setEnabled(recording)
        self.start.setEnabled(self._found and not recording and not self._testing)
        if self._testing and not recording:
            self.text.setText("Загрузка модели…" if self.app.status == "loading" else "Распознавание…")

    def hide_test(self) -> None:
        """Stop a test that was left running."""
        if self._testing and self.app.recording:
            self.app.stop_recording()


class MicrophonePage(SettingsPage):
    """Input device."""

    def __init__(self, app):
        super().__init__(app, "Микрофон")
        self.test = MicrophoneTest(app)
        self.body.addWidget(self.test)
        self.body.addStretch(1)

    def shown(self) -> None:
        """Look for devices."""
        self.test.fill()

    def hidden(self) -> None:
        """Turn the microphone off."""
        self.test.hide_test()


class AboutPage(SettingsPage):
    """Version and updates."""

    def __init__(self, app, show_news):
        super().__init__(app, "О программе")
        card = Card(spacing=6)
        picture = label()
        picture.setPixmap(theme.app_icon().pixmap(64, 64))
        for widget in (
            picture,
            label(APP_NAME, "big"),
            label("Офлайн-распознавание речи", "muted"),
            label(f"Версия {VERSION}", "pill"),
        ):
            card.body.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
        self.body.addWidget(card)

        card = self.group("Обновления")
        self.state = label("Загружаются только изменённые файлы. Модель не скачивается заново.", "muted", wrap=True)
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        self.bar.hide()
        self.check = button("Проверить обновления", self._check, primary=True)
        self.get = button("Обновить", app.updater.download, primary=True)
        self.get.hide()
        self.stop = button("Остановить", app.updater.cancel)
        self.stop.hide()
        news = button("Что нового", lambda: show_news(updater.changelog()))
        hint = "Программа только читает номер новой версии с GitHub"
        self.toggle(card, "check_updates", "Проверять обновления раз в день", hint)
        card.add(self.state, self.bar, row(self.check, self.get, self.stop, news, None))
        credits = (
            "Модель GigaAM Multilingual v2 (MIT) · Silero VAD (MIT) · ONNX Runtime (MIT) · Qt (LGPL) · FFmpeg (LGPL)"
        )
        self.body.addWidget(label(credits, "muted", wrap=True))
        self.body.addStretch(1)
        app.updater.found.connect(self._found)
        app.updater.up_to_date.connect(lambda: self._show(f"Установлена последняя версия {VERSION}"))
        app.updater.progress.connect(self._progress)
        app.updater.failed.connect(self._failed)
        app.updater.ready.connect(lambda _: self._show("Обновление загружено, программа перезапустится"))

    def _check(self) -> None:
        if self.app.updater.folder is None:
            self._show("Обновления работают только в установленной программе")
            return
        self.app.check_updates()
        self._show("Проверка…")
        self.check.setEnabled(False)

    def _show(self, text: str, downloading: bool = False) -> None:
        self.state.setText(text)
        self.bar.setVisible(downloading)
        self.stop.setVisible(downloading)
        waiting = self.app.updater.update is not None and not downloading
        self.get.setVisible(waiting)
        self.check.setVisible(not waiting and not downloading)
        self.check.setEnabled(True)

    def _found(self, update) -> None:
        self._show(f"Доступна версия {update.version}: загрузить нужно {megabytes(update.size)}")

    def _progress(self, done: float, total: float) -> None:
        self.bar.setValue(round(1000 * done / max(1, total)))
        self._show(f"Загрузка обновления: {megabytes(done)} из {megabytes(total)}", downloading=True)

    def _failed(self, message: str) -> None:
        self._show(message or "Загрузка остановлена")
