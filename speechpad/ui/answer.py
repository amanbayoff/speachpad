"""The window of a task for an AI service: the task, the waiting, the answer. Only its buttons write anything."""

import re
import sys
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QKeyEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QPlainTextEdit, QProgressBar, QWidget

from speechpad import connections, export, tasks
from speechpad.i18n import tr
from speechpad.smart import markup
from speechpad.talk import CHOOSE, PROBLEM, READY, WAIT, WRITE, Talk
from speechpad.ui import theme
from speechpad.ui.dialogs import EntryDialog
from speechpad.ui.frame import Dialog
from speechpad.ui.widgets import Choice, button, label, row
from speechpad.win import desktop

WIDTH = 560


class Order(QPlainTextEdit):
    """The field of a task. Enter sends it, Shift+Enter begins a new line."""

    def __init__(self, send):
        super().__init__(tabChangesFocus=True)
        self._send = send

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        """Send with Enter."""
        shift = event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not shift:
            self._send()
        else:
            super().keyPressEvent(event)


def of_connection(connection: dict | None) -> str:
    """Say which service and which model get a text."""
    if connection is None:
        return ""
    return " · ".join(filter(None, (connection["name"], connection["model"], connections.place(connection))))


def reader(app, text, source):
    """Return the button that gives a whole recording to an AI service. `text` and `source` are functions."""

    def choose() -> None:
        menu = QMenu(result)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        for action in (tasks.SUMMARY, tasks.TASKS, tasks.QUESTION):
            title = tr("Задать вопрос…") if action == tasks.QUESTION else tasks.title(tasks.Task(action), {})
            menu.addAction(title, lambda a=action: app.assist.read(a, text(), source()))
        menu.popup(result.mapToGlobal(result.rect().bottomLeft()))

    result = button(tr("ИИ  ▾"), choose)
    result.setIcon(theme.icon("spark", theme.colors["violet"], 16))
    result.setToolTip(tr("Краткое содержание, задачи или ответ на вопрос. Текст уйдёт в подключённый сервис"))
    return result


class Speech:
    """Records a text for a field instead of a program."""

    def __init__(self, app, field: QPlainTextEdit, told):
        self.app, self.field, self._told = app, field, told
        self.recording = self.gone = False

    def toggle(self) -> None:
        """Start or stop. Another recording is not disturbed."""
        if self.app.recording:
            if self.recording:
                self.app.stop_recording()
        else:
            self.recording = True  # Before the state changes: the button follows it.
            self.recording = self.app.start_recording(done=self.heard)

    def heard(self, text: str, note: str) -> None:
        """Write what was said at the cursor. The person sees it before anything is sent."""
        self.recording = False
        if self.gone:  # The person has closed the window and does not want the text.
            return
        if text:
            before = self.field.toPlainText()[: self.field.textCursor().selectionStart()]
            self.field.insertPlainText((" " if before and not before[-1].isspace() else "") + text)
        self._told(note)

    def forget(self) -> None:
        """The field goes away."""
        self.gone = True
        self._told = lambda note: None
        if self.recording and self.app.recording:
            self.app.cancel_recording()


