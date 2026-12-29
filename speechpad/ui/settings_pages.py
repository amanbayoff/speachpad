"""The section "Настройки": one page for each category."""

import logging

import psutil
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSlider,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from speechpad import APP_NAME, VERSION, ai, audio, packs, updater, wake_words
from speechpad.app import megabytes
from speechpad.engine.gpu import gpu_info, gpu_problem
from speechpad.i18n import UI_LANGUAGES, tr
from speechpad.languages import LANGUAGES
from speechpad.paths import data_dir, models_folder
from speechpad.smart import markup, prompts, service
from speechpad.smart.engine import MIN_WORDS
from speechpad.text import snippets
from speechpad.ui import theme
from speechpad.ui.dialogs import confirm
from speechpad.ui.frame import Dialog
from speechpad.ui.widgets import Card, Choice, HotkeyEdit, Page, Toggle, button, label, restyle, row, write
from speechpad.win import autostart, secret

log = logging.getLogger(__name__)
KEEP = [(1, "1 день"), (7, "7 дней"), (30, "30 дней"), (90, "90 дней"), (0, "Всегда")]
OUTPUTS = [("e2e", "Текст с пунктуацией"), ("raw", "Сырой текст")]
HOTKEY_MODES = [("toggle", "Нажать и ещё раз нажать"), ("hold", "Удерживать, пока говорю")]


def hotkey_field(app, error, slot: str = "hotkey") -> HotkeyEdit:
    """Create the field of a hotkey; `error` is a label for problems."""
    field = HotkeyEdit(app.key(slot))
    field.started = app.hotkey.unregister  # None of our hotkeys may fire while a new one is chosen.
    field.finished = app.register_hotkeys

    def captured(text: str) -> None:
        problem = app.set_hotkey(text, slot)
        field.show_value(app.key(slot))
        error.setText(problem)
        error.setVisible(bool(problem))
        restyle(field, error=bool(problem))
        app.register_hotkeys()

    field.captured.connect(captured)
    return field


class SettingsPage(Page):
    """A category of the settings. Its controls follow the settings by themselves."""

    def __init__(self, app, title: str):
        super().__init__(title, tr("Настройки"))
        self.app = app
        self._controls: list[tuple[str, Toggle | Choice]] = []
        app.settings_changed.connect(self.refresh)

    def toggle(self, card: Card, key: str, title: str, hint: str) -> Toggle:
        """Add a switch for a setting."""
        return self._add(
            card, key, title, hint, Toggle(self.app.settings[key], lambda on: self.app.change(**{key: on}))
        )

    def choice(self, card: Card, key: str, title: str, items: list, hint: str) -> Choice:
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
    """What happens around a recording."""

    def __init__(self, app):
        super().__init__(app, tr("Диктовка"))
        card = self.group(tr("Запись"))
        self.choice(
            card,
            "hotkey_mode",
            tr("Способ записи"),
            [(key, tr(title)) for key, title in HOTKEY_MODES],
            tr("Удерживать: запись идёт, пока клавиша нажата, и текст вставляется, когда вы её отпустите"),
        )
        self.toggle(
            card,
            "escape_cancels",
            tr("Отмена клавишей Esc"),
            tr("Во время записи Esc останавливает её, текст не вставляется"),
        )
        card = self.group(tr("Подсказки во время записи"))
        self.toggle(card, "indicator", tr("Индикатор записи"), tr("Маленькая панель внизу экрана, её можно перетащить"))
        self.preview = self.toggle(
            card,
            "preview",
            tr("Текст во время речи"),
            tr(
                "Серый черновик в индикаторе. Он может меняться; вставляется только итоговый текст после записи. "
                "На слабом компьютере при первой установке он выключен"
            ),
        )
        card = self.group(tr("Вставка текста"))
        self.toggle(card, "add_space", tr("Пробел после текста"), tr("Следующая фраза не слипнется с предыдущей"))
        self.toggle(
            card,
            "restore_clipboard",
            tr("Возвращать буфер обмена"),
            tr("После вставки в буфере снова то, что вы копировали. Если выключить, в нём останется текст диктовки"),
        )
        self.body.addStretch(1)
        self.refresh()

    def refresh(self) -> None:
        """Show the settings."""
        super().refresh()
        self.preview.setEnabled(self.app.settings["indicator"])


