"""The page "Файлы": a queue of recordings, their texts and a player that follows the words."""

from bisect import bisect_right
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QSlider,
    QTextEdit,
    QVBoxLayout,
)

from speechpad import export
from speechpad.files import DONE, EMPTY, FAILED, STOPPED, WAITING, WORKING, Item, save_all
from speechpad.i18n import tr
from speechpad.languages import guess_language
from speechpad.smart import markup
from speechpad.ui import theme
from speechpad.ui.answer import reader
from speechpad.ui.pages import LessonBar, progress
from speechpad.ui.widgets import Card, Choice, Page, button, label, restyle, row, write

_START, _END = (QTextCharFormat.Property.UserProperty + i for i in (1, 2))
STATES = {
    WAITING: ("В очереди", "muted"),
    WORKING: ("Распознавание", "ok"),
    DONE: ("Готово", "ok"),
    EMPTY: ("Речь не найдена", "error"),
    FAILED: ("Ошибка", "error"),
    STOPPED: ("Остановлено", "muted"),
}


class DropZone(QFrame):
    """The area for dragged files."""

    def __init__(self, opened):
        super().__init__()
        self.setObjectName("drop")
        self.setAcceptDrops(True)
        self.setMinimumHeight(130)
        self._opened = opened
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        picture = label()
        picture.setPixmap(theme.icon_pixmap("upload", theme.colors["accent"], 30))
        for widget in (
            picture,
            label(tr("Перетащите сюда один или несколько аудио- или видеофайлов"), "cardTitle"),
            button(tr("Выбрать файлы"), self._choose),
        ):
            layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignHCenter)

    def _choose(self) -> None:
        kinds = "*.mp3 *.wav *.m4a *.ogg *.opus *.flac *.aac *.wma *.amr *.mp4 *.mkv *.avi *.mov *.webm *.wmv *.3gp"
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Выберите файлы"), "", tr("Аудио и видео ({kinds});;Все файлы (*)", kinds=kinds)
        )
        if paths:
            self._opened(paths)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        """Accept local files."""
        urls = event.mimeData().urls()
        if urls and all(url.isLocalFile() for url in urls):
            event.acceptProposedAction()
            restyle(self, over=True)

    def dragLeaveEvent(self, _event) -> None:  # noqa: N802
        """Restore the border."""
        restyle(self, over=False)

    def dropEvent(self, event) -> None:  # noqa: N802
        """Open the files."""
        restyle(self, over=False)
        self._opened([url.toLocalFile() for url in event.mimeData().urls()])


class Transcript(QTextEdit):
    """A text whose words know their time, also after corrections by hand."""

    left = Signal()  # The cursor went away: a correction is finished.

    def __init__(self, clicked):
        super().__init__(acceptRichText=False)
        self.setPlaceholderText(tr("Текст появится здесь. Его можно исправить перед сохранением."))
        self.setMinimumHeight(170)
        self._clicked = clicked
        self._starts: list[tuple[float, int, int]] | None = None  # Time and place of each word, found when needed.
        self.textChanged.connect(self._forget)

    def _forget(self) -> None:
        self._starts = None

    def show_lines(self, lines: list[export.Line]) -> None:
        """Show a finished text."""
        self.clear()
        cursor = self.textCursor()
        cursor.beginEditBlock()
        for number, line in enumerate(lines):
            if number:
                cursor.insertBlock()
            for index, (word, start, end) in enumerate(line):
                form = QTextCharFormat()
                form.setProperty(_START, float(start))
                form.setProperty(_END, float(end))
                cursor.insertText(word if index == 0 else f" {word}", form)
        cursor.endEditBlock()
        self.moveCursor(QTextCursor.MoveOperation.Start)
        self.document().clearUndoRedoStacks()

    def _pieces(self):
        """Yield `(line number, position, text, start, end)` for every part with one time."""
        block, number = self.document().begin(), 0
        while block.isValid():
            parts = block.begin()
            while not parts.atEnd():
                piece = parts.fragment()
                form = piece.charFormat()
                start = form.property(_START)
                yield number, piece.position(), piece.text(), start, form.property(_END) if start is not None else None
                parts += 1
            block, number = block.next(), number + 1

    def lines(self) -> list[export.Line]:
        """Return the text with the times. What was typed by hand gets the time of its neighbours."""
        result: list[export.Line] = [[] for _ in range(self.document().blockCount())]
        last, gap = 0.0, True  # `gap`: the part before ended with a space.
        for number, _, text, start, end in self._pieces():
            start = last if start is None else start
            end = start if end is None else end
            last = end
            line = result[number]
            words = text.split()
            if line and words and not text[0].isspace() and not gap:
                word, begin, _ = line[-1]
                line[-1] = (word + words.pop(0), begin, end)
            gap = text[-1:].isspace()
            line += [(word, start, end) for word in words]
        return result

    def _words(self) -> list[tuple[float, int, int]]:
        if self._starts is None:
            self._starts = sorted(
                (start, place + len(text) - len(text.lstrip()), place + len(text))
                for _, place, text, start, _ in self._pieces()
                if start is not None and text.strip()
            )
        return self._starts

    def time_at(self, position: int) -> float | None:
        """Return the time of the word at a place of the text."""
        for start, begin, end in self._words():
            if begin <= position <= end:
                return start
        return None

    def mark(self, seconds: float | None) -> None:
        """Show which word is heard now."""
        words = self._words() if seconds is not None else []
        index = bisect_right(words, (seconds or 0.0, 1 << 60, 0)) - 1
        if index < 0:
            self.setExtraSelections([])
            return
        selection = QTextEdit.ExtraSelection()
        selection.cursor = QTextCursor(self.document())
        selection.cursor.setPosition(words[index][1])
        selection.cursor.setPosition(words[index][2], QTextCursor.MoveMode.KeepAnchor)
        selection.format.setBackground(QColor(theme.colors["accent2"]))
        selection.format.setForeground(QColor(theme.colors["accent"]))
        self.setExtraSelections([selection])

    def focusOutEvent(self, event) -> None:  # noqa: N802
        """Tell that a correction is finished."""
        super().focusOutEvent(event)
        self.left.emit()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        """Tell where a click without a selection went."""
        super().mouseReleaseEvent(event)
        cursor = self.textCursor()
        if event.button() == Qt.MouseButton.LeftButton and not cursor.hasSelection():
            time = self.time_at(cursor.position())
            if time is not None:
                self._clicked(time)


