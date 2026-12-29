"""The requests to AI services that are going on. A dictation always comes before them."""

import logging

from PySide6.QtCore import QObject, QTimer, Signal

from speechpad import ai, connections, tasks
from speechpad.ai import AiError
from speechpad.i18n import tr
from speechpad.tasks import Task

log = logging.getLogger(__name__)
AGAIN_MS = 2000  # A service that was busy gets this time before the only second attempt.
RUNNING, DONE, FAILED, STOPPED = "running", "done", "failed", "stopped"


class Work:
    """One task with one text. It goes to one connection and never to another one."""

    def __init__(self, task: Task, text: str, connection: dict, urgent: bool):
        self.task, self.text, self.connection, self.urgent = task, text, dict(connection), urgent
        self.state = RUNNING
        self.result = self.problem = ""
        self.step, self.total = 0, tasks.count(task, text, tasks.piece(connection))
        self.steps = tasks.steps(task, text, connection)
        self.asked: tasks.Asked = next(self.steps)
        self.number = 0  # Of the request that is under way.
        self.tried = False  # The request has failed once already.

    @property
    def open(self) -> bool:
        """Whether it is not finished yet."""
        return self.state == RUNNING


class Works(QObject):
    """Sends the requests of all tasks and puts the answers together."""

    changed = Signal(object)  # A `Work` has gone a step further or has ended.

    def __init__(self, app, assistant: ai.Assistant):
        super().__init__(app)
        self._app, self._assistant = app, assistant
        self._numbers = 0
        self._works: list[Work] = []
        assistant.done.connect(self._answered)
        app.status_changed.connect(self._go_on)

    @property
    def busy(self) -> bool:
        """Whether an answer is awaited."""
        return bool(self._works)

    def start(self, task: Task, text: str, connection: dict, urgent: bool = False) -> Work:
        """Begin a task. `urgent` is the text of a dictation. Raises `AiError` when nothing can be sent."""
        if not connection["model"].strip():
            raise AiError(tr("не указана модель"))
        ai.address(connection["url"])
        if problem := tasks.refusal(task, text, connection):
            raise AiError(problem)
        work = Work(task, text, connection, urgent)
        self._works.append(work)
        self._send(work)
        return work

    def cancel(self, work: Work) -> None:
        """Forget a task. An answer that comes later goes nowhere."""
        if work in self._works:
            self._end(work, STOPPED)

    def retry(self, work: Work) -> None:
        """Ask once more for what has failed. The parts that are finished stay."""
        if work.state in (FAILED, STOPPED):
            work.state, work.problem, work.tried = RUNNING, "", False
            self._works.append(work)
            self._send(work)
            self.changed.emit(work)

    def stop_all(self) -> None:
        """Forget everything."""
        for work in list(self._works):
            self.cancel(work)

    def _send(self, work: Work) -> None:
        if work.number or work not in self._works:
            return
        if not work.urgent and self._app.dictating:  # `status_changed` brings us back.
            return
        self._numbers += 1
        work.number = self._numbers
        order, message, _ = work.asked
        self._assistant.ask(work.number, work.connection, connections.key_of(work.connection), order, message)

    def _go_on(self) -> None:
        for work in list(self._works):
            self._send(work)

    def _answered(self, number: int, text: str, problem: AiError | None) -> None:
        work = next((w for w in self._works if w.number == number), None)
        if work is None:
            return
        work.number = 0
        if problem is None and len(text) > work.asked[2]:
            log.warning("AI answered with %d letters, that is too much", len(text))
            problem = AiError(tr("ответ слишком длинный"))
        if problem is not None:
            if problem.again and not work.tried:
                work.tried = True
                work.number = -1  # Nothing else may send it until then.
                QTimer.singleShot(AGAIN_MS, self, lambda: self._once_more(work))
                return
            work.problem = str(problem)
            self._end(work, FAILED)
            return
        work.tried = False
        work.step += 1
        try:
            work.asked = work.steps.send(text)
        except StopIteration as end:
            work.result = tasks.finished(work.task, work.text, end.value, self._app.settings["uz_alphabet"])
            self._end(work, DONE)
            return
        work.total = max(work.total, work.step + 1)
        self._send(work)
        self.changed.emit(work)

    def _once_more(self, work: Work) -> None:
        if work in self._works and work.number == -1:
            work.number = 0
            self._send(work)

    def _end(self, work: Work, state: str) -> None:
        self._works.remove(work)
        if work.number > 0:
            self._assistant.cancel(work.number)
        work.number, work.state = 0, state
        log.info("AI: %s, %d of %d requests", state, work.step, work.total)
        self.changed.emit(work)
        self._app.used()