class AnswerWindow(Dialog):
    """One task. It stays open until the person closes it or uses the text."""

    def __init__(self, app, talk: Talk):
        super().__init__(None, tr("SpeechPad: ИИ"), resizable=True)
        self.app, self.talk = app, talk
        if not talk.source:  # A long recording takes its time: its window may go behind the others.
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self.setMinimumWidth(WIDTH)
        self._work = None  # The work whose answer is in the field.
        self._ended = False
        self.title, self.service = label("", "subtitle"), label("", "onlineTitle")
        self.source = label("", "muted", wrap=True)
        self.body.addWidget(self.title)
        self.body.addWidget(self.service)
        self.body.addWidget(self.source)

        self.order = Order(self._send)
        self.order.setAccessibleName(tr("Задание"))
        question = talk.task.action == tasks.QUESTION
        self.order.setPlaceholderText(
            tr("Что вы хотите узнать из этой записи?")
            if question
            else tr("Что сделать? Например: ответь вежливым отказом")
        )
        self.order.setFixedHeight(84)
        self.speech = Speech(app, self.order, self._told)
        self.mic = button(tr("Сказать"), self.speech.toggle)
        self.note = label("", "muted", wrap=True)
        self.keep = button(tr("Сохранить в меню…"), self._keep)
        self.send = button(tr("Отправить"), self._send, primary=True)
        self.writing = QWidget()
        self.writing.setLayout(row(self.mic, self.keep, self.note, None, self.send))
        self.writing.layout().setContentsMargins(0, 0, 0, 0)
        self.order.textChanged.connect(self._typed)
        self.body.addWidget(self.order)
        self.body.addWidget(self.writing)

        self.choosing = QWidget()
        self.choice = Choice([], None, lambda _: None, 300)
        self.choice.setAccessibleName(tr("Подключение"))
        self.choosing.setLayout(row(self.choice, button(tr("Использовать"), self._choose, primary=True), None))
        self.choosing.layout().setContentsMargins(0, 0, 0, 0)
        self.body.addWidget(self.choosing)

        self.progress = QProgressBar(textVisible=False)
        self.wait = label("", "muted")
        self.cancel = button(tr("Отменить"), self._cancel)
        self.waiting = QWidget()
        self.waiting.setLayout(row(self.wait, None, self.cancel))
        self.waiting.layout().setContentsMargins(0, 0, 0, 0)
        self.body.addWidget(self.progress)
        self.body.addWidget(self.waiting)

        self.problem = label("", "error", wrap=True)
        self.body.addWidget(self.problem)
        self.answer = QPlainTextEdit(tabChangesFocus=True)
        self.answer.setAccessibleName(tr("Ответ ИИ"))
        self.answer.setMinimumHeight(190)
        self.body.addWidget(self.answer, 1)
        self.use = button("", lambda: app.assist.take(talk, self.answer.toPlainText()), primary=True)
        self.copy = button(tr("Копировать"), self._copy)
        self.again = button(tr("Ещё раз"), self._again)
        self.setup = button(tr("Настроить подключение"), self._setup)
        self.save = button(tr("Сохранить…"), self._save)
        self.leave = button(tr("Закрыть"), self._end)
        # Enter presses these when they have the focus. It must not cancel: the Enter of the menu may still be down.
        for item in (self.setup, self.leave, self.cancel, self.send, self.mic, self.keep):
            item.setAutoDefault(False)
        self.body.addLayout(row(self.use, self.copy, self.save, self.again, self.setup, None, self.leave))
        talk.changed.connect(self.refresh)
        app.status_changed.connect(self._speech_state)

    def present(self) -> None:
        """Show it near the place where the person is, with the keyboard."""
        modal = QApplication.activeModalWidget() is not None  # A dialog of ours would keep the keyboard.
        self.setWindowModality(Qt.WindowModality.ApplicationModal if modal else Qt.WindowModality.NonModal)
        self.refresh()
        self.adjustSize()
        cursor = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = min(max(cursor.x() - self.width() // 2, area.left() + 8), area.right() - self.width() - 8)
        y = min(max(cursor.y() + 16, area.top() + 8), area.bottom() - max(self.height(), 460) - 8)
        self.move(QPoint(max(x, area.left()), max(y, area.top())))
        self.show()
        self.raise_()
        if sys.platform == "win32":
            desktop.bring(int(self.winId()))
        self.activateWindow()
        self._focus()

    def _focus(self) -> None:
        state = self.talk.state
        target = {
            WRITE: self.order,
            CHOOSE: self.choice,
            WAIT: self.cancel,
            READY: self.copy if self.use.isHidden() else self.use,
            PROBLEM: self.again,
        }
        target[state].setFocus()

    def refresh(self) -> None:
        """Show the state of the task."""
        talk, state = self.talk, self.talk.state
        self.title.setText(talk.title)
        self.service.setText(of_connection(talk.connection))
        self.service.setVisible(bool(self.service.text()))
        words = len(talk.text.split())
        if talk.source:
            self.source.setText(tr("{name} · слов: {count}", name=talk.source, count=words))
        elif words:
            self.source.setText(tr("Выделено слов: {count}", count=words))
        else:
            self.source.setText(tr("Текст не выделен: ответ можно вставить у курсора"))
        if talk.writable and not self.order.toPlainText() and talk.task.order:
            self.order.setPlainText(talk.task.order)
        write = talk.writable and state in (WRITE, READY, PROBLEM)
        self.order.setVisible(write)
        self.writing.setVisible(write)
        self.choosing.setVisible(state == CHOOSE)
        if state == CHOOSE:
            self.problem.setText(
                tr("Подключение для этого действия не выбрано или удалено. Выберите, куда отправлять текст.")
            )
            rows = [(c["id"], of_connection(c)) for c in self.app.settings["ai_connections"]]
            self.choice.fill(rows, None)
        else:
            self.problem.setText(talk.problem[:1].upper() + talk.problem[1:])
        self.problem.setVisible(state in (CHOOSE, PROBLEM))
        self.progress.setVisible(state == WAIT)
        self.waiting.setVisible(state == WAIT)
        if state == WAIT:
            work = talk.work
            many = work.total > 1
            self.progress.setRange(0, work.total if many else 0)
            self.progress.setValue(work.step)
            part = tr("Часть {part} из {parts}", part=min(work.step + 1, work.total), parts=work.total)
            self.wait.setText((f"{part}. " if many else tr("Ждём ответ. ")) + tr("Esc — отменить"))
        ready = state == READY
        if ready and self._work is not talk.work:
            self._work = talk.work
            self.answer.setPlainText(talk.result)
        self.answer.setVisible(ready)
        self.use.setText(tr("Заменить") if talk.text else tr("Вставить"))
        self.use.setVisible(ready and not talk.source and not talk.place.table)
        self.copy.setVisible(ready)
        self.save.setVisible(ready and bool(talk.source))
        self.again.setVisible(state in (READY, PROBLEM))
        self.setup.setVisible(state in (CHOOSE, PROBLEM))
        self._typed()
        self._speech_state()
        if self.isVisible():
            self._focus()

    def _typed(self) -> None:
        there = bool(self.order.toPlainText().strip())
        self.send.setEnabled(there)
        self.keep.setVisible(there and self.talk.task.action == tasks.ASK)

    def _speech_state(self) -> None:
        if self._ended:  # Windows tells about the lost focus only when the window is hidden already.
            return
        self.app.assist.hears = self._hear if self.isActiveWindow() and self.order.isVisible() else None
        if not self.app.dictating:  # For example because the microphone did not open.
            self.speech.recording = False
        mine = self.speech.recording and self.app.recording
        self.mic.setText(tr("Остановить запись") if mine else tr("Сказать"))
        self.mic.setIcon(theme.icon("stop" if mine else "mic", theme.colors["red" if mine else "text"], filled=mine))
        self.mic.setEnabled(mine or not self.app.dictating)

    def _told(self, note: str) -> None:
        self.note.setText(note)
        self.order.setFocus()
        self._speech_state()

    # What the person does ----------------------------------------------------------------------

    def _send(self) -> None:
        if self.order.toPlainText().strip() and not self.app.dictating:
            self.talk.order(self.order.toPlainText())

    def _choose(self) -> None:
        self.talk.choose(self.choice.currentData())

    def _again(self) -> None:
        if self.talk.writable and self.talk.state == READY:
            self._send()
        else:
            self.talk.retry()

    def _copy(self) -> None:
        self.app.copy(self.answer.toPlainText(), [])
        self.app.notice.emit(tr("Текст скопирован"), "info")

    def _setup(self) -> None:
        self._end()
        self.app.assist.page.emit("ai")

    def _end(self) -> None:
        self.app.assist.end(self.talk)

    def _save(self) -> None:
        """Save the answer. The recording and its text stay as they are."""
        name = re.sub(r"\.[A-Za-z]\w{1,4}$", "", self.talk.source)  # Of a file, but not the date of a dictation.
        name = re.sub(r'[<>:"/\\|?*]', "", f"{name}. {self.talk.title}.txt")
        start = str(Path.home() / name)
        path, kind = QFileDialog.getSaveFileName(self, tr("Сохранить"), start, "TXT (*.txt);;DOCX (*.docx);;MD (*.md)")
        if not path:
            return
        suffix = Path(path).suffix.lower().lstrip(".")
        if suffix not in export.FORMATTED:
            suffix = kind[:4].strip(" (").lower()
            path += f".{suffix}"
        blocks = markup.paragraphs(self.answer.toPlainText())
        try:
            export.save(path, suffix, [], self.talk.title, blocks)
        except OSError as error:
            self.app.notice.emit(tr("Файл не сохранён: {reason}", reason=error.strerror), "error")
        else:
            self.app.notice.emit(tr("Файл сохранён"), "info")

    def _keep(self) -> None:
        text = self.order.toPlainText().strip()
        dialog = EntryDialog(self, tr("Сохранить в меню"), [("name", tr("Название действия"), "", None)])
        if not dialog.exec():
            return
        self.talk.task = tasks.Task(tasks.ASK, text[: tasks.MAX_ORDER])
        if self.talk.keep(dialog.values()["name"]):
            self.app.notice.emit(tr("Действие появилось в меню"), "info")
        else:
            self.app.notice.emit(tr("Своих действий уже слишком много"), "warning")

    def _cancel(self) -> None:
        if self.talk.writable:
            self.talk.rewrite()
        else:
            self._end()

    def reject(self) -> None:
        """Esc and the cross: a request is cancelled, a recording is forgotten, else the window is closed."""
        if self.speech.recording and self.app.recording:
            self.app.cancel_recording()
        elif self.talk.state == WAIT:
            self._cancel()
        else:
            self._end()

    def event(self, event) -> bool:
        """While the task is being written the usual hotkey dictates into its field."""
        result = super().event(event)
        if event.type() in (QEvent.Type.WindowActivate, QEvent.Type.WindowDeactivate):
            self._speech_state()
        return result

    def _hear(self):
        self.speech.recording = True
        return self.speech.heard

    def finish(self) -> None:
        """Close it for good. From here on it must never ask for a dictation again: it is deleted soon."""
        self._ended = True
        self.app.assist.hears = None
        self.speech.forget()
        self.talk.changed.disconnect(self.refresh)
        self.app.status_changed.disconnect(self._speech_state)
        self.hide()
        self.deleteLater()


class TextWindow(Dialog):
    """A finished text that must not go into another program: the person can read, correct and copy it."""

    def __init__(self, app, title: str, note: str, text: str, blocks: list):
        super().__init__(None, tr("SpeechPad: готовый текст"), resizable=True)
        self.app, self._text, self._blocks = app, text, blocks
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self.setMinimumWidth(WIDTH)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)  # The person is typing or speaking elsewhere.
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.body.addWidget(label(title, "subtitle", wrap=True))
        self.body.addWidget(label(note, "muted", wrap=True))
        self.text = QPlainTextEdit(tabChangesFocus=True)
        self.text.setAccessibleName(tr("Готовый текст"))
        self.text.setPlainText(text)
        self.text.setMinimumHeight(190)
        self.body.addWidget(self.text, 1)
        self.copy = button(tr("Копировать"), self._copy, primary=True)
        self.leave = button(tr("Закрыть"), self.close)
        self.leave.setAutoDefault(False)
        self.body.addLayout(row(self.copy, None, self.leave))
        app.windows_with_text += 1
        self._counted = True

    def present(self, active: bool = False) -> None:
        """Show it in the middle of the screen where the person works."""
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, not active)
        self.adjustSize()
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        self.move(area.center() - self.rect().center())
        self.show()
        self.raise_()
        if active:
            if sys.platform == "win32":
                desktop.bring(int(self.winId()))
            self.activateWindow()
            self.copy.setFocus()

    def _copy(self) -> None:
        text = self.text.toPlainText()
        self.app.copy(text, self._blocks if text == self._text else [])
        self.app.notice.emit(tr("Текст скопирован"), "info")

    def done(self, result: int) -> None:
        """Also after Esc and the cross."""
        if self._counted:
            self._counted = False
            self.app.windows_with_text -= 1
            self.app.used()
        super().done(result)