class HotkeysPage(SettingsPage):
    """All global hotkeys. Windows itself watches them, so they cost nothing while the program is idle."""

    def __init__(self, app):
        super().__init__(app, tr("Горячие клавиши"))
        self.keys: dict[str, HotkeyEdit] = {}
        self.offs: dict[str, QPushButton] = {}
        hint = tr("Работают в любой программе. Щёлкните по полю и нажмите клавиши.")
        self.body.addWidget(label(hint, "muted", wrap=True))
        card = self.group(tr("Основная клавиша"))
        self._key(card, "hotkey", tr("Начать и закончить запись"), tr("Язык и текст — как в общих настройках"))
        card = self.group(tr("Меню"))
        self._key(
            card,
            "hotkey_menu",
            tr("Открыть меню"),
            tr("Все действия в одном месте, в любой программе. Состав меню — на странице «Меню»"),
        )
        card = self.group(tr("Вторая клавиша записи"))
        self._key(
            card, "hotkey2", tr("Запись на другом языке"), tr("Например, основная клавиша — узбекский, эта — русский")
        )
        languages = [("auto", tr("Авто")), *((code, tr(name)) for code, name in LANGUAGES.items())]
        self.second = [
            self.choice(
                card, "hotkey2_language", tr("Язык второй клавиши"), languages, tr("На нём вы будете говорить")
            ),
            self.choice(
                card,
                "hotkey2_output",
                tr("Текст второй клавиши"),
                [("", tr("Как в общих настройках")), *((key, tr(title)) for key, title in OUTPUTS)],
                tr("Сырой текст — слова без знаков и заглавных букв"),
            ),
        ]
        card = self.group(tr("Повторная вставка"))
        self._key(
            card,
            "hotkey_paste",
            tr("Вставить последний текст ещё раз"),
            tr("Удобно, если текст попал не в то окно"),
        )
        card = self.group(tr("Выделенный текст"))
        hint = tr(
            "Выделите текст в любой программе и нажмите клавишу: он изменится на месте. В терминале и в таблицах это "
            "не работает. Вернуть прежний текст можно через Ctrl+Z."
        )
        card.add(label(hint, "muted", wrap=True))
        self._key(
            card,
            "smart_selected_hotkey",
            tr("Отформатировать"),
            tr("Знаки, абзацы и списки. Слова не меняются, интернет не нужен. Нужна модель форматирования"),
        )
        self._key(
            card,
            "hotkey_alphabet",
            tr("Сменить алфавит"),
            tr("Узбекская кириллица станет латиницей, а латиница — кириллицей"),
        )
        self._key(
            card,
            "hotkey_case",
            tr("Сменить регистр"),
            tr("Как Shift+F3 в Word: строчные, как в предложении, ПРОПИСНЫЕ"),
        )
        self.body.addStretch(1)
        self.refresh()

    def _key(self, card: Card, slot: str, title: str, hint: str) -> None:
        error = label("", "error", wrap=True)
        error.hide()
        field = hotkey_field(self.app, error, slot)
        self.keys[slot] = field
        holder = QWidget()
        items = [field]
        if slot != "hotkey":  # The main one cannot be missing.
            off = button(tr("Отключить"), lambda: self._off(slot, error))
            self.offs[slot] = off
            items.insert(0, off)
        inner = row(*items)
        inner.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(inner)
        card.setting(title, holder, hint)
        field.setAccessibleName(title)
        card.add(error)

    def _off(self, slot: str, error) -> None:
        error.hide()
        restyle(self.keys[slot], error=False)
        self.app.drop_hotkey(slot)

    def refresh(self) -> None:
        """Show the settings."""
        super().refresh()
        for slot, field in self.keys.items():
            field.show_value(self.app.settings[slot])
        for slot, off in self.offs.items():
            off.setVisible(bool(self.app.settings[slot]))
        for control in self.second:
            control.setEnabled(bool(self.app.settings["hotkey2"]))


class LookPage(SettingsPage):
    """Theme, start with Windows, tray."""

    def __init__(self, app):
        super().__init__(app, tr("Вид и запуск"))
        card = self.group(tr("Оформление"))
        self.choice(
            card,
            "ui_language",
            tr("Язык интерфейса"),
            list(UI_LANGUAGES.items()),
            tr("Язык окон и сообщений. На язык распознавания он не влияет"),
        )
        self.choice(
            card,
            "theme",
            tr("Тема"),
            [("system", tr("Как в Windows")), ("light", tr("Светлая")), ("dark", tr("Тёмная"))],
            tr("Цвета окон программы"),
        )
        card = self.group(tr("Запуск"))
        self.autostart = Toggle(autostart.enabled(), self._autostart)
        self.autostart.setEnabled(autostart.available())
        card.setting(
            tr("Запускать вместе с Windows"), self.autostart, tr("Программа сразу ждёт клавишу и не открывает окно")
        )
        self.toggle(
            card, "close_to_tray", tr("Сворачивать в трей при закрытии"), tr("Клавиша записи продолжает работать")
        )
        self.body.addStretch(1)

    def shown(self) -> None:
        """The task manager may have changed the start in the meantime."""
        self.autostart.select(autostart.enabled())

    def _autostart(self, on: bool) -> None:
        if not autostart.switch(on):
            self.autostart.select(not on)
            self.app.notice.emit(tr("Windows не разрешила изменить автозапуск"), "error")