class FilesPage(Page):
    """Text from audio and video files."""

    def __init__(self, app):
        super().__init__(tr("Распознавание файлов"))
        self.app, self.queue, self.player = app, app.files, app.player
        self.item: Item | None = None
        self.drop = DropZone(self.open)
        self.body.addWidget(self.drop)

        self.card = Card()
        self.heading = label("", "cardTitle")
        self.stop_all = button(tr("Остановить всё"), self.queue.stop_all)
        self.remove = button(tr("Убрать из списка"), self._remove)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Файлы"))
        self.list.currentRowChanged.connect(self._chosen)
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        self.times = label("", "muted")
        self.stop = button(tr("Остановить"), lambda: self.item and self.queue.stop(self.item))
        self.card.add(row(self.heading, None, self.remove, self.stop_all), self.list)
        self.card.add(self.bar, row(self.times, None, self.stop))
        self.body.addWidget(self.card)

        result = Card()
        self.name = label("", "cardTitle")
        self.state = label("", "ok")
        self.text = Transcript(self._clicked)
        self.text.textChanged.connect(self._edited)
        self.text.left.connect(self._learn)
        self.view = QTextEdit(readOnly=True)
        self.view.setAccessibleName(tr("С форматированием"))
        self.view.setMinimumHeight(170)
        self.view.hide()
        looks = [("formatted", tr("С форматированием")), ("plain", tr("По словам, со временем"))]
        self.look = Choice(looks, "formatted", lambda _: self.refresh(), width=230)
        self.look.setAccessibleName(tr("Какой текст показать и сохранить"))
        self.format = button(tr("Отформатировать"), lambda: self.item and self.queue.format(self.item))
        self.format.setToolTip(tr("Разделить текст на абзацы с заголовками. Слова не меняются, интернет не нужен"))
        self.formatting = label("", "muted", wrap=True)
        self.play = button(tr("Слушать"), self._play)
        self.slider = QSlider(Qt.Orientation.Horizontal, maximum=1000)
        self.slider.setAccessibleName(tr("Место в записи"))
        self.slider.sliderReleased.connect(self._slid)
        self.clock = label("", "muted")
        self.click = QCheckBox(tr("Слушать со слова, на которое нажали"))
        self.click.clicked.connect(lambda on: app.change(click_play=on))
        self.sound = row(self.play, self.slider, self.clock)
        self.sound.setStretch(1, 1)
        kinds = [(key, tr(title)) for key, (title, _) in export.KINDS.items()]
        self.kind = Choice(kinds, "txt", lambda _: None, width=190)
        self.kind.setAccessibleName(tr("Формат файла"))
        self.save = button(tr("Сохранить…"), self._save, primary=True)
        self.save_every = button(tr("Сохранить все в папку…"), self._save_every)
        result.add(row(self.name, None, self.state), row(self.format, self.look, self.formatting, None))
        result.add(self.text, self.view, LessonBar(app, "files"), self.sound, self.click)
        self.reader = reader(app, lambda: self.item.text, lambda: self.item.path.name)
        result.add(row(self.kind, self.save, self.save_every, None, self.reader))
        self.body.addWidget(result, 1)

        self._loading = False
        self._before = ""  # The text before the correction that goes on.
        self._shown: list | None = None  # The formatted text on the screen.
        self._timer = QTimer(self, interval=150, timeout=self._follow)  # Runs only while a file plays.
        self.queue.changed.connect(self.refresh)
        self.queue.advanced.connect(self._advanced)
        app.settings_changed.connect(self._settings)
        self._settings()
        if self.queue.items:  # The page was built anew, for example for another language.
            self.item = self.queue.current or self.queue.items[-1]
        self.refresh()
        self._show_text()

    def open(self, paths: list[str]) -> None:
        """Add files to the queue."""
        new = self.queue.add(paths)
        if new and (self.item is None or self.item.state != WORKING):
            self._select(new[0])

    def _settings(self) -> None:
        self.click.setChecked(self.app.settings["click_play"])

    def _select(self, item: Item | None) -> None:
        if item is not self.item:
            self._learn()
            self.player.stop()
            self.item = item
            self._show_text()
        self.refresh()

    def _chosen(self, index: int) -> None:
        if not self._loading and 0 <= index < len(self.queue.items):
            self._select(self.queue.items[index])

    def _remove(self) -> None:
        if self.item and self.item.state != WORKING:
            index = self.queue.items.index(self.item)
            gone, self.item = self.item, None
            self.player.stop()
            self.queue.remove(gone)
            left = self.queue.items
            self._select(left[min(index, len(left) - 1)] if left else None)
            self._show_text()

    # What is on the screen ---------------------------------------------------------------------

    def refresh(self) -> None:
        """Show the list and the state of the chosen file."""
        items, item = self.queue.items, self.item
        self._loading = True
        while self.list.count() > len(items):
            self.list.takeItem(self.list.count() - 1)
        while self.list.count() < len(items):
            self.list.addItem(QListWidgetItem())
        for index, entry in enumerate(items):
            line, state = self.list.item(index), tr(STATES[entry.state][0])
            line.setText(f"{entry.path.name}  ·  {state}")
            line.setForeground(QColor(theme.colors["red" if entry.state in (FAILED, EMPTY) else "text"]))
        if item in items:
            self.list.setCurrentRow(items.index(item))
        self._loading = False
        self.list.setFixedHeight(min(6, max(1, len(items))) * 32 + 10)
        self.card.setVisible(bool(items))
        ready = sum(i.state == DONE for i in items)
        self.heading.setText(tr("Файлы: готово {ready} из {all}", ready=ready, all=len(items)))
        self.stop_all.setVisible(sum(i.state in (WAITING, WORKING) for i in items) > 1)
        self.remove.setEnabled(item is not None and item.state != WORKING)
        self.stop.setEnabled(item is not None and item.state in (WAITING, WORKING))
        self.save_every.setVisible(ready > 1)
        done = item is not None and item.state == DONE
        self.save.setEnabled(done)
        self.reader.setEnabled(done)
        self.kind.setEnabled(done)
        self.text.setReadOnly(not done)
        for widget in (self.play, self.slider, self.click):
            widget.setEnabled(done)
        self.name.setText(item.path.name if item else tr("Результат"))
        text, style = STATES[item.state] if item else ("", "muted")
        self.state.setObjectName(style)
        self.state.setText(tr(item.problem or text) if item else "")
        restyle(self.state)
        if done and item.lines and not self.text.toPlainText():
            self._show_text()
        self._show_formatting()
        self._progress()
        self._follow()

    @property
    def _formatted(self) -> bool:
        """Whether the person wants to see and to save the formatted texts."""
        return self.look.currentData() == "formatted"

    def _show_formatting(self) -> None:
        item = self.item
        done, blocks = item is not None and item.state == DONE, item.blocks if item else []
        busy = item is not None and item.formatting
        self.format.setVisible(done and not blocks)
        self.format.setText(tr("Остановить форматирование") if busy else tr("Отформатировать"))
        self.look.setVisible(bool(blocks))
        write(self.formatting, progress(item.job) if item and item.job else "")
        formatted = bool(blocks) and self._formatted
        if formatted and blocks is not self._shown:
            self.view.setHtml(markup.to_html(blocks))
            self._shown = blocks
        self.view.setVisible(formatted)
        self.text.setVisible(not formatted)

    def _show_text(self) -> None:
        self._loading = True
        self._before = ""
        if self.item is None:
            self.text.clear()
        elif self.item.state == DONE:
            self.text.show_lines(self.item.lines)
        else:
            self.text.setPlainText(self.item.text)
        self._loading = False

    def _progress(self) -> None:
        item = self.item
        working = item is not None and item.state == WORKING
        self.bar.setVisible(working)
        self.stop.setVisible(item is not None and item.state in (WAITING, WORKING))
        self.times.setVisible(working)
        if not working:
            return
        position, total = export.short_clock(item.position), item.total
        self.bar.setMaximum(1000 if total else 0)  # Without a length the bar only shows that something goes on.
        if total:
            part = min(1.0, item.position / total)
            self.bar.setValue(round(1000 * part))
            values = {"percent": round(100 * part), "position": position, "total": export.short_clock(total)}
            self.times.setText(tr("{percent} % · {position} из {total}", **values))
        else:
            self.times.setText(position)

    def _advanced(self, item: Item, text: str) -> None:
        if item is self.item:
            self._progress()
            if text:
                self.text.append(text)

    def _edited(self) -> None:
        if not self._loading and self.item and self.item.state == DONE:
            self._before = self._before or self.item.text
            self.queue.edit(self.item, self.text.lines())

    def _learn(self) -> None:
        """Look which words were corrected since the last time."""
        if self._before and self.item:
            old, self._before = self._before, ""
            lang = guess_language(old, self.item.settings["languages"])
            self.app.learn(old, self.item.text, lang, place="files")

    # Sound -------------------------------------------------------------------------------------

    def _clicked(self, time: float) -> None:
        if self.app.settings["click_play"] and self.item and self.item.state == DONE:
            self._listen(time)

    def _listen(self, start: float) -> None:
        if self.app.recording:
            return
        self.player.play(str(self.item.path), start)
        self._timer.start()
        self._follow()

    def _play(self) -> None:
        if self.player.playing:
            self.player.pause()
            self._follow()
        elif self.item:
            same = self.player.path == str(self.item.path) and self.player.position < self.item.total - 0.3
            self._listen(self.player.position if same else 0.0)

    def _slid(self) -> None:
        if self.item and self.item.total:
            self._listen(self.slider.value() / 1000 * self.item.total)

    def _follow(self) -> None:
        """Show the place of the player."""
        item, player = self.item, self.player
        playing = player.playing
        if not playing:
            self._timer.stop()
            if player.failed:
                player.failed = False
                self.app.notice.emit(tr("Не удалось воспроизвести запись"), "error")
        own = item is not None and player.path == str(item.path)
        self.play.setText(tr("Пауза") if playing and own else tr("Слушать"))
        self.play.setIcon(theme.icon("stop" if playing and own else "play", filled=True, size=14))
        total = item.total if item and item.state == DONE else 0.0
        position = min(player.position, total) if own else 0.0
        if not self.slider.isSliderDown():
            self.slider.setValue(round(1000 * position / total) if total else 0)
        self.clock.setText(f"{export.short_clock(position)} / {export.short_clock(total)}" if total else "")
        self.text.mark(position if playing and own else None)

    def hidden(self) -> None:
        """Stop the sound."""
        self._learn()
        self.player.pause()
        self._follow()

    # Files -------------------------------------------------------------------------------------

    def _save(self) -> None:
        kind = self.kind.currentData()
        title, suffix = export.KINDS[kind]
        start = str(self.item.path.with_suffix(f".{suffix}"))
        path, _ = QFileDialog.getSaveFileName(self, tr("Сохранить"), start, f"{tr(title)} (*.{suffix})")
        if not path:
            return
        path = path if path.lower().endswith(f".{suffix}") else f"{path}.{suffix}"
        try:
            export.save(path, kind, self.item.lines, self.item.path.name, self.item.blocks if self._formatted else [])
        except OSError as error:
            self.app.notice.emit(tr("Файл не сохранён: {reason}", reason=error.strerror), "error")
        else:
            self.app.notice.emit(tr("Файл сохранён"), "info")

    def _save_every(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("Папка для сохранения"))
        if not folder:
            return
        try:
            count = save_all(self.queue.items, Path(folder), self.kind.currentData(), self._formatted)
        except OSError as error:
            self.app.notice.emit(tr("Файл не сохранён: {reason}", reason=error.strerror), "error")
        else:
            self.app.notice.emit(tr("Сохранено файлов: {count}", count=count), "info")
