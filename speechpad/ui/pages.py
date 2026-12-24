"""Pages for everyday work: home, history, files, converter, statistics."""

import logging
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from speechpad import audio, export
from speechpad.languages import LANGUAGES, guess_language
from speechpad.text import translit
from speechpad.text.commands import apply_dictionary
from speechpad.text.pipeline import uzbek
from speechpad.ui import theme
from speechpad.ui.dialogs import confirm, teach
from speechpad.ui.settings_pages import clear_button
from speechpad.ui.widgets import Card, Choice, MicButton, Page, button, label, restyle, row

log = logging.getLogger(__name__)

STATUS = {
    "ready": ("Готов к записи", "green"),
    "recording": ("Запись", "red"),
    "working": ("Распознавание", "accent"),
    "loading": ("Загрузка модели", "amber"),
    "missing": ("Модель не загружена на компьютер", "red"),
}


def when(moment: datetime) -> str:
    """Format a date the way people say it."""
    days = (date.today() - moment.date()).days
    day = {0: "Сегодня", 1: "Вчера"}.get(days, f"{moment:%d.%m.%Y}")
    return f"{day}, {moment:%H:%M}"


def spaced(number: int) -> str:
    """Format a number with thin gaps between thousands."""
    return f"{number:,}".replace(",", "\u00a0")


class HomePage(Page):
    """The record button and the last result."""

    def __init__(self, app):
        super().__init__("Главная")
        self.app = app
        self.dot = label("●")
        self.status = label("", "muted")
        self.language = Choice([], None, self._language, width=170)
        self.language.setAccessibleName("Язык распознавания")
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
        self.text = QTextEdit(readOnly=True)
        self.text.setObjectName("plain")
        self.text.document().setDocumentMargin(0)
        self.text.setPlaceholderText("Здесь появится распознанный текст")
        self.text.setMinimumHeight(90)
        self.undo = button("Отменить последнее", app.undo)
        self.copy = button("Копировать", app.copy_last, primary=True)
        self.teach = button("В словарь…", self._teach)
        self.teach.setToolTip("Выделите неправильно распознанное слово и нажмите сюда")
        card.add(row(label("Последний результат", "cardTitle"), None, self.time), self.text)
        card.add(row(self.copy, self.undo, self.teach, None))
        self.body.addWidget(card, 1)
        self.model = label("", "ok")
        self.body.addLayout(row(label("Состояние модели", "muted"), None, self.model))
        app.status_changed.connect(self._status)
        app.result_ready.connect(self._result)
        app.history_changed.connect(self._result)
        app.settings_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        """Show the settings."""
        settings = self.app.settings
        items = [("auto", "Авто"), *((c, LANGUAGES[c]) for c in LANGUAGES if c in settings["languages"])]
        self.language.fill(items, "auto" if settings["auto_language"] else settings["language"])
        self.device.setText("Микрофон: " + (settings["microphone"] or "по умолчанию"))
        self._status()

    def _language(self, code: str) -> None:
        if code == "auto":
            self.app.change(auto_language=True)
        else:
            self.app.change(auto_language=False, language=code)

    def _status(self) -> None:
        app, state = self.app, self.app.status
        text, color = STATUS[state]
        if state == "recording":
            seconds = int(app.recorder.seconds)
            text += f" {seconds // 60:02}:{seconds % 60:02}"
        self.dot.setStyleSheet(f"color: {theme.colors[color]}; font-size: 11px;")
        self.status.setText(text)
        self.mic.show_state(app.recording, app.recorder.level)
        key, hold = app.settings["hotkey"], app.settings["hotkey_mode"] == "hold"
        if app.recording:
            escape = ". Esc — отменить" if app.settings["escape_cancels"] else ""
            self.hint.setText("Говорите. Нажмите ещё раз, чтобы остановить" + escape)
        else:
            self.hint.setText(f"Нажмите, чтобы начать запись, или удерживайте {key}" if hold else
                              f"Нажмите, чтобы начать запись ({key})")  # fmt: skip
        if state == "missing":
            self.hint.setText("Сначала загрузите модель распознавания")
        device = {"gpu": "видеокарта", "cpu": "процессор"}.get(app.engine.device, "")
        texts = {
            "ready": f"Загружена в память ({device})",
            "loading": "Загружается…",
            "unloaded": "Не в памяти, загрузится при записи",
        }
        self.model.setText(texts[app.engine.state] if state != "missing" else "Не загружена на компьютер")
        self.undo.setEnabled(app.can_undo)
        self.copy.setEnabled(bool(app.last.text))
        self.teach.setEnabled(bool(app.last.text))

    def _result(self, *_) -> None:
        last = self.app.last
        if self.text.toPlainText() != last.text:
            self.text.setPlainText(last.text)
        self.time.setText(when(last.at) if last.at else "")

    def _teach(self) -> None:
        teach(self.app, self, self.app.last.row, self.text.textCursor().selectedText())