class StoragePage(SettingsPage):
    """What is kept on the disk and for how long."""

    def __init__(self, app):
        super().__init__(app, tr("Хранение данных"))
        card = self.group(tr("История"))
        self.toggle(
            card,
            "save_history",
            tr("Сохранять историю"),
            tr("Если выключить, новые тексты и аудио не записываются на диск. Считаются только слова"),
        )
        keep = [(days, tr(title)) for days, title in KEEP]
        self.choice(
            card, "audio_days", tr("Срок хранения аудио"), keep, tr("Более старые записи голоса удаляются сами")
        )
        self.choice(card, "text_days", tr("Срок хранения текста"), keep, tr("Вместе с текстом удаляется и его аудио"))
        self.clear = clear_button(app, self)
        card.setting(tr("Удалить все тексты и аудио"), self.clear, tr("Статистика слов сохранится"))
        self.used = label("", "muted")
        card.add(self.used)
        card = self.group(tr("Настройки приложения"))
        buttons = QWidget()
        inner = row(button(tr("Экспорт"), self._export), button(tr("Импорт"), self._import))
        inner.setContentsMargins(0, 0, 0, 0)
        buttons.setLayout(inner)
        card.setting(
            tr("Резервная копия настроек"), buttons, tr("Сохраните настройки в файл или восстановите их из файла")
        )
        self.error = label("", "error")
        self.error.hide()
        card.add(self.error)
        card.setting(tr("Журнал системы"), button(tr("Открыть журнал"), self._log), tr("Помогает найти причину ошибки"))
        self.body.addStretch(1)
        app.history_changed.connect(self._changed)

    def _changed(self) -> None:
        if self.isVisible():
            self.shown()

    def shown(self) -> None:
        """Count what is stored."""
        texts, files, size = self.app.history.size()
        self.used.setText(
            tr("Сейчас хранится: текстов {texts}, аудио {files}", texts=texts, files=files)
            + (f" ({megabytes(size)})" if size else "")
        )
        self.clear.setEnabled(bool(texts or files))

    def _log(self) -> None:
        dialog = Dialog(self, tr("Журнал системы"), resizable=True)
        dialog.resize(820, 540)
        view = QPlainTextEdit(readOnly=True)
        path = data_dir() / "speechpad.log"
        if path.exists():
            view.setPlainText("\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-1000:]))
        view.moveCursor(view.textCursor().MoveOperation.End)
        folder = button(tr("Открыть папку"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir()))))
        dialog.body.addWidget(view, 1)
        dialog.body.addLayout(row(folder, None, button(tr("Закрыть"), dialog.accept)))
        dialog.exec()

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("Экспорт настроек"), "SpeechPad-settings.json", "JSON (*.json)")
        if path:
            try:
                self.app.settings.export_to(path)
            except OSError as error:
                self._error(tr("Файл не сохранён: {reason}", reason=error.strerror))
            else:
                self._error("")
                self.app.notice.emit(tr("Настройки сохранены"), "info")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Импорт настроек"), "", "JSON (*.json)")
        if path:
            try:
                self.app.import_settings(path)
            except ValueError as error:
                self._error(str(error))
            else:
                self._error("")
                self.app.notice.emit(tr("Настройки восстановлены"), "info")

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
        self.load = button(tr("Загрузить"), self._load, primary=True)
        self.stop = button(tr("Остановить"), app.installer.cancel)
        self.delete = button(tr("Удалить"), self._delete)
        for item in (self.load, self.delete):  # There are several rows: a screen reader must tell them apart.
            item.setAccessibleName(f"{item.text()}: {tr(pack.title)}")
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(label(tr(pack.title)))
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
        app.installer.finished.connect(self._finished)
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
            self.state.setText(
                tr("Загружено")
                if ready
                else tr("Не загружено · {megabytes}", megabytes=megabytes(packs.remaining(self.pack)))
            )

    def _finished(self, _key: str) -> None:
        self.refresh()

    def _load(self) -> None:
        self.error.setText("")
        self.app.installer.start(self.pack)
        self.bar.setMaximum(0)
        self.state.setText(tr("Подключение…"))
        self.refresh()

    def _delete(self) -> None:
        if self.pack is packs.WAKE:
            self.app.wake.stop()  # It holds the files open.
        elif self.pack is packs.SMART:
            self.app.stop_formatting()
        elif self.app.recording or self.app.engine.busy:
            self.app.notice.emit(tr("Сейчас идёт распознавание"), "info")
            return
        else:
            self.app.engine.unload(wait=True)  # It holds the files open.
        try:
            packs.remove(self.pack)
        except OSError:
            log.exception("Pack was not deleted")
            self.app.notice.emit(tr("Не все файлы удалены: они заняты другой программой"), "error")
        self.refresh()
        self.app.status_changed.emit()

    def _progress(self, key: str, done: float, total: float) -> None:
        if key != self.pack.key:
            return
        self.bar.setMaximum(1000)
        self.bar.setValue(round(1000 * done / total))
        finishing = done >= total
        self.state.setText(
            tr("Проверка файлов…")
            if finishing
            else tr("{megabytes} из {megabytes2}", megabytes=megabytes(done), megabytes2=megabytes(total))
        )

    def _failed(self, key: str, message: str) -> None:
        if key == self.pack.key:
            self.error.setText(message)
        self.refresh()


def model_rows(app) -> list[PackRow]:
    """The model for the processor, and the one for the video card where it can work."""
    best = packs.recommended()
    rows = []
    for pack, hint in (
        (packs.BASE, tr("Точная и быстрая. Для компьютеров с памятью от 4 ГБ.")),
        (
            packs.LITE,
            tr("Для самых слабых компьютеров с памятью от 2 ГБ: файл меньше, но работает медленнее."),
        ),
    ):
        rows.append(
            PackRow(app, pack, hint + (" " + tr("Рекомендуется для этого компьютера.") if pack is best else ""))
        )
    if packs.supported_gpu() or packs.installed(packs.GPU):
        rows.append(PackRow(app, packs.GPU, tr("Для видеокарт с памятью от 4 ГБ: быстрее, точность та же.")))
    return rows


