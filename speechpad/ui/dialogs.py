"""Small dialogs: a question, a form, the changelog, a new version."""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout, QLineEdit, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget

from speechpad.app import megabytes
from speechpad.ui.frame import Dialog
from speechpad.ui.widgets import Choice, button, label, restyle, row


def confirm(parent, title: str, text: str, action: str) -> bool:
    """Ask before something that cannot be undone. Enter and Esc both mean "no"."""
    dialog = Dialog(parent, title)
    dialog.setFixedWidth(440)
    dialog.body.addWidget(label(title, "subtitle", wrap=True))
    dialog.body.addWidget(label(text, wrap=True))
    dialog.body.addSpacing(8)
    accept = button(action, dialog.accept)
    accept.setObjectName("danger")
    accept.setAutoDefault(False)
    cancel = button("Отмена", dialog.reject)
    cancel.setDefault(True)
    dialog.body.addLayout(row(None, accept, cancel))
    cancel.setFocus()
    return bool(dialog.exec())


MULTILINE = "multiline"


class EntryDialog(Dialog):
    """Edits one row of a table. `check` returns what is wrong with the values, or an empty string."""

    def __init__(
        self,
        parent,
        title: str,
        fields: list[tuple[str, str, object, list | str | None]],
        hint: str = "",
        check: Callable[[dict], str] | None = None,
    ):
        super().__init__(parent, title)
        self.setMinimumWidth(460)
        self.body.addWidget(label(title, "subtitle"))
        if hint:
            self.body.addWidget(label(hint, "muted", wrap=True))
        form = QFormLayout()
        form.setSpacing(12)
        self.fields = {}
        for key, name, value, items in fields:
            if items == MULTILINE:
                field = QPlainTextEdit(value, tabChangesFocus=True)
                field.setFixedHeight(130)
            else:
                field = Choice(items, value, lambda _: None) if items else QLineEdit(value)
            self.fields[key] = field
            form.addRow(name, field)
        self.body.addLayout(form)
        self._check = check
        self.error = label("", "error", wrap=True)
        self.error.hide()
        self.body.addWidget(self.error)
        save = button("Сохранить", self._save, primary=True)
        save.setDefault(True)
        self.body.addLayout(row(None, save, button("Отмена", self.reject)))

    def values(self) -> dict:
        """Return the entered values."""
        return {k: self._value(f) for k, f in self.fields.items()}

    @staticmethod
    def _value(field) -> object:
        if isinstance(field, Choice):
            return field.currentData()
        return (field.toPlainText() if isinstance(field, QPlainTextEdit) else field.text()).strip()

    def _save(self) -> None:
        values = self.values()
        full = all(values.values())
        problem = (self._check(values) if self._check else "") if full else "Заполните все поля"
        if not problem:
            self.accept()
            return
        self.error.setText(problem)
        self.error.show()
        self.adjustSize()
        for field in self.fields.values():
            if not isinstance(field, Choice):
                restyle(field, error=not self._value(field))


def teach(app, parent, row_id: int, selected: str) -> None:
    """Ask for the right spelling of a word that was selected in a text."""
    seen = " ".join(selected.split()).strip(' .,!?:;…«»"()—-')
    fields = [("heard", "Сейчас", seen, None), ("write", "Правильно", seen, None)]
    hint = "Исправленное слово появится в этом тексте и во всех следующих диктовках."
    dialog = EntryDialog(parent, "Добавить в словарь", fields, hint)
    if seen:
        dialog.fields["write"].setFocus()
        dialog.fields["write"].selectAll()
    if dialog.exec():
        values = dialog.values()
        app.teach_word(row_id, values["heard"], values["write"])


class NewsDialog(Dialog):
    """The changelog."""

    def __init__(self, parent, notes: dict[str, list[str]]):
        super().__init__(parent, "Что нового")
        self.setFixedSize(600, 520)
        self.body.addWidget(label("Что нового", "title"))
        inside = QWidget()
        inside.setObjectName("scrollBody")
        texts = QVBoxLayout(inside)
        texts.setContentsMargins(0, 0, 8, 0)
        for version, items in notes.items():
            texts.addWidget(label(f"Версия {version}", "cardTitle"))
            for item in items:
                texts.addWidget(label(f"•  {item}", wrap=True))
            texts.addSpacing(10)
        texts.addStretch(1)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inside)
        self.body.addWidget(scroll, 1)
        close = button("Понятно", self.accept, primary=True)
        close.setDefault(True)
        self.body.addLayout(row(None, close))


class UpdateDialog(Dialog):
    """Offers a new version and shows what it changes."""

    def __init__(self, parent, update):
        super().__init__(parent, "Доступно обновление")
        self.setFixedWidth(540)
        self.body.addWidget(label(f"Доступна версия {update.version}", "title"))
        self.body.addWidget(
            label(f"Нужно загрузить {megabytes(update.size)}: только изменённые файлы.", "muted", wrap=True)
        )
        for item in [i for items in update.notes.values() for i in items][:8]:
            self.body.addWidget(label(f"•  {item}", wrap=True))
        accept = button("Обновить", self.accept, primary=True)
        accept.setDefault(True)
        self.body.addSpacing(6)
        self.body.addLayout(row(None, accept, button("Позже", self.reject)))
