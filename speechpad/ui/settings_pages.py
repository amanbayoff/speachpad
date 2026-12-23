"""Pages with settings: general, system, commands, microphone, about."""

import logging

import psutil
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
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
from speechpad.text.commands import ACTIONS
from speechpad.ui import theme
from speechpad.ui.widgets import Card, Choice, HotkeyEdit, Page, Toggle, button, label, restyle, row

log = logging.getLogger(__name__)
COMMAND_LANGUAGES = [("uz", "Узбекский"), ("ru", "Русский"), ("kk", "Казахский")]
KEEP = [(1, "1 день"), (7, "7 дней"), (30, "30 дней"), (90, "90 дней"), (0, "Всегда")]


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


class GeneralPage(Page):
    """Languages and behaviour."""

    def __init__(self, app):
        super().__init__("Основные настройки")
        self.app = app
        card = Card("Языки распознавания")
        search = QLineEdit(placeholderText="Поиск языка…", clearButtonEnabled=True)
        search.textChanged.connect(self._filter)
        self.grid = QGridLayout()
        self.boxes: dict[str, QCheckBox] = {}
        for code, name in LANGUAGES.items():
            box = QCheckBox(f"{name} ({code})")
            box.clicked.connect(lambda _, c=code: self._language(c))
            self.boxes[code] = box
        hint = "Отмечайте только нужные языки. Модель считает это подсказкой: речь на другом языке она тоже может записать."
        card.add(search, self.grid, label(hint, "muted", wrap=True))
        self.body.addWidget(card)
        self._filter("")

        s, change = app.settings, app.change
        card = Card()
        self.auto = Toggle(s["auto_language"], lambda on: change(auto_language=on))
        card.setting("Автоматическое определение языка", self.auto, "Среди отмеченных языков")
        alphabets = [
            ("old", "Старая латиница (oʻ gʻ sh ch)"),
            ("new", "Новая латиница (ö ğ ş ç)"),
            ("cyrillic", "Кириллица"),
        ]
        self.alphabet = Choice(alphabets, s["uz_alphabet"], lambda v: change(uz_alphabet=v), 240)
        card.setting("Алфавит узбекского языка", self.alphabet)
        self.key_error = label("", "error")
        self.key_error.hide()
        self.key = hotkey_field(app, self.key_error)
        card.setting("Глобальная клавиша", self.key, "Одно нажатие включает запись, второе останавливает")
        card.add(self.key_error)
        outputs = [("e2e", "Текст с пунктуацией"), ("raw", "Сырой текст")]
        self.output = Choice(outputs, s["output"], lambda v: change(output=v), 240)
        card.setting("Режим вывода", self.output)
        self.body.addWidget(card)

        card = Card()
        self.indicator = Toggle(s["indicator"], lambda on: change(indicator=on))
        card.setting("Индикатор записи на экране", self.indicator)
        self.sound = Toggle(s["sound"], lambda on: change(sound=on))
        card.setting("Звуковой сигнал", self.sound)
        self.tray = Toggle(s["close_to_tray"], lambda on: change(close_to_tray=on))
        card.setting("Сворачивать в трей при закрытии", self.tray)
        card.setting("Язык интерфейса", label("Русский", "pill"))
        themes = [("system", "Системная"), ("light", "Светлая"), ("dark", "Тёмная")]
        self.theme = Choice(themes, s["theme"], lambda v: change(theme=v))
        card.setting("Тема", self.theme)
        self.body.addWidget(card)
        self.body.addStretch(1)
        app.settings_changed.connect(self.refresh)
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
        s = self.app.settings
        for code, box in self.boxes.items():
            box.setChecked(code in s["languages"])
        for toggle, name in (
            (self.auto, "auto_language"),
            (self.indicator, "indicator"),
            (self.sound, "sound"),
            (self.tray, "close_to_tray"),
        ):
            toggle.blockSignals(True)
            toggle.setChecked(s[name])
            toggle.blockSignals(False)
        self.alphabet.select(s["uz_alphabet"])
        self.output.select(s["output"])
        self.theme.select(s["theme"])
        self.key.show_value(s["hotkey"])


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
            self.state.setText("Загружено" if ready else f"Не загружено · {megabytes(self.pack.size)}")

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


