"""The settings of the menu that opens above any program: what is in it, in which order, and the hotkeys."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QToolButton, QVBoxLayout, QWidget

from speechpad import actions
from speechpad.i18n import tr
from speechpad.ui import theme
from speechpad.ui.settings_pages import SettingsPage, hotkey_field
from speechpad.ui.widgets import Card, Toggle, button, label, restyle, row
from speechpad.win.hotkey import ACTION, MENU


def _tool(picture: str, tip: str, action) -> QToolButton:
    result = QToolButton(icon=theme.icon(picture, size=17), toolTip=tip)
    result.setAccessibleName(tip)
    result.setCursor(Qt.CursorShape.PointingHandCursor)
    result.clicked.connect(lambda: action())
    return result


class _Line(QWidget):
    """One action: its place, its hotkey, and whether the menu shows it."""

    def __init__(self, page, action: actions.Action):
        super().__init__()
        self.page, self.action, app = page, action, page.app
        self.slot = action.slot or ACTION + action.id
        title = tr(action.title)
        self.error = label("", "error", wrap=True)
        self.error.hide()
        self.field = hotkey_field(app, self.error, self.slot)
        self.field.setFixedWidth(170)
        self.field.setAccessibleName(tr("Клавиша: {name}", name=title))
        self.off = _tool("cancel", tr("Отключить клавишу: {name}", name=title), self._off)
        self.up = _tool("up", tr("Выше: {name}", name=title), lambda: page.move_action(action, -1))
        self.down = _tool("down", tr("Ниже: {name}", name=title), lambda: page.move_action(action, 1))
        self.shown = Toggle(True, lambda on: page.show_action(action, on))
        self.shown.setAccessibleName(tr("Показывать в меню: {name}", name=title))
        picture = label()
        picture.setPixmap(theme.icon_pixmap(action.icon, theme.colors["muted"], 18))
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(2)
        body.addLayout(
            row(self.shown, picture, label(title), None, self.off, self.field, self.up, self.down, spacing=6)
        )
        body.addWidget(self.error)
        self.refresh()

    def _off(self) -> None:
        self.error.hide()
        restyle(self.field, error=False)
        self.page.app.drop_hotkey(self.slot)

    def refresh(self) -> None:
        """Show the settings."""
        key = self.page.app.key(self.slot)
        self.field.show_value(key)
        self.off.setVisible(bool(key) and self.slot != "hotkey")  # The main one cannot be missing.
        self.shown.select(self.action.id not in self.page.app.settings["menu_hidden"])


class MenuPage(SettingsPage):
    """What the menu shows. The two parts stay apart."""

    TITLES = {actions.OFFLINE: "Без интернета", actions.ONLINE: "ИИ, через интернет"}

    def __init__(self, app):
        super().__init__(app, tr("Меню"))
        hint = tr(
            "Одна клавиша открывает меню в любой программе. Выделите текст, чтобы изменить его, или просто поставьте "
            "курсор туда, куда вставить текст. Сама по себе программа ничего не меняет."
        )
        self.body.addWidget(label(hint, "muted", wrap=True))
        card = self.group(tr("Клавиша меню"))
        self.error = label("", "error", wrap=True)
        self.error.hide()
        self.key = hotkey_field(app, self.error, MENU)
        self.off = button(tr("Отключить"), self._off)
        holder = QWidget()
        inner = row(self.off, self.key)
        inner.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(inner)
        card.setting(tr("Открыть меню"), holder, tr("Например, Ctrl+Alt+M. В меню работают стрелки, Enter и Esc"))
        self.key.setAccessibleName(tr("Открыть меню"))
        card.add(self.error)
        hint = tr("Клавиша у действия необязательна: она выполняет его сразу, без меню.")
        self.body.addWidget(label(hint, "muted", wrap=True))
        self.cards: dict[str, Card] = {}
        self.lines: dict[str, _Line] = {}
        for part, title in self.TITLES.items():
            self.cards[part] = self.group(tr(title))
        self.body.addLayout(row(button(tr("Вернуть как было"), self._reset), None))
        self.body.addStretch(1)
        self.refresh()

    def _off(self) -> None:
        self.error.hide()
        restyle(self.key, error=False)
        self.app.drop_hotkey(MENU)

    def _reset(self) -> None:
        """Only the order and what is hidden: the hotkeys stay."""
        self.app.change(menu_order=[], menu_hidden=[])

    def move_action(self, action: actions.Action, step: int) -> None:
        """Move an action inside of its part."""
        self.app.change(menu_order=actions.moved(self.app.settings, action.part, action.id, step))

    def show_action(self, action: actions.Action, on: bool) -> None:
        """Show or hide an action."""
        hidden = [name for name in self.app.settings["menu_hidden"] if name != action.id]
        self.app.change(menu_hidden=hidden if on else [*hidden, action.id])

    def refresh(self) -> None:
        """Show the settings."""
        super().refresh()
        s = self.app.settings
        self.key.show_value(s[MENU])
        self.off.setVisible(bool(s[MENU]))
        there = set()
        for part, card in self.cards.items():
            found = actions.ordered(s, part)
            for number, action in enumerate(found):
                there.add(action.id)
                line = self.lines.get(action.id)
                if line is not None and line.action != action:  # It has another name now.
                    self._drop(action.id)
                    line = None
                if line is None:
                    line = self.lines[action.id] = _Line(self, action)
                if card.body.indexOf(line) != number:
                    card.body.removeWidget(line)
                    card.body.insertWidget(number, line)
                line.refresh()
                line.up.setEnabled(number > 0)
                line.down.setEnabled(number < len(found) - 1)
            card.setVisible(bool(found))
        for name in set(self.lines) - there:
            self._drop(name)

    def _drop(self, name: str) -> None:
        line = self.lines.pop(name)
        line.hide()
        line.deleteLater()
