"""Small dialogs: a question, a form, the changelog, a new version."""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QFormLayout, QLineEdit, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget

from speechpad.app import megabytes
from speechpad.i18n import tr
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
    cancel = button(tr("Отмена"), dialog.reject)
    cancel.setDefault(True)
    dialog.body.addLayout(row(None, accept, cancel))
    cancel.setFocus()
    return bool(dialog.exec())


MULTILINE = "multiline"
EDITABLE = "editable"  # `(EDITABLE, suggestions)`: a text that can also be chosen from a list.


class EntryDialog(Dialog):
    """Edits one row of a table. `check` returns what is wrong with the values, or an empty string."""

    def __init__(
        self,
        parent,
        title: str,
        fields: list[tuple[str, str, object, list | tuple | str | None]],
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
            elif items and items[0] == EDITABLE:
                field = QComboBox(editable=True)
                field.addItems(items[1])
                field.setCurrentText(value)
            else:
                field = Choice(items, value, lambda _: None) if items else QLineEdit(value)
            self.fields[key] = field
            form.addRow(name, field)
        self.body.addLayout(form)
        self._check = check
        self.error = label("", "error", wrap=True)
        self.error.hide()
        self.body.addWidget(self.error)
        save = button(tr("Сохранить"), self._save, primary=True)
        save.setDefault(True)
        self.body.addLayout(row(None, save, button(tr("Отмена"), self.reject)))

    def values(self) -> dict:
        """Return the entered values."""
        return {k: self._value(f) for k, f in self.fields.items()}

    @staticmethod
    def _value(field) -> object:
        if isinstance(field, Choice):
            return field.currentData()
        if isinstance(field, QComboBox):
            return field.currentText().strip()
        return (field.toPlainText() if isinstance(field, QPlainTextEdit) else field.text()).strip()

    def _save(self) -> None:
        values = self.values()
        full = all(value or isinstance(self.fields[key], Choice) for key, value in values.items())
        problem = (self._check(values) if self._check else "") if full else tr("Заполните все поля")
        if not problem:
            self.accept()
            return
        self.error.setText(problem)
        self.error.show()
        self.adjustSize()
        for field in self.fields.values():
            if not isinstance(field, QComboBox):
                restyle(field, error=not self._value(field))


def _spelling(parent, selected: str, hint: str) -> tuple[str, str] | None:
    seen = " ".join(selected.split()).strip(' .,!?:;…«»"()—-')
    fields = [("heard", tr("Сейчас"), seen, None), ("write", tr("Правильно"), seen, None)]
    dialog = EntryDialog(parent, tr("Добавить в словарь"), fields, hint)
    if seen:
        dialog.fields["write"].setFocus()
        dialog.fields["write"].selectAll()
    if parent is None:  # Above the program where the word was selected.
        dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
    if not dialog.exec():
        return None
    values = dialog.values()
    return values["heard"], values["write"]


def teach(app, parent, row_id: int, selected: str) -> None:
    """Ask for the right spelling of a word that was selected in a text."""
    hint = tr("Исправленное слово появится в этом тексте и во всех следующих диктовках.")
    if words := _spelling(parent, selected, hint):
        app.teach_word(row_id, *words)


def teach_new(app, selected: str) -> None:
    """Ask for the right spelling of a word that was selected in another program."""
    if words := _spelling(None, selected, tr("Исправленное слово появится во всех следующих диктовках.")):
        app.add_word(*words)


class NewsDialog(Dialog):
    """The changelog."""

    def __init__(self, parent, notes: dict[str, list[str]]):
        super().__init__(parent, tr("Что нового"))
        self.setFixedSize(600, 520)
        self.body.addWidget(label(tr("Что нового"), "title"))
        inside = QWidget()
        inside.setObjectName("scrollBody")
        texts = QVBoxLayout(inside)
        texts.setContentsMargins(0, 0, 8, 0)
        for version, items in notes.items():
            texts.addWidget(label(tr("Версия {version}", version=version), "cardTitle"))
            for item in items:
                texts.addWidget(label(f"•  {item}", wrap=True))
            texts.addSpacing(10)
        texts.addStretch(1)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inside)
        self.body.addWidget(scroll, 1)
        close = button(tr("Понятно"), self.accept, primary=True)
        close.setDefault(True)
        self.body.addLayout(row(None, close))


class UpdateDialog(Dialog):
    """Offers a new version and shows what it changes."""

    def __init__(self, parent, update):
        super().__init__(parent, tr("Доступно обновление"))
        self.setFixedWidth(540)
        self.body.addWidget(label(tr("Доступна версия {version}", version=update.version), "title"))
        self.body.addWidget(
            label(
                tr("Нужно загрузить {megabytes}: только изменённые файлы.", megabytes=megabytes(update.size)),
                "muted",
                wrap=True,
            )
        )
        for item in [i for items in update.notes.values() for i in items][:8]:
            self.body.addWidget(label(f"•  {item}", wrap=True))
        accept = button(tr("Обновить"), self.accept, primary=True)
        accept.setDefault(True)
        self.body.addSpacing(6)
        self.body.addLayout(row(None, accept, button(tr("Позже"), self.reject)))