class SystemPage(Page):
    """Memory, device, model files, log."""

    def __init__(self, app):
        super().__init__("Система")
        self.app = app
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.meters = []
        for title in ("Оперативная память", "Видеопамять"):
            card = Card(spacing=5)
            value, bar, note = label("", "big"), QProgressBar(textVisible=False, maximum=100), label("", "muted")
            card.add(label(title, "muted"), value, bar, note)
            cards.addWidget(card, 1)
            self.meters.append((value, bar, note))
        self.body.addLayout(cards)
        self._timer = QTimer(self, interval=1500, timeout=self._measure)

        card = Card("Модели")
        self.packs = [
            PackRow(app, packs.BASE, "Нужна для работы. После загрузки интернет не требуется."),
            PackRow(
                app, packs.GPU, "Необязательно. Для видеокарт NVIDIA с памятью от 4 ГБ: полная точность и скорость."
            ),
        ]
        card.add(*self.packs)
        self.body.addWidget(card)

        s, change = app.settings, app.change
        card = Card()
        self.device = Choice(
            [("auto", "Авто"), ("cpu", "CPU"), ("gpu", "GPU")], s["device"], lambda v: change(device=v)
        )
        card.setting("Устройство распознавания", self.device, "Авто: видеокарта, если она подходит, иначе процессор")
        loads = [("start", "Сразу"), ("first", "При первой записи")]
        self.load = Choice(loads, s["load"], lambda v: change(load=v))
        card.setting("Загрузка модели в память", self.load)
        unloads = [(5, "5 минут"), (15, "15 минут"), (30, "30 минут"), (0, "Никогда")]
        self.unload = Choice(unloads, s["unload_minutes"], lambda v: change(unload_minutes=v))
        card.setting("Выгружать модель без работы через", self.unload)
        self.ram = Toggle(s["ram_unload"], self._ram)
        card.setting("Выгрузка при заполнении RAM", self.ram)
        self.percent = QSlider(Qt.Orientation.Horizontal, minimum=50, maximum=98, value=s["ram_percent"])
        self.percent.setFixedWidth(160)
        self.percent.setAccessibleName("Порог заполнения RAM")
        self.percent_text = label("", "pill")
        self.percent.valueChanged.connect(lambda v: self.percent_text.setText(f"{v} %"))
        self.percent.sliderReleased.connect(lambda: change(ram_percent=self.percent.value()))
        self.percent.actionTriggered.connect(lambda _: QTimer.singleShot(0, self._percent))
        holder = QWidget()
        inner = row(self.percent, self.percent_text)
        inner.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(inner)
        card.setting("Порог заполнения RAM", holder)
        self.games = Toggle(s["free_gpu_fullscreen"], lambda on: change(free_gpu_fullscreen=on))
        card.setting("Освобождать GPU в играх и полноэкранных приложениях", self.games)
        self.bench = label("", "muted", wrap=True)
        self.test = button("Тест скорости", self._bench)
        card.add(row(button("Освободить память сейчас", app.free_memory, primary=True), self.test, None), self.bench)
        self.body.addWidget(card)

        card = Card()
        self.audio_days = Choice(KEEP, s["audio_days"], lambda v: change(audio_days=v))
        card.setting("Срок хранения аудио", self.audio_days)
        self.text_days = Choice(KEEP, s["text_days"], lambda v: change(text_days=v))
        card.setting("Срок хранения текста", self.text_days)
        card.setting("Журнал системы", button("Открыть журнал", self._log))
        self.body.addWidget(card)
        self.body.addStretch(1)
        app.engine.bench.connect(self._bench_done)
        app.engine.failed.connect(lambda *_: self.test.setEnabled(True))
        app.settings_changed.connect(self.refresh)
        self.refresh()

    def _ram(self, on: bool) -> None:
        self.app.change(ram_unload=on)

    def _percent(self) -> None:
        if not self.percent.isSliderDown() and self.percent.value() != self.app.settings["ram_percent"]:
            self.app.change(ram_percent=self.percent.value())

    def refresh(self) -> None:
        """Show the settings."""
        s = self.app.settings
        self.device.select(s["device"])
        self.load.select(s["load"])
        self.unload.select(s["unload_minutes"])
        self.audio_days.select(s["audio_days"])
        self.text_days.select(s["text_days"])
        for toggle, name in ((self.ram, "ram_unload"), (self.games, "free_gpu_fullscreen")):
            toggle.blockSignals(True)
            toggle.setChecked(s[name])
            toggle.blockSignals(False)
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
        if not packs.installed(packs.BASE):
            self.app.model_needed.emit()
            return
        self.test.setEnabled(False)
        self.bench.setText("Идёт тест…")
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

    def _log(self) -> None:
        dialog = QDialog(self, windowTitle="Журнал системы")
        dialog.resize(760, 480)
        view = QPlainTextEdit(readOnly=True)
        path = data_dir() / "speechpad.log"
        if path.exists():
            view.setPlainText("\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-1000:]))
        view.moveCursor(view.textCursor().MoveOperation.End)
        folder = button("Открыть папку", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir()))))
        layout = QVBoxLayout(dialog)
        layout.addWidget(view)
        layout.addLayout(row(folder, None, button("Закрыть", dialog.accept)))
        dialog.exec()