class HistoryPage(Page):
    """Saved texts and recordings."""

    PAGE = 50

    def __init__(self, app):
        super().__init__("История")
        self.app = app
        self.query = QLineEdit(placeholderText="Поиск по тексту…", clearButtonEnabled=True)
        self._delay = QTimer(self, singleShot=True, interval=200, timeout=self.reload)
        self.query.textChanged.connect(lambda _: self._delay.start())
        periods = [(None, "Все даты"), (0, "Сегодня"), (6, "За 7 дней"), (29, "За 30 дней")]
        self.period = Choice(periods, None, lambda _: self.reload(), width=150)
        self.clear = clear_button(app, self)
        self.body.addLayout(row(self.query, self.period, self.clear))
        self.list = QVBoxLayout()
        self.list.setSpacing(10)
        self.body.addLayout(self.list)
        self.more = button("Показать ещё", self._more)
        self.body.addWidget(self.more, 0, Qt.AlignmentFlag.AlignHCenter)
        self.body.addStretch(1)
        self.limit = self.PAGE
        app.history_changed.connect(lambda: self.isVisible() and self.reload())

    def shown(self) -> None:
        """Load the rows only when somebody looks at them."""
        self.limit = self.PAGE
        self.reload()

    def hidden(self) -> None:
        """Stop the sound and free the widgets."""
        audio.stop_playing()
        self._clear()

    def _clear(self) -> None:
        while self.list.count():
            old = self.list.takeAt(0).widget()
            old.hide()  # It is deleted a moment later and must not be seen without its layout.
            old.deleteLater()

    def _more(self) -> None:
        self.limit += self.PAGE
        self.reload()

    def reload(self) -> None:
        """Show the rows that match."""
        self._clear()
        days = self.period.currentData()
        since = None if days is None else date.today() - timedelta(days=days)
        rows = self.app.history.search(self.query.text().strip(), since, self.limit)
        for entry in rows:
            self.list.addWidget(self._card(entry))
        if not rows:
            self.list.addWidget(label("Записей нет", "muted"))
        self.more.setVisible(len(rows) == self.limit)
        self.clear.setEnabled(bool(rows) or any(self.app.history.size()))

    def _card(self, entry) -> Card:
        card = Card()
        card.setProperty("hover", True)
        pill = label(LANGUAGES.get(entry["lang"], entry["lang"]), "pill")
        text = label(entry["text"], wrap=True)
        text.setTextFormat(Qt.TextFormat.PlainText)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card.add(row(label(when(datetime.fromisoformat(entry["at"])), "cardTitle"), None, pill), text)
        path = self.app.history.audio_path(entry)
        play = button("Аудио", lambda: self._play(path))
        play.setIcon(theme.icon("play", filled=True, size=14))
        play.setEnabled(path is not None)
        copy = button("Копировать", lambda: QGuiApplication.clipboard().setText(entry["text"]))
        word = button("В словарь…", lambda: teach(self.app, self, entry["id"], text.selectedText()))
        word.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Taking the focus would drop the selection in the text.
        word.setToolTip("Выделите неправильно распознанное слово и нажмите сюда")
        again = button("Распознать заново  ▾", lambda: self._choose_language(again, entry["id"]))
        if entry["id"] in self.app.redoing:
            again.setText("Распознаётся…")
            again.setEnabled(False)
        elif path is None:
            again.setEnabled(False)
            again.setToolTip("Аудио этой записи не сохранено")
        delete = button("Удалить", lambda: self._delete(entry["id"]))
        card.add(row(play, copy, word, again, None, delete))
        return card

    def _choose_language(self, place: QPushButton, row_id: int) -> None:
        """Recognise a recording again with another language."""
        enabled = self.app.settings["languages"]
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction("Авто (отмеченные языки)", lambda: self.app.recognise_again(row_id, "auto"))
        menu.addSeparator()
        for code in sorted(LANGUAGES, key=lambda c: c not in enabled):
            menu.addAction(LANGUAGES[code], lambda c=code: self.app.recognise_again(row_id, c))
        menu.popup(place.mapToGlobal(place.rect().bottomLeft()))

    def _play(self, path: Path) -> None:
        try:
            audio.play(path)
        except Exception:
            log.exception("Playback failed")
            self.app.notice.emit("Не удалось воспроизвести запись", "error")

    def _delete(self, row_id: int) -> None:
        if confirm(self, "Удалить запись?", "Текст и аудио будут удалены без возможности вернуть их.", "Удалить"):
            audio.stop_playing()
            self.app.history.delete(row_id)
            self.reload()


