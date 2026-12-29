"""Pages for everyday work: home, history, converter, statistics."""

from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QButtonGroup,
    QDateEdit,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QPushButton,
    QTextEdit,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from speechpad import export
from speechpad.history import blocks_of
from speechpad.i18n import tr
from speechpad.languages import LANGUAGES
from speechpad.smart import batch, markup, service
from speechpad.text import translit
from speechpad.text.change import next_case
from speechpad.ui import theme
from speechpad.ui.answer import reader
from speechpad.ui.dialogs import confirm, teach
from speechpad.ui.settings_pages import clear_button, hotkey_field
from speechpad.ui.widgets import Card, Choice, MicButton, Page, button, label, paint, row, write

STATUS = {
    "ready": ("Готов к записи", "green"),
    "recording": ("Запись", "red"),
    "working": ("Распознавание", "accent"),
    "formatting": ("Форматирование", "accent"),
    "correcting": ("Исправление текста", "accent"),
    "loading": ("Загрузка модели", "amber"),
    "missing": ("Модель не загружена на компьютер", "red"),
}


def when(moment: datetime) -> str:
    """Format a date the way people say it."""
    days = (date.today() - moment.date()).days
    day = {0: tr("Сегодня"), 1: tr("Вчера")}.get(days, f"{moment:%d.%m.%Y}")
    return f"{day}, {moment:%H:%M}"


def spaced(number: int) -> str:
    """Format a number with thin gaps between thousands."""
    return f"{number:,}".replace(",", "\u00a0")


def progress(job) -> str:
    """Say how far the formatting of a text is, and how it has ended."""
    if job.open:
        return tr("Форматирование: {percent} %", percent=job.percent)
    if job.state != batch.DONE:
        return tr("Не получилось: {reason}", reason=service.explain(job.why))
    return tr("Часть текста осталась без форматирования: модель не справилась с ней") if job.plain else ""


class LessonBar(QWidget):
    """Asks, without a window and without a sound, whether a corrected word belongs in the dictionary."""

    def __init__(self, app, place: str):
        super().__init__()
        self.app, self.place = app, place
        self.question = label("", wrap=True)
        self.yes = button(tr("Запомнить"), lambda: app.answer_lesson(True))
        self.no = button(tr("Не нужно"), lambda: app.answer_lesson(False))
        line = row(self.question, self.yes, self.no)
        line.setStretch(0, 1)
        line.setContentsMargins(0, 0, 0, 0)
        self.setLayout(line)
        app.lesson_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        """Show the first word that is waiting for an answer."""
        lesson = self.app.lessons[0] if self.app.lessons else None
        own = lesson is not None and lesson.place == self.place
        if own:
            self.question.setText(
                tr("Всегда писать «{new}» вместо «{old}»?", new=lesson.written, old=lesson.seen),
            )
        self.setVisible(own)