class EntryDialog(QDialog):
    """Edits one row of a table."""

    def __init__(self, parent, title: str, fields: list[tuple[str, str, object, list | None]]):
        super().__init__(parent, windowTitle=title)
        self.setMinimumWidth(420)
        form = QFormLayout(self)
        form.setSpacing(12)
        self.fields = {}
        for key, name, value, items in fields:
            field = Choice(items, value, lambda _: None) if items else QLineEdit(value)
            self.fields[key] = field
            form.addRow(name, field)
        self.error = label("Заполните все поля", "error")
        self.error.hide()
        form.addRow(self.error)
        save = button("Сохранить", self._save, primary=True)
        save.setDefault(True)
        form.addRow(row(None, button("Отмена", self.reject), save))

    def values(self) -> dict:
        """Return the entered values."""
        return {k: f.currentData() if isinstance(f, Choice) else f.text().strip() for k, f in self.fields.items()}

    def _save(self) -> None:
        if all(self.values().values()):
            self.accept()
            return
        self.error.show()
        for field in self.fields.values():
            if isinstance(field, QLineEdit):
                restyle(field, error=not field.text().strip())


class CommandsPage(Page):
    """Voice commands and the personal dictionary."""

    def __init__(self, app):
        super().__init__("Команды и словарь")
        self.app = app
        s = app.settings
        card = Card()
        self.enabled = Toggle(s["commands_enabled"], lambda on: (app.change(commands_enabled=on), self.refresh()))
        hint = "Знаки и переносы работают внутри фразы. «Отменить ввод» и «Копировать» — только если сказаны отдельно."
        card.setting("Голосовые команды", self.enabled, hint)
        self.chips = {}
        for code, name in COMMAND_LANGUAGES:
            chip = QPushButton(name, checkable=True)
            chip.setObjectName("chip")
            chip.clicked.connect(self._languages)
            self.chips[code] = chip
        self.add_command = button("＋ Добавить", lambda: self._edit("commands", None))
        card.add(row(*self.chips.values(), None, self.add_command))
        self.commands = self._table(["Фраза", "Действие", "Язык"])
        card.add(self.commands)
        self.body.addWidget(card)
        card = Card()
        add_word = button("＋ Добавить слово", lambda: self._edit("dictionary", None))
        card.add(row(label("Личный словарь", "cardTitle"), None, add_word))
        self.words = self._table(["Как распознаётся", "Правильное написание"])
        card.add(self.words)
        self.body.addWidget(card)
        self.body.addStretch(1)
        app.settings_changed.connect(self.refresh)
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
        s = self.app.settings
        self.enabled.blockSignals(True)
        self.enabled.setChecked(s["commands_enabled"])
        self.enabled.blockSignals(False)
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
        if key == "commands":
            old = rows[index] if index is not None else {"phrase": "", "action": "newline", "lang": "all"}
            fields = [
                ("phrase", "Фраза", old["phrase"], None),
                ("action", "Действие", old["action"], list(ACTIONS.items())),
                ("lang", "Язык", old["lang"], [("all", "Все"), *COMMAND_LANGUAGES]),
            ]
        else:
            old = rows[index] if index is not None else {"heard": "", "write": ""}
            fields = [
                ("heard", "Как распознаётся", old["heard"], None),
                ("write", "Правильное написание", old["write"], None),
            ]
        dialog = EntryDialog(self, "Изменить" if index is not None else "Добавить", fields)
        if dialog.exec():
            if index is None:
                rows.append(dialog.values())
            else:
                rows[index] = dialog.values()
            self.app.change(**{key: rows})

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
        self.text = label("Результат тестовой записи появится здесь.", "muted", wrap=True)
        self.text.setMinimumHeight(40)
        if choose:
            card = Card("Устройство ввода")
            card.add(row(self.choice, button("Обновить", lambda: self.fill(True))), self.none)
            card.body.itemAt(1).layout().setStretch(0, 1)
            layout.addWidget(card)
        if record:
            card = Card("Проверка микрофона")
            card.add(label("Нажмите кнопку и произнесите короткую фразу.", "muted"))
            card.add(row(label("Уровень входящего сигнала"), None, self.signal), self.level)
            card.add(row(self.start, self.stop, None), self.text)
            layout.addWidget(card)
        app.status_changed.connect(self._status)
        self.tested = False
        self._testing = False

    def fill(self, refresh: bool = False) -> None:
        """List the devices."""
        names = audio.microphones(refresh and not self.app.recording)
        self.choice.fill([("", "По умолчанию"), *((n, n) for n in names)], self.app.settings["microphone"])
        self.none.setVisible(not names)
        self.start.setEnabled(bool(names))
        self._status()

    def _start(self) -> None:
        self._testing = self.app.start_recording(self._done)
        if self._testing:
            self.text.setText("Говорите…")

    def _done(self, text: str) -> None:
        self._testing, self.tested = False, bool(text)
        self.text.setText(text or "Речь не распознана. Проверьте микрофон и повторите.")

    def _status(self) -> None:
        if not self.isVisible():
            return
        recording, level = self.app.recording, self.app.recorder.level
        self.level.setValue(round(100 * level))
        self.signal.setText(("Сигнал обнаружен" if level > 0.25 else "Тихо") if recording else "")
        self.stop.setEnabled(recording)
        self.start.setEnabled(not recording and not self._testing)
        if self._testing and not recording:
            self.text.setText("Загрузка модели…" if self.app.status == "loading" else "Распознавание…")

    def hide_test(self) -> None:
        """Stop a test that was left running."""
        if self._testing and self.app.recording:
            self.app.stop_recording()