class ModelsPage(SettingsPage):
    """Model files, device and memory."""

    def __init__(self, app):
        super().__init__(app, tr("Модели и память"))
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.meters = []
        for title in (tr("Оперативная память"), tr("Видеопамять")):
            card = Card(spacing=5)
            value, bar, note = label("", "big"), QProgressBar(textVisible=False, maximum=100), label("", "muted")
            card.add(label(title, "muted"), value, bar, note)
            cards.addWidget(card, 1)
            self.meters.append((value, bar, note))
        self._timer = QTimer(self, interval=1500, timeout=self._measure)

        s, change = app.settings, app.change
        card = self.group(tr("Модели распознавания"))
        self.packs = model_rows(app)
        card.add(label(tr("Достаточно одной модели. После загрузки интернет не требуется."), "muted", wrap=True))
        card.add(*self.packs)
        models = [(packs.BASE.key, tr("Обычная")), (packs.LITE.key, tr("Лёгкая"))]
        hint = tr("Если выбранная модель не загружена, работает другая")
        self.choice(card, "model", tr("Модель для процессора"), models, hint)
        devices = [("auto", tr("Авто")), ("cpu", tr("Процессор")), ("gpu", tr("Видеокарта"))]
        hint = tr("Авто: видеокарта, если её модель загружена и она свободна, иначе процессор")
        self.choice(card, "device", tr("Устройство распознавания"), devices, hint)
        self.bench = label("", "muted", wrap=True)
        self.bench.hide()
        self.test = button(tr("Начать тест"), self._bench)
        card.setting(tr("Тест скорости"), self.test, tr("Измеряет, как быстро этот компьютер распознаёт речь"))
        card.add(self.bench)

        self.body.addWidget(label(tr("Память"), "group"))
        self.body.addLayout(cards)
        card = Card()
        card.setting(
            tr("Освободить память сейчас"),
            button(tr("Освободить"), app.free_memory),
            tr("Модель загрузится снова при записи"),
        )
        loads = [("start", tr("При запуске программы")), ("first", tr("При первой записи"))]
        self.choice(
            card,
            "load",
            tr("Загрузка модели в память"),
            loads,
            tr("При запуске: первая диктовка быстрее, но память занята сразу"),
        )
        unloads = [(5, tr("Через 5 минут")), (15, tr("Через 15 минут")), (30, tr("Через 30 минут")), (0, tr("Никогда"))]
        self.choice(
            card,
            "unload_minutes",
            tr("Выгружать модель без работы"),
            unloads,
            tr("Если окно закрыто, закрывается и сама программа: клавиши и значок остаются"),
        )
        self.toggle(
            card, "free_gpu_fullscreen", tr("Освобождать видеокарту в играх"), tr("И в других полноэкранных программах")
        )
        self.toggle(
            card, "ram_unload", tr("Выгружать при нехватке памяти"), tr("Когда оперативная память заполнена до порога")
        )
        self.percent = QSlider(Qt.Orientation.Horizontal, minimum=50, maximum=98, value=s["ram_percent"])
        self.percent.setFixedWidth(160)
        self.percent.setAccessibleName(tr("Порог заполнения памяти"))
        self.percent_text = label("", "pill")
        self.percent.valueChanged.connect(lambda v: self.percent_text.setText(f"{v} %"))
        self.percent.sliderReleased.connect(lambda: change(ram_percent=self.percent.value()))
        self.percent.actionTriggered.connect(lambda _: QTimer.singleShot(0, self._percent))
        holder = QWidget()
        inner = row(self.percent, self.percent_text)
        inner.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(inner)
        card.setting(tr("Порог заполнения памяти"), holder, tr("С какой заполненности памяти выгружать модель"))
        self.body.addWidget(card)
        self.body.addStretch(1)
        app.engine.bench.connect(self._bench_done)
        app.engine.failed.connect(self._bench_failed)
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
        self.meters[0][2].setText(
            tr(
                "Программа {megabytes}, модель {value}",
                megabytes=megabytes(own),
                value=megabytes(model) if model else tr("не в памяти"),
            )
        )
        info = gpu_info()
        value, bar, note = self.meters[1]
        if info is None:
            value.setText("—")
            bar.setValue(0)
            note.setText(tr("Видеокарта NVIDIA не найдена"))
        else:
            self._meter(1, info.used, info.total, 95)
            problem = gpu_problem(info) if self.app.engine.device != "gpu" else None
            note.setText(f"{info.name}. {problem}" if problem else info.name)
        value.setToolTip("" if info is None else tr("{giga} ГБ свободно", giga=giga(info.free)))

    def _meter(self, index: int, used: int, total: int, limit: int) -> None:
        value, bar, _ = self.meters[index]
        percent = round(100 * used / total)
        value.setText(tr("{value:.1f} / {value2:.0f} ГБ", value=used / 2**30, value2=total / 2**30).replace(".", ","))
        bar.setValue(percent)
        state = "high" if percent >= limit else "ok"
        if bar.property("state") != state:
            restyle(bar, state=state)

    def _bench(self) -> None:
        if not self.app.engine.model_ready:
            self.app.model_needed.emit()
            return
        self.test.setEnabled(False)
        self.bench.setText(tr("Идёт тест…"))
        self.bench.show()
        self.app.load_model()
        self.app.engine.run_bench()

    def _bench_failed(self, *_) -> None:
        self.test.setEnabled(True)

    def _bench_done(self, seconds: float, took: float, device: str, memory: float) -> None:
        self.test.setEnabled(True)
        name = tr("видеокарте") if device == "gpu" else tr("процессоре")
        text = tr(
            "{seconds:.0f} с речи распознано за {took:.2f} с на {name}: быстрее речи в {value:.0f} раз; загрузка модели {load_seconds:.1f} с, память {megabytes}",
            seconds=seconds,
            took=took,
            name=name,
            value=seconds / took,
            load_seconds=self.app.engine.load_seconds,
            megabytes=megabytes(memory),
        )
        self.bench.setText(text.replace(".", ","))


def clear_button(app, parent) -> QPushButton:
    """The button that deletes the whole history after a question."""

    def ask() -> None:
        texts, files, size = app.history.size()
        what = tr(
            "Будут удалены все тексты ({texts}) и аудиозаписи ({files}{value}).",
            texts=texts,
            files=files,
            value=", " + megabytes(size) if size else "",
        )
        if confirm(parent, tr("Очистить историю?"), what + tr(" Вернуть их будет нельзя."), tr("Удалить всё")):
            app.clear_history()

    result = button(tr("Очистить историю"), ask)
    result.setObjectName("danger")
    return result


