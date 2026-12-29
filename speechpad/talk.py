"""One task that a person gives to an AI service, from the choice in the menu to the text that goes back.

The window only shows it. Nothing is written anywhere until the person presses a button.
"""

from PySide6.QtCore import QObject, Signal

from speechpad import actions, connections, tasks, works
from speechpad.ai import AiError
from speechpad.i18n import tr
from speechpad.selection import Place
from speechpad.tasks import ASK, MAX_ORDER, OWN, QUESTION, Task

WRITE, CHOOSE, WAIT, READY, PROBLEM = "write", "choose", "wait", "ready", "problem"


class Talk(QObject):
    """The state of one task."""

    changed = Signal()

    def __init__(self, app, place: Place, task: Task, source: str = ""):
        super().__init__(app)
        self.app, self.place, self.task = app, place, task
        self.source = source  # The name of the recording when the text is a whole one, and not a selected text.
        self.text = place.text
        self.connection = connections.for_action(app.settings, task.action)
        self.work: works.Work | None = None
        self.state = WRITE
        self.problem = ""
        app.works.changed.connect(self._step)

    @property
    def title(self) -> str:
        """The name of the task."""
        return tasks.title(self.task, actions.own_names(self.app.settings))

    @property
    def result(self) -> str:
        """What the service has written."""
        return self.work.result if self.work and self.work.state == works.DONE else ""

    @property
    def writable(self) -> bool:
        """Whether the person can still change the task."""
        return self.task.action in (ASK, QUESTION)

    def begin(self) -> None:
        """Send the task, or ask first for what is missing."""
        if self.connection is None:
            self.state = CHOOSE
        elif self.writable and not self.task.order.strip():
            self.state = WRITE
        else:
            self.send()
            return
        self.changed.emit()

    def order(self, text: str) -> None:
        """Send the task that the person has written."""
        self.task = Task(self.task.action, text.strip()[:MAX_ORDER])
        self.begin()

    def choose(self, name: str) -> None:
        """Use another connection, for this one time or for the whole action: that is what the person sees."""
        settings = self.app.settings
        self.connection = connections.find(settings, name)
        if self.connection is not None:
            connections.link(self.app, self.task.action, name)
        self.begin()

    def send(self) -> None:
        """Send the request."""
        self.stop()
        self.problem = ""
        try:
            self.work = self.app.works.start(self.task, self.text, self.connection)
            self.state = WAIT
        except AiError as error:
            self.state, self.problem = PROBLEM, str(error)
        self.changed.emit()

    def retry(self) -> None:
        """Ask once more: only for what is missing after a failure, for everything after an answer."""
        if self.state == PROBLEM and self.work and self.work.state == works.FAILED:
            self.state = WAIT
            self.app.works.retry(self.work)
            self.changed.emit()
        else:
            self.send()

    def rewrite(self) -> None:
        """Go back to the task."""
        self.stop()
        self.state = WRITE
        self.changed.emit()

    def stop(self) -> None:
        """Forget the request. A late answer goes nowhere."""
        work, self.work = self.work, None
        if work:
            self.app.works.cancel(work)

    def close(self) -> None:
        """The window was closed."""
        self.stop()
        self.app.works.changed.disconnect(self._step)
        self.deleteLater()

    def _step(self, work) -> None:
        if work is not self.work:
            return
        if work.state == works.DONE:
            empty = not work.result.strip()
            self.state = PROBLEM if empty else READY
            nothing = self.task.action == tasks.TASKS
            self.problem = (tr("В тексте нет задач") if nothing else tr("Сервис ничего не ответил")) if empty else ""
        elif work.state == works.FAILED:
            self.state, self.problem = PROBLEM, work.problem
        self.changed.emit()

    def keep(self, name: str) -> bool:
        """Save the task under a name in the menu."""
        rows = self.app.settings["ai_actions"]
        row = actions.new_own(rows, name, self.task.order, "text" if self.text else "nothing")
        if row is None:
            return False
        self.app.change(ai_actions=[*rows, row])
        return True


def for_row(app, name: str, value: object) -> Task:
    """Return the task behind a line of the menu."""
    if name.startswith(OWN):
        own = actions.own(app.settings, name)
        return Task(name, own["prompt"] if own else "")
    if name == tasks.TRANSLATE:
        return Task(name, language=value or app.translation().language)
    return Task(name, order=value or "" if name == ASK else "")