class MicrophonePage(Page):
    """Input device."""

    def __init__(self, app):
        super().__init__("Настройки микрофона")
        self.test = MicrophoneTest(app)
        self.body.addWidget(self.test)
        self.body.addStretch(1)

    def shown(self) -> None:
        """Look for devices."""
        self.test.fill()

    def hidden(self) -> None:
        """Turn the microphone off."""
        self.test.hide_test()


class AboutPage(Page):
    """Version, updates, export of the settings."""

    def __init__(self, app, show_news):
        super().__init__("О программе")
        self.app = app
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

        card = Card("Обновления")
        self.state = label("Загружаются только изменённые файлы. Модель не скачивается заново.", "muted", wrap=True)
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        self.bar.hide()
        self.check = button("Проверить обновления", self._check, primary=True)
        self.get = button("Обновить", app.updater.download, primary=True)
        self.get.hide()
        self.stop = button("Остановить", app.updater.cancel)
        self.stop.hide()
        news = button("Что нового", lambda: show_news(updater.changelog()))
        self.auto = Toggle(app.settings["check_updates"], lambda on: app.change(check_updates=on))
        card.setting(
            "Проверять обновления раз в день", self.auto, "Программа только читает номер новой версии с GitHub"
        )
        card.add(self.state, self.bar, row(self.check, self.get, self.stop, news, None))
        self.body.addWidget(card)

        card = Card("Настройки приложения")
        card.add(label("Сохраните настройки в файл или восстановите их из резервной копии.", "muted", wrap=True))
        self.error = label("", "error")
        self.error.hide()
        buttons = row(
            button("Экспорт настроек", self._export, primary=True), button("Импорт настроек", self._import), None
        )
        card.add(buttons, self.error)
        self.body.addWidget(card)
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
