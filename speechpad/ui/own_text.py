"""The text that is selected in a window of SpeechPad itself: it needs no clipboard."""

from PySide6.QtWidgets import QApplication, QLineEdit, QPlainTextEdit, QTextEdit
from shiboken6 import isValid


class OwnText:
    """A field of our own window and what was selected in it."""

    def __init__(self, field):
        self.field = field
        self.text = self._selected()

    def _selected(self) -> str:
        if isinstance(self.field, QLineEdit):
            return self.field.selectedText()
        return self.field.textCursor().selection().toPlainText()

    @property
    def same(self) -> bool:
        """Whether the field is still there with the same selection."""
        return isValid(self.field) and self._selected() == self.text

    def focus(self) -> None:
        """Go back to the field."""
        if isValid(self.field):
            self.field.window().activateWindow()
            self.field.setFocus()

    def put(self, text: str) -> bool:
        """Write over the selection. Returns False for a text that can only be read."""
        if not isValid(self.field) or self.field.isReadOnly() or not self.field.isEnabled():
            return False
        if isinstance(self.field, QLineEdit):
            self.field.insert(" ".join(text.split("\n")))
        else:
            self.field.textCursor().insertText(text)
        return True


def find() -> OwnText | None:
    """Return the field that has the keyboard. A field for a secret is never one of them."""
    field = QApplication.focusWidget()
    if isinstance(field, QLineEdit) and field.echoMode() == QLineEdit.EchoMode.Normal:
        return OwnText(field)
    return OwnText(field) if isinstance(field, QTextEdit | QPlainTextEdit) else None