class DropZone(QFrame):
    """The area for a dragged file."""

    def __init__(self, opened):
        super().__init__()
        self.setObjectName("drop")
        self.setAcceptDrops(True)
        self.setMinimumHeight(150)
        self._opened = opened
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        picture = label()
        picture.setPixmap(theme.icon_pixmap("upload", theme.colors["accent"], 30))
        for widget in (
            picture,
            label("Перетащите аудио- или видеофайл сюда", "cardTitle"),
            label("или", "muted"),
            button("Выбрать файл", self._choose),
        ):
            layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)

    def _choose(self) -> None:
        kinds = "*.mp3 *.wav *.m4a *.ogg *.opus *.flac *.aac *.wma *.amr *.mp4 *.mkv *.avi *.mov *.webm *.wmv *.3gp"
        path, _ = QFileDialog.getOpenFileName(self, "Выберите файл", "", f"Аудио и видео ({kinds});;Все файлы (*)")
        if path:
            self._opened(path)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        """Accept one local file."""
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()
            restyle(self, over=True)

    def dragLeaveEvent(self, _event) -> None:  # noqa: N802
        """Restore the border."""
        restyle(self, over=False)

    def dropEvent(self, event) -> None:  # noqa: N802
        """Open the file."""
        restyle(self, over=False)
        self._opened(event.mimeData().urls()[0].toLocalFile())