class MicrophoneTest(QWidget):
    """Device list, level and a test recording. Used on the page and in the wizard."""

    def __init__(self, app, choose: bool = True, record: bool = True):
        super().__init__()
        self.app = app
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.choice = Choice([], None, lambda name: app.change(microphone=name))
        self.choice.setAccessibleName(tr("Устройство ввода"))
        self.none = label(tr("Микрофоны не найдены. Подключите устройство и обновите список."), "error", wrap=True)
        self.level = QProgressBar(textVisible=False, maximum=100)
        self.level.setObjectName("level")
        self.signal = label("", "muted")
        self.start = button(tr("●  Начать тестовую запись"), self._start, primary=True)
        self.stop = button(tr("Остановить"), app.stop_recording)
        self.text = label("", "muted", wrap=True)
        self.text.setMinimumHeight(40)
        if choose:
            card = Card(tr("Устройство ввода"))
            card.add(row(self.choice, button(tr("Обновить"), lambda: self.fill(True))))
            card.body.itemAt(1).layout().setStretch(0, 1)
            layout.addWidget(card)
        if record:
            card = Card(tr("Проверка микрофона"))
            card.add(label(tr("Нажмите кнопку и произнесите короткую фразу."), "muted"))
            card.add(row(label(tr("Уровень входящего сигнала")), None, self.signal), self.level)
            card.add(row(self.start, self.stop, None), self.text)
            layout.addWidget(card)
        layout.addWidget(self.none)
        app.status_changed.connect(self._status)
        app.recording_tick.connect(self._tick)
        self.tested = False
        self._testing = self._found = False

    def fill(self, refresh: bool = False) -> None:
        """List the devices."""
        names = audio.microphones(refresh and not self.app.recording)
        self.choice.fill([("", tr("По умолчанию")), *((n, n) for n in names)], self.app.settings["microphone"])
        self.none.setVisible(not names)
        self._found = bool(names)
        if not self._testing and not self.tested:
            ready = self.app.engine.model_ready
            self.text.setText(
                tr("Результат тестовой записи появится здесь.")
                if ready
                else tr("Модель ещё не загружена, поэтому проверится только микрофон: слышит ли он вас.")
            )
        self._status()

    def _start(self) -> None:
        self._testing = self.app.start_recording(self._done)
        self.text.setText(
            tr("Говорите… Затем нажмите «Остановить».")
            if self._testing
            else tr(
                "Микрофон не включился. Проверьте подключение и доступ: Параметры Windows → Конфиденциальность → Микрофон."
            )
        )
        self._status()

    def _done(self, text: str, note: str) -> None:
        self._testing, self.tested = False, True
        self.text.setText(text or note or tr("Речь не распознана. Проверьте микрофон и повторите."))

    def _status(self) -> None:
        if not self.isVisible():
            return
        recording = self.app.recording
        self._tick()
        self.stop.setEnabled(recording)
        self.start.setEnabled(self._found and not recording and not self._testing)
        if self._testing and not recording:
            self.text.setText(tr("Загрузка модели…") if self.app.status == "loading" else tr("Распознавание…"))

    def _tick(self) -> None:
        """Follow the voice."""
        if self.isVisible():
            level = self.app.recorder.level
            self.level.setValue(round(100 * level))
            heard = tr("Сигнал обнаружен") if level > audio.HEARD else tr("Тихо")
            write(self.signal, heard if self.app.recording else "")

    def hide_test(self) -> None:
        """Stop a test that was left running."""
        if self._testing and self.app.recording:
            self.app.stop_recording()


class MicrophonePage(SettingsPage):
    """Input device and the sounds around a recording."""

    def __init__(self, app):
        super().__init__(app, tr("Микрофон и звук"))
        self.test = MicrophoneTest(app)
        self.body.addWidget(self.test)
        card = self.group(tr("Звук во время записи"))
        self.toggle(card, "sound", tr("Звуковой сигнал"), tr("Короткий звук в начале и в конце записи"))
        self.toggle(
            card,
            "duck_audio",
            tr("Приглушать звук компьютера"),
            tr("Музыка и видео становятся тише, пока вы говорите, а потом громкость возвращается"),
        )
        levels = [(0, tr("Без звука")), (20, tr("Тихо, 20 %")), (50, tr("Наполовину, 50 %"))]
        self.level = self.choice(
            card, "duck_level", tr("Громкость во время записи"), levels, tr("Часть от вашей обычной громкости")
        )
        self.body.addStretch(1)
        self.refresh()

    def refresh(self) -> None:
        """Show the settings."""
        super().refresh()
        self.level.setEnabled(self.app.settings["duck_audio"])

    def shown(self) -> None:
        """Look for devices."""
        self.test.fill()

    def hidden(self) -> None:
        """Turn the microphone off."""
        self.test.hide_test()