class UnheardBar(QWidget):
    """Offers a recording that has no text, because the engine did not answer or nobody wanted to wait."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.again = button(tr("Распознать заново"), app.hear_again)
        self.no = button(tr("Не нужно"), app.drop_unheard)
        line = row(
            label(tr("Есть запись без текста: она сохранена, её можно распознать."), wrap=True), self.again, self.no
        )
        line.setStretch(0, 1)
        line.setContentsMargins(0, 0, 0, 0)
        self.setLayout(line)
        app.unheard_changed.connect(self.refresh)
        app.status_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        """Show it only while there is such a recording."""
        found = self.app.unheard
        self.setVisible(bool(found))
        self.again.setEnabled(bool(found) and not self.app.dictating and found[-1].row not in self.app.redoing)


class HomePage(Page):
    """The record button and the last result."""

    def __init__(self, app):
        super().__init__(tr("Главная"))
        self.app = app
        self.dot = label("●")
        self.status = label("", "muted")
        self.language = Choice([], None, self._language, width=170)
        self.language.setAccessibleName(tr("Язык распознавания"))
        self.head.addWidget(self.language)
        self.body.addLayout(row(self.dot, self.status, None, spacing=6))
        self.body.addSpacing(8)
        self.mic = MicButton()
        self.mic.clicked.connect(app.toggle)
        self.body.addWidget(self.mic, 0, Qt.AlignmentFlag.AlignHCenter)
        self.hint = label("", "cardTitle")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.device = label("", "muted")
        self.device.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.addWidget(self.hint)
        self.body.addWidget(self.device)
        self.body.addSpacing(6)
        card = Card()
        self.time = label("", "muted")
        self.text = QTextEdit(readOnly=True, acceptRichText=False)
        self.text.setObjectName("plain")
        self.text.document().setDocumentMargin(0)
        self.text.setPlaceholderText(tr("Здесь появится распознанный текст"))
        self.text.setMinimumHeight(90)
        self.undo = button(tr("Отменить последнее"), app.undo)
        self.copy = button(tr("Копировать"), self._copy, primary=True)
        self.keep = button(tr("Сохранить исправление"), self._keep)
        self.keep.hide()
        self._row: int | None = None  # The row whose text a person is correcting, and the time of that text.
        self._at: datetime | None = None
        self._filling = False
        self.text.textChanged.connect(self._edited)
        self.teach = button(tr("В словарь…"), self._teach)
        self.teach.setToolTip(tr("Выделите неправильно распознанное слово и нажмите сюда"))
        card.add(row(label(tr("Последний результат"), "cardTitle"), None, self.time), self.text)
        card.add(LessonBar(app, "home"), UnheardBar(app), row(self.copy, self.keep, self.undo, self.teach, None))
        self.body.addWidget(card, 1)
        self.offer = Card()
        self.offer_error = label("", "error", wrap=True)
        self.offer_error.hide()
        self.offer_key = hotkey_field(app, self.offer_error, "hotkey_menu")
        text = tr("Диктовка, алфавит, регистр, фрагменты и другое одной клавишей. Щёлкните по полю и нажмите её.")
        about = QVBoxLayout()
        about.setSpacing(1)
        about.addWidget(label(tr("Новое: меню в любой программе"), "cardTitle"))
        about.addWidget(label(text, "muted", wrap=True))
        line = row(about, self.offer_key, button(tr("Не сейчас"), lambda: app.change(menu_offered=True)))
        line.setStretch(0, 1)
        self.offer.add(line, self.offer_error)
        self.offer_key.setAccessibleName(tr("Открыть меню"))
        self.body.addWidget(self.offer)
        self.model = label("", "ok")
        self.body.addLayout(row(label(tr("Состояние модели"), "muted"), None, self.model))
        app.status_changed.connect(self._status)
        app.recording_tick.connect(self._tick)
        app.result_ready.connect(self._result)
        app.history_changed.connect(self._result)
        app.settings_changed.connect(self.refresh)
        self._fill()
        self.refresh()

    def refresh(self) -> None:
        """Show the settings."""
        settings = self.app.settings
        items = [("auto", tr("Авто")), *((c, tr(LANGUAGES[c])) for c in LANGUAGES if c in settings["languages"])]
        self.language.fill(items, "auto" if settings["auto_language"] else settings["language"])
        self.device.setText(tr("Микрофон: ") + (settings["microphone"] or tr("по умолчанию")))
        self.offer.setVisible(not settings["menu_offered"] and not settings["hotkey_menu"])
        self.offer_key.show_value(settings["hotkey_menu"])
        self._status()

    def _language(self, code: str) -> None:
        if code == "auto":
            self.app.change(auto_language=True)
        else:
            self.app.change(auto_language=False, language=code)

    def _status(self) -> None:
        app, state = self.app, self.app.status
        paint(self.dot, f"color: {theme.colors[STATUS[state][1]]}; font-size: 11px;")
        if state == "recording":
            self._tick()
        else:
            write(self.status, tr(STATUS[state][0]))
            self.mic.show_state(False)
        key, hold = app.settings["hotkey"], app.settings["hotkey_mode"] == "hold"
        if app.recording:
            escape = tr(". Esc — отменить") if app.settings["escape_cancels"] else ""
            hint = tr("Говорите. Нажмите ещё раз, чтобы остановить") + escape
        elif state == "formatting":
            escape = tr(". Esc — отменить") if app.selection.formatting else tr(". Esc — вставить без форматирования")
            hint = tr("Текст готовится к вставке") + (escape if app.settings["escape_cancels"] else "")
        elif state in ("working", "correcting") and app.settings["escape_cancels"]:
            waits = state == "working"
            hint = tr("Распознавание. Esc — не ждать") if waits else tr("Ждём ответ ИИ. Esc — вставить текст как есть")
        elif state == "missing":
            hint = tr("Сначала загрузите модель распознавания")
        elif hold:
            hint = tr("Нажмите, чтобы начать запись, или удерживайте {key}", key=key)
        else:
            hint = tr("Нажмите, чтобы начать запись ({key})", key=key)
        write(self.hint, hint)
        device = {"gpu": tr("видеокарта"), "cpu": tr("процессор")}.get(app.engine.device, "")
        texts = {
            "ready": tr("Загружена в память ({device})", device=device),
            "loading": tr("Загружается…"),
            "unloaded": tr("Не в памяти, загрузится при записи"),
        }
        write(self.model, texts[app.engine.state] if state != "missing" else tr("Не загружена на компьютер"))
        self.undo.setEnabled(app.can_undo)
        self.copy.setEnabled(bool(app.last.text))
        self.teach.setEnabled(bool(app.last.text))

    def _tick(self) -> None:
        """Follow the voice and the time of a recording."""
        seconds = int(self.app.recorder.seconds)
        write(self.status, f"{tr(STATUS['recording'][0])} {seconds // 60:02}:{seconds % 60:02}")
        self.mic.show_state(True, self.app.recorder.level)

    def _result(self, *_) -> None:
        last = self.app.last
        if self._row is not None and (self._row != last.row or self._at != last.at) and last.at:
            self._keep()  # A new text comes. The correction of the one before must not be lost.
        elif self._row is not None and last.at:
            return
        self._fill()

    def _fill(self) -> None:
        last = self.app.last
        self._filling, self._row = True, None
        if self.text.toPlainText() != last.text:
            self.text.setPlainText(last.text)
        self._filling = False
        self.text.setReadOnly(not last.text)
        self.keep.hide()
        self.time.setText(when(last.at) if last.at else "")

    def _edited(self) -> None:
        if not self._filling and self._row is None:
            self._row, self._at = self.app.last.row, self.app.last.at
            self.keep.show()

    def _keep(self) -> None:
        """Save the correction."""
        if (row_id := self._row) is None:
            return
        self._row = None
        if row_id or self._at == self.app.last.at:  # Without a history only the newest text can be changed.
            self.app.correct_row(row_id, self.text.toPlainText())
        self._fill()

    def hidden(self) -> None:
        """Save the correction when another page is opened."""
        self._keep()

    def _copy(self) -> None:
        self._keep()
        self.app.copy_last()

    def _teach(self) -> None:
        self._keep()
        teach(self.app, self, self.app.last.row, self.text.textCursor().selectedText())


class HistoryPage(Page):
    """Saved texts and recordings."""

    PAGE = 50
    DATES = "dates"  # The period between two dates that the person chooses.

    def __init__(self, app):
        super().__init__(tr("История"))
        self.app = app
        self.query = QLineEdit(placeholderText=tr("Поиск по тексту…"), clearButtonEnabled=True)
        self._delay = QTimer(self, singleShot=True, interval=200, timeout=self.reload)
        self.query.textChanged.connect(lambda _: self._delay.start())
        periods = [
            (None, tr("Все даты")),
            (0, tr("Сегодня")),
            (6, tr("За 7 дней")),
            (29, tr("За 30 дней")),
            (self.DATES, tr("Выбрать даты…")),
        ]
        self.period = Choice(periods, None, self._period, width=150)
        self.period.setAccessibleName(tr("Период"))
        self.language = Choice([("", tr("Все языки"))], "", lambda _: self.reload(), width=150)
        self.language.setAccessibleName(tr("Язык"))
        self.save = button(tr("Сохранить…"), self._save)
        self.save.setToolTip(tr("Сохранить найденные записи в файл TXT или CSV"))
        self.clear = clear_button(app, self)
        self.body.addLayout(row(self.query, self.period, self.language))
        today = QDate.currentDate()
        self.since, self.until = (
            QDateEdit(day, calendarPopup=True, displayFormat="dd.MM.yyyy", maximumDate=today)
            for day in (today.addDays(-6), today)
        )
        for field, title in ((self.since, tr("С даты")), (self.until, tr("По дату"))):
            field.setAccessibleName(title)
            field.dateChanged.connect(lambda _: self._delay.start())
        self.dates = QWidget()
        line = row(label(tr("С даты"), "muted"), self.since, label(tr("По дату"), "muted"), self.until, None)
        line.setContentsMargins(0, 0, 0, 0)
        self.dates.setLayout(line)
        self.dates.hide()
        self.body.addWidget(self.dates)
        self.body.addLayout(row(None, self.save, self.clear))
        self.list = QVBoxLayout()
        self.list.setSpacing(10)
        self.body.addLayout(self.list)
        self.more = button(tr("Показать ещё"), self._more)
        self.body.addWidget(self.more, 0, Qt.AlignmentFlag.AlignHCenter)
        self.body.addStretch(1)
        self.limit = self.PAGE
        app.history_changed.connect(self._changed)

    def shown(self) -> None:
        """Load the rows only when somebody looks at them."""
        self.limit = self.PAGE
        self.reload()

    def hidden(self) -> None:
        """Stop the sound and free the widgets."""
        self.app.player.pause()
        self._clear()

    def _clear(self) -> None:
        while self.list.count():
            old = self.list.takeAt(0).widget()
            old.hide()  # It is deleted a moment later and must not be seen without its layout.
            old.deleteLater()

    def _more(self) -> None:
        self.limit += self.PAGE
        self.reload()

    def _changed(self) -> None:
        if self.isVisible():
            self.reload()

    def _period(self, value) -> None:
        self.dates.setVisible(value == self.DATES)
        self.reload()

    def _search(self, limit: int) -> list:
        days, since, until = self.period.currentData(), None, None
        if days == self.DATES:
            since, until = sorted(field.date().toPython() for field in (self.since, self.until))
        elif days is not None:
            since = date.today() - timedelta(days=days)
        return self.app.history.search(
            self.query.text().strip(), since, limit, until, self.language.currentData() or ""
        )

    def _save(self) -> None:
        name = str(Path.home() / f"SpeechPad-{date.today():%Y-%m-%d}.txt")
        path, kind = QFileDialog.getSaveFileName(self, tr("Сохранить"), name, "TXT (*.txt);;CSV (*.csv)")
        if not path:
            return
        if Path(path).suffix.lower() not in (".txt", ".csv"):
            path += ".csv" if "csv" in kind else ".txt"
        rows = [
            (row["at"].replace("T", " "), tr(LANGUAGES.get(row["lang"], row["lang"])), row["text"])
            for row in reversed(self._search(-1))
            if row["text"]
        ]
        try:
            export.save_history(path, rows, [tr("Дата"), tr("Язык"), tr("Текст")])
        except OSError as error:
            self.app.notice.emit(tr("Файл не сохранён: {reason}", reason=error.strerror), "error")
        else:
            self.app.notice.emit(tr("Сохранено записей: {count}", count=len(rows)), "info")

    def reload(self) -> None:
        """Show the rows that match."""
        self._clear()
        present = [(code, tr(LANGUAGES.get(code, code))) for code in self.app.history.languages()]
        self.language.fill([("", tr("Все языки")), *present], self.language.currentData())
        rows = self._search(self.limit)
        for entry in rows:
            self.list.addWidget(self._card(entry))
        if not rows:
            self.list.addWidget(label(tr("Записей нет"), "muted"))
        self.more.setVisible(len(rows) == self.limit)
        self.save.setEnabled(bool(rows))
        self.clear.setEnabled(bool(rows) or not self.app.history.empty())

    def _card(self, entry) -> Card:
        card = Card()
        card.setProperty("hover", True)
        pill = label(tr(LANGUAGES.get(entry["lang"], entry["lang"])), "pill")
        text = label(entry["text"] or tr("Эта запись ещё не распознана"), "" if entry["text"] else "muted", wrap=True)
        text.setTextFormat(Qt.TextFormat.PlainText)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path = self.app.history.audio_path(entry)
        play = button(tr("Аудио"), lambda: self._play(path))
        play.setIcon(theme.icon("play", filled=True, size=14))
        play.setEnabled(path is not None)
        blocks = blocks_of(entry)
        shown = {"plain": False}

        def switch() -> None:
            shown["plain"] = not shown["plain"]
            text.setText(entry["plain"] if shown["plain"] else entry["text"])
            other.setText(tr("Обработанный текст") if shown["plain"] else tr("Как сказано"))

        def take() -> None:
            self.app.copy(entry["plain"], []) if shown["plain"] else self.app.copy(entry["text"], blocks)

        copy = button(tr("Копировать"), take)
        other = button(tr("Как сказано"), switch)
        other.setToolTip(tr("Показать обычный текст до форматирования. Кнопка «Копировать» возьмёт то, что показано"))
        time = label(when(datetime.fromisoformat(entry["at"])), "cardTitle")
        busy = entry["id"] in self.app.row_jobs
        arrange = button(tr("Остановить") if busy else tr("Отформатировать"), lambda: self.app.format_row(entry["id"]))
        arrange.setToolTip(tr("Знаки, абзацы и списки. Слова не меняются, интернет не нужен"))
        card.add(row(time, None, other if blocks else arrange, pill), text)
        word = button(tr("В словарь…"), lambda: teach(self.app, self, entry["id"], text.selectedText()))
        word.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Taking the focus would drop the selection in the text.
        word.setToolTip(tr("Выделите неправильно распознанное слово и нажмите сюда"))
        again = button(tr("Распознать заново  ▾"), lambda: self._choose_language(again, entry["id"]))
        if entry["id"] in self.app.redoing:
            again.setText(tr("Распознаётся…"))
            again.setEnabled(False)
        elif path is None:
            again.setEnabled(False)
            again.setToolTip(tr("Аудио этой записи не сохранено"))
        delete = button(tr("Удалить"), lambda: self._delete(entry["id"]))
        name = tr("Диктовка {time}", time=time.text())
        to_ai = reader(self.app, lambda: entry["text"], lambda: name)
        card.add(row(play, copy, word, again, to_ai, None, delete))
        if not entry["text"]:
            pill.hide()
            for item in (arrange, copy, word, to_ai):
                item.setEnabled(False)
        if busy:
            card.add(label(tr("Форматируется…"), "muted"))
            again.setEnabled(False)
        return card

    def _choose_language(self, place: QPushButton, row_id: int) -> None:
        """Recognise a recording again with another language."""
        enabled = self.app.settings["languages"]
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction(tr("Авто (отмеченные языки)"), lambda: self.app.recognise_again(row_id, "auto"))
        menu.addSeparator()
        for code in sorted(LANGUAGES, key=lambda c: c not in enabled):
            menu.addAction(tr(LANGUAGES[code]), lambda c=code: self.app.recognise_again(row_id, c))
        menu.popup(place.mapToGlobal(place.rect().bottomLeft()))

    def _play(self, path: Path) -> None:
        app, name = self.app, str(path)
        app.player.play(name)

        def check() -> None:
            if app.player.failed and app.player.path == name:
                app.notice.emit(tr("Не удалось воспроизвести запись"), "error")

        QTimer.singleShot(1000, check)

    def _delete(self, row_id: int) -> None:
        if confirm(
            self, tr("Удалить запись?"), tr("Текст и аудио будут удалены без возможности вернуть их."), tr("Удалить")
        ):
            self.app.player.stop()  # It holds the file open.
            self.app.history.delete(row_id)
            self.reload()


class ConverterPage(Page):
    """A text from anywhere: its Uzbek alphabet, its formatting, small and capital letters."""

    MODES = {
        "cyrillic": ("Латиница", "Кириллица", translit.latin_to_cyrillic, translit.cyrillic_to_latin),
        "new": ("Старая латиница", "Новая латиница", translit.old_to_new, translit.new_to_old),
    }

    def __init__(self, app):
        super().__init__(tr("Конвертер текста"))
        self.app = app
        self.mode, self.back = "cyrillic", False
        self.blocks: list = []  # The result with its formatting.
        self.job = None  # A text that is being formatted.
        self._case = False  # Whether the result comes from the button for the letters: the next press goes on with it.
        group = QButtonGroup(self)
        chips = []
        for key, text in (("cyrillic", tr("Латиница ↔ Кириллица")), ("new", tr("Старая ↔ Новая латиница"))):
            chip = QPushButton(text, checkable=True, checked=key == self.mode)
            chip.setObjectName("chip")
            chip.clicked.connect(lambda _, k=key: self._set_mode(k))
            group.addButton(chip)
            chips.append(chip)
        self.body.addLayout(row(*chips, None))
        self.source = QTextEdit(placeholderText="Matnni shu yerga kiriting…", acceptRichText=False)
        self.target = QTextEdit(placeholderText=tr("Текст появится здесь…"), readOnly=True)
        self.names = [label("", "muted"), label("", "muted")]
        grid = QGridLayout()
        grid.setSpacing(12)
        for column, (title, field) in enumerate(((tr("Исходный текст"), self.source), (tr("Результат"), self.target))):
            field.setMinimumHeight(260)
            field.setAccessibleName(title)
            grid.addLayout(row(label(title, "cardTitle"), None, self.names[column]), 0, column)
            grid.addWidget(field, 1, column)
            grid.setColumnStretch(column, 1)
        self.body.addLayout(grid, 1)
        self.convert = button(tr("Преобразовать  →"), self._convert, primary=True)
        self.format = button(tr("Отформатировать"), self._format)
        self.format.setToolTip(tr("Знаки, абзацы и списки. Слова не меняются, интернет не нужен"))
        self.case = button(tr("Сменить регистр"), self._next_case)
        self.case.setToolTip(tr("Как Shift+F3 в Word: строчные, как в предложении, ПРОПИСНЫЕ"))
        self.swap = button(tr("⇄ Поменять местами"), self._swap)
        self.copy = button(tr("Копировать"), lambda: app.copy(self._result(), self.blocks))
        self.state = label("", "muted", wrap=True)
        self.body.addLayout(row(None, self.convert, self.format, self.case, None))
        self.body.addLayout(row(None, self.swap, self.copy, None))
        self.body.addWidget(self.state)
        self.source.textChanged.connect(self._edited)
        app.batch.changed.connect(self._progress)
        self._names()
        self._buttons()

    def _names(self) -> None:
        pair = self.MODES[self.mode][:2]
        for name, text in zip(self.names, pair[::-1] if self.back else pair, strict=True):
            name.setText(tr(text))

    def _buttons(self) -> None:
        there, busy = bool(self.source.toPlainText().strip()), self.job is not None
        for control in (self.convert, self.case, self.swap):
            control.setEnabled((there or control is self.swap) and not busy)
        self.format.setEnabled(there or busy)
        self.format.setText(tr("Остановить") if busy else tr("Отформатировать"))
        self.copy.setEnabled(bool(self.target.toPlainText()))

    def _edited(self) -> None:
        self._case = False
        self._buttons()

    def _result(self) -> str:
        return markup.to_plain(self.blocks) if self.blocks else self.target.toPlainText()

    def _show(self, text: str, blocks: list | None = None) -> None:
        self.blocks, self._case = blocks or [], False
        self.target.setHtml(markup.to_html(blocks)) if blocks else self.target.setPlainText(text)
        self.state.clear()
        self._buttons()

    def _set_mode(self, mode: str) -> None:
        self.mode, self.back = mode, False
        self._show("")
        self._names()

    def _convert(self) -> None:
        self._show(self.MODES[self.mode][3 if self.back else 2](self.source.toPlainText()))

    def _next_case(self) -> None:
        self._show(next_case(self._result() if self._case else self.source.toPlainText()))
        self._case = True

    def _swap(self) -> None:
        self.back = not self.back
        self.source.setPlainText(self._result())
        self._show("")
        self._names()

    def _format(self) -> None:
        if self.job:
            self.app.batch.stop(self.job)
            return
        text = self.source.toPlainText()
        self._show("")
        if job := self.app.format_later(text):
            self.job = job
            self._progress(job)

    def _progress(self, job) -> None:
        if job is not self.job:
            return
        if not job.open:
            self.job = None
            if job.state == batch.DONE:
                self._show("", job.blocks)
        self.state.setText(progress(job))
        self._buttons()


class Bars(QWidget):
    """Words per day as columns."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(210)
        self.setMouseTracking(True)
        self.data: list[tuple[date, int]] = []

    def show_data(self, data: list[tuple[date, int]]) -> None:
        """Set the values."""
        self.data = data
        self.setAccessibleName(", ".join(f"{d:%d.%m}: {n}" for d, n in data))
        self.update()

    def _slot(self, index: int) -> QRectF:
        width = self.width() / max(1, len(self.data))
        return QRectF(index * width, 0, width, self.height())

    def paintEvent(self, _event) -> None:  # noqa: N802
        """Draw the columns."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        top = max([n for _, n in self.data] or [0]) or 1
        many = len(self.data) > 7
        for index, (day, count) in enumerate(self.data):
            slot = self._slot(index)
            full = slot.height() - 46
            width = min(46.0, slot.width() * 0.62)
            height = max(3.0, full * count / top)
            bar = QRectF(slot.center().x() - width / 2, 20 + full - height, width, height)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.colors["accent" if count else "line"]))
            painter.drawRoundedRect(bar, min(4.0, width / 3), min(4.0, height / 2))
            painter.setPen(QColor(theme.colors["muted"]))
            if not many or index % 5 == len(self.data) % 5:
                name = (
                    f"{day:%d.%m}"
                    if many
                    else (tr("Пн"), tr("Вт"), tr("Ср"), tr("Чт"), tr("Пт"), tr("Сб"), tr("Вс"))[day.weekday()]
                )
                area = slot.adjusted(-20, slot.height() - 22, 20, 0)
                painter.drawText(area, Qt.AlignmentFlag.AlignCenter, name)
            if count and not many:
                painter.drawText(
                    QRectF(slot.x(), bar.y() - 19, slot.width(), 17), Qt.AlignmentFlag.AlignCenter, spaced(count)
                )

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        """Show the exact value."""
        index = int(event.position().x() / self.width() * len(self.data)) if self.data else -1
        if 0 <= index < len(self.data):
            day, count = self.data[index]
            QToolTip.showText(
                event.globalPosition().toPoint(),
                tr("{day:%d.%m.%Y}: {spaced} слов", day=day, spaced=spaced(count)),
                self,
            )


class StatsPage(Page):
    """How much was dictated."""

    def __init__(self, app):
        super().__init__(tr("Статистика"))
        self.app = app
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.numbers = []
        for title in (tr("За сегодня"), tr("За неделю"), tr("Всего")):
            card = Card(spacing=2)
            number = label("0", "big")
            card.add(label(title, "muted"), number, label(tr("слов"), "muted"))
            self.numbers.append(number)
            cards.addWidget(card, 1)
        self.body.addLayout(cards)
        card = Card()
        self.period = Choice([(7, tr("За неделю")), (30, tr("За месяц"))], 7, lambda _: self.shown(), width=130)
        self.bars = Bars()
        card.add(row(label(tr("Количество слов"), "cardTitle"), None, self.period), self.bars)
        self.body.addWidget(card)
        self.body.addStretch(1)
        app.history_changed.connect(self._changed)

    def _changed(self) -> None:
        if self.isVisible():
            self.shown()

    def shown(self) -> None:
        """Count again."""
        history = self.app.history
        week = [count for _, count in history.words_by_day(7)]
        for widget, value in zip(self.numbers, (week[-1], sum(week), history.total_words()), strict=True):
            widget.setText(spaced(value))
        self.bars.show_data(history.words_by_day(self.period.currentData()))