class FilesPage(Page):
    """Text from audio and video files."""

    def __init__(self, app):
        super().__init__("Распознавание файлов")
        self.app = app
        self.job = 0
        self.words: list = []
        self.path = Path()
        self._position = 0.0
        self.drop = DropZone(self.open)
        self.body.addWidget(self.drop)
        self.card = Card()
        self.name = label("", "cardTitle")
        self.state = label("", "ok")
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        self.times = label("", "muted")
        self.stop = button("Остановить", lambda: app.engine.cancel(self.job))
        self.card.add(row(self.name, None, self.state), self.bar, row(self.times, None, self.stop))
        self.card.hide()
        self.body.addWidget(self.card)
        result = Card("Результат")
        self.text = QTextEdit(placeholderText="Текст появится здесь. Его можно исправить перед сохранением.")
        self.text.setMinimumHeight(150)
        self.saves = [button(f"Экспорт {k}", lambda k=k: self._save(k), k == "TXT") for k in ("TXT", "DOCX", "SRT")]
        for save in self.saves:
            save.setEnabled(False)
        result.add(self.text, row(*self.saves, None))
        self.body.addWidget(result, 1)
        app.engine.progress.connect(self._progress)
        app.engine.file_done.connect(self._done)
        app.engine.failed.connect(self._failed)
        app.engine.cancelled.connect(self._cancelled)

    def open(self, path: str) -> None:
        """Start with a file."""
        if self.job:
            self.app.notice.emit("Дождитесь окончания или остановите текущий файл", "info")
            return
        if not self.app.engine.model_ready:
            self.app.model_needed.emit()
            return
        self.path, self.words, self._position = Path(path), [], 0.0
        self.text.clear()
        for save in self.saves:
            save.setEnabled(False)
        self.name.setText(self.path.name)
        self._show("Распознавание", "ok")
        self.bar.setMaximum(0)
        self.times.setText("")
        self.stop.setEnabled(True)
        self.card.show()
        self.app.load_model()
        self.job = self.app.engine.transcribe(path, self.app.language_code(), self.app.settings["output"] == "e2e")

    def _show(self, text: str, style: str) -> None:
        self.state.setObjectName(style)
        self.state.setText(text)
        restyle(self.state)

    def _finish(self, text: str) -> str:
        settings = self.app.settings
        text = apply_dictionary(text, settings["dictionary"])
        is_uzbek = guess_language(text, settings["languages"]) == "uz"
        return uzbek(text, settings["uz_alphabet"]) if is_uzbek else text

    def _progress(self, job: int, position: float, total: float, text: str) -> None:
        if job != self.job:
            return
        if position < self._position:  # The engine was restarted and began again.
            self.text.clear()
        self._position = position
        clock = lambda s: f"{int(s) // 60:02}:{int(s) % 60:02}"  # noqa: E731
        if total:
            self.bar.setMaximum(1000)
            self.bar.setValue(round(1000 * min(1, position / total)))
            self.times.setText(f"{min(100, round(100 * position / total))} % · {clock(position)} из {clock(total)}")
        else:
            self.times.setText(clock(position))
        if text:
            self.text.append(self._finish(text))

    def _done(self, job: int, words: list, seconds: float) -> None:
        if job != self.job:
            return
        self._progress(job, seconds, seconds, "")
        self.job, self.words = 0, words
        self._show("Готово" if words else "Речь не найдена", "ok" if words else "error")
        self.bar.setMaximum(1000)
        self.bar.setValue(1000)
        self.stop.setEnabled(False)
        for save in self.saves:
            save.setEnabled(bool(words))

    def _failed(self, job: int, message: str) -> None:
        if job == self.job:
            log.warning("File failed: %s", message)
            known = message.startswith("В файле")
            self._end(message if known else "Не удалось прочитать файл", "error")

    def _cancelled(self, job: int) -> None:
        if job == self.job:
            self._end("Остановлено", "muted")

    def _end(self, text: str, style: str) -> None:
        self.job = 0
        self._show(text, style)
        self.bar.setMaximum(1000)
        self.bar.setValue(0)
        self.stop.setEnabled(False)

    def _save(self, kind: str) -> None:
        suffix = kind.lower()
        start = str(self.path.with_suffix(f".{suffix}"))
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить", start, f"{kind} (*.{suffix})")
        if not path:
            return
        cues = [(s, e, self._finish(t)) for s, e, t in export.make_cues(self.words)] if kind == "SRT" else []
        try:
            export.save(
                path if path.lower().endswith(f".{suffix}") else f"{path}.{suffix}", self.text.toPlainText(), cues
            )
        except OSError as error:
            self.app.notice.emit(f"Файл не сохранён: {error.strerror}", "error")
        else:
            self.app.notice.emit("Файл сохранён", "info")