class WakePage(SettingsPage):
    """The phrase that starts the program without hands."""

    def __init__(self, app):
        super().__init__(app, tr("Слово пробуждения"))
        card = self.group(tr("Голосовая активация"))
        self.toggle(
            card,
            "wake_enabled",
            tr("Слушать слово пробуждения"),
            tr("Микрофон слушает постоянно, всё на этом компьютере: в интернет ничего не отправляется"),
        )
        self.word = QComboBox(editable=True, insertPolicy=QComboBox.InsertPolicy.NoInsert)
        self.word.addItems(wake_words.PRESETS)
        self.word.setMinimumWidth(250)
        self.word.wheelEvent = lambda event: event.ignore()
        self.word.lineEdit().setMaxLength(wake_words.MAX_LENGTH)
        self.word.lineEdit().editingFinished.connect(self._word)
        self.word.activated.connect(self._word)
        card.setting(
            tr("Слово пробуждения"),
            self.word,
            tr("Выберите готовое или напишите своё английскими словами, например «Hey Computer»"),
        )
        self.problem = label("", "error", wrap=True)
        card.add(self.problem)

        card = self.group(tr("После пробуждения"))
        self.actions = {}
        for key, title, hint in (
            ("dictation", tr("Начать диктовку"), tr("Запись остановится сама, когда вы замолчите")),
            (
                "commands",
                tr("Голосовые команды"),
                tr("Без диктовки: выполняется только фраза, которая целиком является командой"),
            ),
            ("window", tr("Открыть окно"), tr("Показать окно программы")),
        ):
            box = Toggle(False, lambda _, k=key: self._actions(k))
            card.setting(title, box, hint)
            self.actions[key] = box

        card = self.group(tr("Модель"))
        card.add(PackRow(app, packs.WAKE, tr("Распознаёт только слово пробуждения, только на английском.")))
        self.body.addStretch(1)
        self.refresh()

    def _word(self, *_) -> None:
        text = " ".join(self.word.currentText().split())
        if text != self.app.settings["wake_word"] and not wake_words.problem(text):
            self.app.change(wake_word=text)
        else:
            self._check(text)

    def _check(self, text: str) -> None:
        problem = wake_words.problem(text) or self._unknown(text) or wake_words.warning(text)
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))

    @staticmethod
    def _unknown(text: str) -> str:
        """Ask the dictionary of the model, when it is downloaded."""
        if not packs.installed(packs.WAKE):
            return ""
        try:
            wake_words.keywords(text, wake_words.pieces(models_folder() / packs.WAKE.folder / "bpe.model"))
        except (ValueError, OSError) as error:
            return str(error)
        return ""

    def _actions(self, key: str) -> None:
        chosen = [k for k, box in self.actions.items() if box.isChecked()]
        if chosen:
            self.app.change(wake_actions=chosen)
        else:  # At least one action stays.
            self.actions[key].select(True)

    def refresh(self) -> None:
        """Show the settings."""
        super().refresh()
        self.word.setCurrentText(self.app.settings["wake_word"])
        self._check(self.app.settings["wake_word"])
        for key, box in self.actions.items():
            box.select(key in self.app.settings["wake_actions"])


class SmartPage(SettingsPage):
    """The offline formatting of dictated texts."""

    def __init__(self, app):
        super().__init__(app, tr("Умное форматирование"))
        hint = tr(
            "Небольшая языковая модель на вашем компьютере расставляет в продиктованном тексте знаки, абзацы, списки и "
            "заголовок. Интернет нужен только один раз, для загрузки модели. Проверено на узбекском, казахском и русском, "
            "другие языки не проверены. Тексты короче 25 слов вставляются как обычно."
        )
        self.body.addWidget(label(hint, "muted", wrap=True))
        if psutil.virtual_memory().total < service.WEAK_MEMORY:
            text = tr("На этом компьютере мало оперативной памяти: форматирование будет медленным.")
            self.body.addWidget(label(text, "error", wrap=True))

        card = self.group(tr("Модель"))
        self.pack = PackRow(app, packs.SMART, tr("Для форматирования нужна эта модель. Диктовка работает и без неё."))
        card.add(self.pack)

        card = self.group(tr("Когда форматировать"))
        self.always = self.toggle(
            card,
            "smart_always",
            tr("Всегда форматировать"),
            tr("Каждую диктовку от 25 слов. Текст вставляется позже: сначала его обрабатывает модель"),
        )
        error = label("", "error", wrap=True)
        error.hide()
        self.key = hotkey_field(app, error, "smart_hotkey")
        self.off = button(tr("Отключить"), self._off)
        holder = QWidget()
        inner = row(self.off, self.key)
        inner.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(inner)
        card.setting(
            tr("Клавиша записи с форматированием"), holder, tr("Обычная клавиша остаётся такой же быстрой, как раньше")
        )
        self.key.setAccessibleName(tr("Клавиша записи с форматированием"))
        card.add(error)
        self.error = error
        self.both = label(
            tr(
                "Включено и «Исправление ИИ». Для записи с форматированием работает только форматирование, без интернета."
            ),
            "muted",
            wrap=True,
        )
        card.add(self.both)

        card = self.group(tr("Как форматировать"))
        devices = [("auto", tr("Авто")), ("cpu", tr("Процессор")), ("gpu", tr("Видеокарта"))]
        hint = tr(
            "Авто: отдельная видеокарта, если в ней достаточно свободной памяти, иначе процессор. На настоящей "
            "видеокарте ещё не проверено"
        )
        self.choice(card, "smart_device", tr("Устройство форматирования"), devices, hint)
        self.device = label("", "muted", wrap=True)
        card.add(self.device)

        card = self.group(tr("Попробовать"))
        self.before = QPlainTextEdit(tabChangesFocus=True)
        self.before.setAccessibleName(tr("Текст до форматирования"))
        self.before.setPlainText(prompts.TRIAL.get(app.settings["ui_language"][:2], prompts.TRIAL["ru"]))
        self.before.setFixedHeight(110)
        self.after = QTextEdit(readOnly=True)
        self.after.setAccessibleName(tr("Текст после форматирования"))
        self.after.setPlaceholderText(tr("Здесь появится результат"))
        self.after.setFixedHeight(210)
        self.test = button(tr("Попробовать"), self._test, primary=True)
        self.stop = button(tr("Остановить"), self._stop)
        self.state = label("", "muted", wrap=True)
        card.add(self.before, row(self.test, self.stop, None), self.after, self.state)
        self.body.addStretch(1)
        self._asked = 0
        self._waiting = False
        app.formatter.done.connect(self._answer)
        app.formatter.state_changed.connect(self._show_device)
        app.installer.finished.connect(self._changed)
        app.status_changed.connect(self._show_state)
        self.refresh()

    def _off(self) -> None:
        self.error.hide()
        restyle(self.key, error=False)
        self.app.drop_hotkey("smart_hotkey")

    def _test(self) -> None:
        text = self.before.toPlainText().strip()
        if len(text.split()) < MIN_WORDS:
            self.state.setText(tr("Нужно не меньше 25 слов"))
            return
        self._waiting = True
        self.after.clear()
        self.state.setText(tr("Форматирование…"))
        self._asked = self.app.try_formatting(text)
        self._show_state()

    def _answer(self, number: int, outcome, why: str) -> None:
        if number != self._asked or not self._waiting:
            return
        self._waiting = False
        if outcome:
            self.after.setHtml(markup.to_html(outcome.blocks))
            place = outcome.device.name or tr("процессор")
            self.state.setText(
                tr("Готово за {seconds} с. Устройство: {device}", seconds=round(outcome.seconds, 1), device=place)
            )
        else:
            self.state.setText(tr("Не получилось: {reason}", reason=service.explain(why)))
        self._show_state()
        self._show_device()

    def _changed(self, _key: str = "") -> None:
        self.refresh()

    def _show_state(self) -> None:
        ready = service.ready()
        self.test.setEnabled(ready and not self._waiting)
        self.stop.setEnabled(self._waiting)
        self.always.setEnabled(ready or self.app.settings["smart_always"])

    def _show_device(self) -> None:
        formatter = self.app.formatter
        device = formatter.device or formatter.last_device
        if formatter.gpu_problem:
            reason = service.explain(formatter.gpu_problem)
            text = tr("Видеокарта отключена до перезапуска программы: {reason}. Работает процессор.", reason=reason)
        elif device is None:
            text = tr("Устройство станет известно после первой загрузки модели")
        else:
            text = tr("Сейчас работает: {device}", device=device.name or tr("процессор"))
        self.device.setText(text)

    def refresh(self) -> None:
        """Show the settings."""
        super().refresh()
        s = self.app.settings
        self.key.show_value(s["smart_hotkey"])
        self.off.setVisible(bool(s["smart_hotkey"]))
        self.both.setVisible(s["ai_enabled"] and (s["smart_always"] or bool(s["smart_hotkey"])))
        self.pack.refresh()
        self._show_state()
        self._show_device()

    def hidden(self) -> None:
        """Stop a test that was left running."""
        if self._waiting:
            self._stop()

    def _stop(self) -> None:
        self.app.formatter.cancel({self._asked})


class AiPage(SettingsPage):
    """The optional correction by a language model."""

    def __init__(self, app):
        super().__init__(app, tr("Исправление ИИ"))
        hint = tr(
            "Необязательно. Программа распознаёт речь без интернета и без этой функции. Если её включить, готовый "
            "текст каждой диктовки отправляется в выбранный сервис, и он исправляет ошибки. Ollama работает на вашем "
            "компьютере, текст никуда не уходит. Сервис в интернете видит ваш текст и берёт плату по своему тарифу."
        )
        self.body.addWidget(label(hint, "muted", wrap=True))
        card = self.group(tr("Подключение"))
        self.toggle(
            card,
            "ai_enabled",
            tr("Исправлять текст с помощью ИИ"),
            tr("Если сервис не отвечает, вставляется обычный текст. Фрагменты и файлы не отправляются"),
        )
        self.service = Choice([*ai.SERVICES, ("", tr("Другой сервис"))], None, self._service, 250)
        card.setting(tr("Сервис"), self.service, tr("Подходит любой сервис, совместимый с OpenAI"))
        self.url = self._field(card, "ai_url", tr("Адрес"), tr("https:// или этот компьютер, http://127.0.0.1"))
        self.model = self._field(card, "ai_model", tr("Модель"), tr("Название модели, например gemma3 или gpt-4o-mini"))
        self.key = QLineEdit(echoMode=QLineEdit.EchoMode.Password, maxLength=secret.MAX_LENGTH)
        self.key.setFixedWidth(250)
        self.key.setEnabled(secret.available())
        self.key.editingFinished.connect(self._save_key)
        hint = tr("Хранится в диспетчере учётных данных Windows, а не в файле настроек. Для Ollama не нужен")
        card.setting(tr("Ключ API"), self.key, hint)
        self.drop = button(tr("Удалить ключ"), self._drop_key)
        self.test = button(tr("Проверить"), self._test, primary=True)
        self.state = label("", "muted", wrap=True)
        card.add(row(self.test, self.drop, None), self.state)
        card = self.group(tr("Указания для ИИ"))
        self.prompt = QPlainTextEdit(tabChangesFocus=True)
        self.prompt.setPlaceholderText(ai.PROMPT)
        self.prompt.setFixedHeight(110)
        self.prompt.setAccessibleName(tr("Указания для ИИ"))
        card.add(label(tr("Оставьте пустым, чтобы ИИ только исправлял ошибки и не менял смысл."), "muted", wrap=True))
        card.add(self.prompt, row(button(tr("Сохранить"), self._save_prompt), None))
        self.body.addStretch(1)
        self._asked = 0
        app.assistant.done.connect(self._answer)
        self.refresh()

    def _field(self, card: Card, key: str, title: str, hint: str) -> QLineEdit:
        field = QLineEdit(maxLength=500)
        field.setFixedWidth(250)
        field.editingFinished.connect(lambda: self._change(key, field.text().strip()))
        card.setting(title, field, hint)
        return field

    def _change(self, key: str, value: str) -> None:
        if value != self.app.settings[key]:
            self.app.change(**{key: value})

    def _service(self, url: str) -> None:
        if url:
            self.app.change(ai_url=url)
        else:
            self.url.setFocus()
            self.url.selectAll()

    def _save_key(self) -> None:
        if value := self.key.text().strip():
            self.key.clear()
            good = secret.save(value)
            self.state.setText(tr("Ключ сохранён") if good else tr("Windows не сохранила ключ"))
            self.shown()

    def _drop_key(self) -> None:
        secret.save("")
        self.state.setText(tr("Ключ удалён"))
        self.shown()

    def _save_prompt(self) -> None:
        self._change("ai_prompt", self.prompt.toPlainText().strip()[: snippets.MAX_TEXT])

    def _test(self) -> None:
        try:
            ai.address(self.app.settings["ai_url"])
        except ai.AiError as error:
            self.state.setText(str(error))
            return
        if not self.app.settings["ai_model"]:
            self.state.setText(tr("Напишите название модели"))
            return
        self._asked -= 1  # Dictations have positive numbers.
        self.test.setEnabled(False)
        self.state.setText(tr("Проверка…"))
        self.app.assistant.ask(self._asked, "привет мир это проверка", self.app.settings, secret.load())

    def _answer(self, number: int, text: str, problem: str) -> None:
        if number == self._asked:
            self.test.setEnabled(True)
            text = tr("Не работает: {problem}", problem=problem) if problem else tr("Работает: {text}", text=text)
            self.state.setText(text)

    def refresh(self) -> None:
        """Show the settings."""
        super().refresh()
        s = self.app.settings
        self.service.select(s["ai_url"] if s["ai_url"] in dict(ai.SERVICES) else "")
        self.url.setText(s["ai_url"])
        self.model.setText(s["ai_model"])
        self.prompt.setPlainText(s["ai_prompt"])

    def shown(self) -> None:
        """Look whether there is a key."""
        saved = bool(secret.load())
        self.drop.setEnabled(saved)
        self.key.setPlaceholderText(tr("Ключ сохранён") if saved else tr("Вставьте ключ"))