class ConverterPage(Page):
    """Uzbek alphabets."""

    MODES = {
        "cyrillic": ("Латиница", "Кириллица", translit.latin_to_cyrillic, translit.cyrillic_to_latin),
        "new": ("Старая латиница", "Новая латиница", translit.old_to_new, translit.new_to_old),
    }

    def __init__(self, app):
        super().__init__("Конвертер письменности")
        self.app = app
        self.mode, self.back = "cyrillic", False
        group = QButtonGroup(self)
        chips = []
        for key, text in (("cyrillic", "Латиница ↔ Кириллица"), ("new", "Старая ↔ Новая латиница")):
            chip = QPushButton(text, checkable=True, checked=key == self.mode)
            chip.setObjectName("chip")
            chip.clicked.connect(lambda _, k=key: self._set_mode(k))
            group.addButton(chip)
            chips.append(chip)
        self.body.addLayout(row(*chips, None))
        self.source = QTextEdit(placeholderText="Matnni shu yerga kiriting…", acceptRichText=False)
        self.target = QTextEdit(placeholderText="Текст появится здесь…", readOnly=True)
        self.names = [label("", "muted"), label("", "muted")]
        grid = QGridLayout()
        grid.setSpacing(12)
        for column, (title, field) in enumerate((("Исходный текст", self.source), ("Результат", self.target))):
            field.setMinimumHeight(260)
            grid.addLayout(row(label(title, "cardTitle"), None, self.names[column]), 0, column)
            grid.addWidget(field, 1, column)
            grid.setColumnStretch(column, 1)
        self.body.addLayout(grid, 1)
        self.convert = button("Преобразовать  →", self._convert, primary=True)
        self.convert.setEnabled(False)
        self.source.textChanged.connect(lambda: self.convert.setEnabled(bool(self.source.toPlainText().strip())))
        copy = button("Копировать", lambda: QGuiApplication.clipboard().setText(self.target.toPlainText()))
        self.body.addLayout(row(None, self.convert, button("⇄ Поменять местами", self._swap), copy, None))
        self._names()

    def _names(self) -> None:
        pair = self.MODES[self.mode][:2]
        for name, text in zip(self.names, pair[::-1] if self.back else pair, strict=True):
            name.setText(text)

    def _set_mode(self, mode: str) -> None:
        self.mode, self.back = mode, False
        self.target.clear()
        self._names()

    def _convert(self) -> None:
        self.target.setPlainText(self.MODES[self.mode][3 if self.back else 2](self.source.toPlainText()))

    def _swap(self) -> None:
        self.back = not self.back
        self.source.setPlainText(self.target.toPlainText())
        self.target.clear()
        self._names()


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
                name = f"{day:%d.%m}" if many else ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")[day.weekday()]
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
            QToolTip.showText(event.globalPosition().toPoint(), f"{day:%d.%m.%Y}: {spaced(count)} слов", self)


class StatsPage(Page):
    """How much was dictated."""

    def __init__(self, app):
        super().__init__("Статистика")
        self.app = app
        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.numbers = []
        for title in ("За сегодня", "За неделю", "Всего"):
            card = Card(spacing=2)
            number = label("0", "big")
            card.add(label(title, "muted"), number, label("слов", "muted"))
            self.numbers.append(number)
            cards.addWidget(card, 1)
        self.body.addLayout(cards)
        card = Card()
        self.period = Choice([(7, "За неделю"), (30, "За месяц")], 7, lambda _: self.shown(), width=130)
        self.bars = Bars()
        card.add(row(label("Количество слов", "cardTitle"), None, self.period), self.bars)
        self.body.addWidget(card)
        self.body.addStretch(1)
        app.history_changed.connect(lambda: self.isVisible() and self.shown())

    def shown(self) -> None:
        """Count again."""
        history = self.app.history
        week = [count for _, count in history.words_by_day(7)]
        for widget, value in zip(self.numbers, (week[-1], sum(week), history.total_words()), strict=True):
            widget.setText(spaced(value))
        self.bars.show_data(history.words_by_day(self.period.currentData()))