class AboutPage(SettingsPage):
    """Version and updates."""

    def __init__(self, app, show_news):
        super().__init__(app, tr("О программе"))
        card = Card(spacing=6)
        picture = label()
        picture.setPixmap(theme.app_icon().pixmap(64, 64))
        for widget in (
            picture,
            label(APP_NAME, "big"),
            label(tr("Офлайн-распознавание речи"), "muted"),
            label(tr("Версия {version}", version=VERSION), "pill"),
        ):
            card.body.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)
        self.body.addWidget(card)

        card = self.group(tr("Обновления"))
        self.state = label(tr("Загружаются только изменённые файлы. Модель не скачивается заново."), "muted", wrap=True)
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        self.bar.hide()
        self.check = button(tr("Проверить обновления"), self._check, primary=True)
        self.get = button(tr("Обновить"), app.updater.download, primary=True)
        self.get.hide()
        self.stop = button(tr("Остановить"), app.updater.cancel)
        self.stop.hide()
        news = button(tr("Что нового"), lambda: show_news(updater.changelog()))
        hint = tr("Программа только читает номер новой версии с GitHub")
        self.toggle(card, "check_updates", tr("Проверять обновления раз в день"), hint)
        card.add(self.state, self.bar, row(self.check, self.get, self.stop, news, None))
        credits = tr(
            "Модель GigaAM Multilingual v2 (MIT) · Silero VAD (MIT) · ONNX Runtime (MIT) · Qt (LGPL) · FFmpeg (LGPL) · "
            "Qwen3.5-2B (Apache 2.0) · llama.cpp (MIT)"
        )
        self.body.addWidget(label(credits, "muted", wrap=True))
        self.body.addStretch(1)
        app.updater.found.connect(self._found)
        app.updater.up_to_date.connect(self._newest)
        app.updater.progress.connect(self._progress)
        app.updater.failed.connect(self._failed)
        app.updater.ready.connect(self._ready)

    def _check(self) -> None:
        if self.app.updater.folder is None:
            self._show(tr("Обновления работают только в установленной программе"))
            return
        self.app.check_updates()
        self._show(tr("Проверка…"))
        self.check.setEnabled(False)

    def _newest(self) -> None:
        self._show(tr("Установлена последняя версия {version}", version=VERSION))

    def _ready(self, _update) -> None:
        self._show(tr("Обновление загружено, программа перезапустится"))

    def _show(self, text: str, downloading: bool = False) -> None:
        self.state.setText(text)
        self.bar.setVisible(downloading)
        self.stop.setVisible(downloading)
        waiting = self.app.updater.update is not None and not downloading
        self.get.setVisible(waiting)
        self.check.setVisible(not waiting and not downloading)
        self.check.setEnabled(True)

    def _found(self, update) -> None:
        self._show(
            tr(
                "Доступна версия {version}: загрузить нужно {megabytes}",
                version=update.version,
                megabytes=megabytes(update.size),
            )
        )

    def _progress(self, done: float, total: float) -> None:
        self.bar.setValue(round(1000 * done / max(1, total)))
        self._show(
            tr(
                "Загрузка обновления: {megabytes} из {megabytes2}",
                megabytes=megabytes(done),
                megabytes2=megabytes(total),
            ),
            downloading=True,
        )

    def _failed(self, message: str) -> None:
        self._show(message or tr("Загрузка остановлена"))
