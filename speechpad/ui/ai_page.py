"""The settings of everything that a language model does: one part works without internet, the other one is a service."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFormLayout,
    QGridLayout,
    QLineEdit,
    QPlainTextEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from speechpad import actions, ai, connections, tasks, works
from speechpad.config import MAX_ADDRESS, MAX_TITLE
from speechpad.i18n import tr
from speechpad.tasks import CHECK, MAX_ORDER, OWN, Task
from speechpad.text.snippets import MAX_TEXT
from speechpad.ui.answer import of_connection
from speechpad.ui.dialogs import MULTILINE, EntryDialog, confirm
from speechpad.ui.frame import Dialog
from speechpad.ui.settings_pages import SettingsPage, SmartPage
from speechpad.ui.widgets import Button, Card, Choice, Toggle, button, label, row
from speechpad.win import secret


class ConnectionDialog(Dialog):
    """Asks for the address, the model and the key of a service."""

    def __init__(self, parent, connection: dict):
        new = not connection["model"]
        super().__init__(parent, tr("Новое подключение") if new else tr("Подключение"))
        self.old = connection
        self.setMinimumWidth(560)
        self.body.addWidget(label(self.windowTitle(), "subtitle"))
        form = QFormLayout()
        form.setSpacing(12)
        self.name = QLineEdit(connection["name"], maxLength=MAX_TITLE)
        self.url = QLineEdit(connection["url"], maxLength=MAX_ADDRESS)
        self.model = QLineEdit(connection["model"], maxLength=MAX_ADDRESS)
        self.model.setPlaceholderText(connection.get("example", ""))
        self.key = QLineEdit(echoMode=QLineEdit.EchoMode.Password, maxLength=secret.MAX_LENGTH)
        self.key.setEnabled(secret.available())
        self.prompt = QPlainTextEdit(connection["prompt"], tabChangesFocus=True)
        self.prompt.setPlaceholderText(tr("Можно оставить пустым"))
        self.prompt.setFixedHeight(80)
        for title, field in (
            (tr("Название"), self.name),
            (tr("Адрес"), self.url),
            (tr("Модель"), self.model),
            (tr("Ключ API"), self.key),
            (tr("Свои указания для «Исправить ошибки»"), self.prompt),
        ):
            field.setAccessibleName(title)
            form.addRow(label(title, wrap=True), field)
        self.body.addLayout(form)
        self.about = label("", "muted", wrap=True)
        self.error = label("", "error", wrap=True)
        self.error.hide()
        self.body.addWidget(self.about)
        self.body.addWidget(self.error)
        save = button(tr("Сохранить"), self._save, primary=True)
        save.setDefault(True)
        self.drop = button(tr("Удалить ключ"), self._drop)
        self.drop.setAutoDefault(False)
        self.body.addLayout(row(self.drop, None, save, button(tr("Отмена"), self.reject)))
        self.saved = not new and bool(connections.key_of(connection))
        self.dropped = False
        self.url.textChanged.connect(self._show)
        self._show()

    def _show(self) -> None:
        """Say where the texts go and whether the saved key belongs to this address."""
        connection = {**self.old, "url": self.url.text()}
        keeps = self._same_owner() and self.saved and not self.dropped
        self.drop.setVisible(keeps)
        self.key.setPlaceholderText(tr("Ключ сохранён") if keeps else tr("Вставьте ключ, если он нужен"))
        if ai.is_local(connection["url"]):
            text = tr("Модель работает на этом компьютере, тексты никуда не уходят. Ключ не нужен.")
        elif host := connections.place(connection):
            text = tr(
                "Выбранные вами тексты будет получать {host}. Ключ хранит Windows, в файл настроек он не попадает.",
                host=host,
            )
        else:
            text = tr("Нужен адрес https:// или адрес этого компьютера http://127.0.0.1")
        if self.saved and not self.dropped and not self._same_owner():
            text += " " + tr("Адрес другой, поэтому прежний ключ не подойдёт: введите ключ ещё раз.")
        self.about.setText(text)

    def _same_owner(self) -> bool:
        try:
            return ai.origin(self.url.text()) == ai.origin(self.old["url"])
        except ai.AiError:
            return False

    def _drop(self) -> None:
        self.dropped = True
        self._show()

    def values(self) -> dict:
        """Return the connection."""
        return {
            "id": self.old["id"],
            "name": self.name.text().strip(),
            "url": self.url.text().strip(),
            "model": self.model.text().strip(),
            "prompt": self.prompt.toPlainText().strip()[:MAX_TEXT],
        }

    def _save(self) -> None:
        values, problem = self.values(), ""
        try:
            ai.address(values["url"])
        except ai.AiError as error:
            problem = str(error)
        if not values["name"] or not values["model"]:
            problem = tr("Напишите название и модель")
        if not problem:
            if (value := self.key.text().strip()) and not connections.save_key(values, value):
                problem = tr("Windows не сохранила ключ")
            elif not value and (self.dropped or not self._same_owner()):
                connections.drop_key(values["id"])
        if problem:
            self.error.setText(problem)
            self.error.show()
            self.adjustSize()
        else:
            self.accept()


class ServicePage(SettingsPage):
    """The services in the internet, or models on this computer, that the person has connected."""

    def __init__(self, app):
        super().__init__(app, tr("ИИ через интернет"))
        hint = tr(
            "Необязательно. ИИ получает только тот текст, для которого вы сами выбрали действие в меню. Ollama работает "
            "на вашем компьютере, и текст никуда не уходит. Сервис в интернете видит ваш текст и берёт плату по своему "
            "тарифу."
        )
        self.body.addWidget(label(hint, "muted", wrap=True))
        self.body.addWidget(label(tr("Подключения"), "group"))
        self.list = QVBoxLayout()
        self.list.setSpacing(8)
        self.body.addLayout(self.list)
        self.lost = label(
            tr("Основное подключение не выбрано: действия ИИ будут каждый раз спрашивать, куда отправить текст."),
            "error",
            wrap=True,
        )
        self.body.addWidget(self.lost)
        buttons = [
            button(name or tr("Другой сервис"), lambda n=name, u=url, m=model: self._new(n, u, m))
            for name, url, model in connections.TEMPLATES
        ]
        self.body.addLayout(row(label(tr("Добавить:")), *buttons, None))
        self.body.addWidget(label(tr("Подходит любой сервис, совместимый с OpenAI"), "muted", wrap=True))

        self.body.addWidget(label(tr("Свои действия"), "group"))
        self.own = QVBoxLayout()
        self.own.setSpacing(8)
        self.body.addLayout(self.own)
        self.add_own = button(tr("Добавить действие"), lambda: self._edit_own(None))
        self.body.addLayout(row(self.add_own, None))

        self.linked = self.group(tr("Какое подключение для какого действия"))
        self.links = QGridLayout()
        self.links.setVerticalSpacing(6)
        self.linked.add(self.links)

        card = self.group(tr("Языки перевода"))
        card.add(label(tr("Эти языки показывает меню. Последний использованный стоит первым."), "muted", wrap=True))
        grid = QGridLayout()
        self.languages = {}
        for number, (code, name) in enumerate(tasks.TARGETS.items()):
            box = QCheckBox(tr(name))
            box.clicked.connect(lambda _, c=code: self._language(c))
            self.languages[code] = box
            grid.addWidget(box, number // 4, number % 4)
        card.add(grid)

        card = self.group(tr("Автоматически"))
        self.auto = Toggle(False, self._automatic)
        hint = tr(
            "По умолчанию выключено. Если ИИ не ответит, вставится обычный текст. Фрагменты и файлы не отправляются"
        )
        card.setting(tr("Обрабатывать каждую диктовку"), self.auto, hint)
        self.auto_action = Choice([], None, lambda name: app.change(ai_auto_action=name), 250)
        card.setting(tr("Что делать с диктовкой"), self.auto_action)
        order = tr(
            "К одному тексту применяется что-то одно: сначала решает нажатая клавиша, затем профиль программы, затем это "
            "действие, и только потом «Всегда форматировать»."
        )
        card.add(label(order, "muted", wrap=True))
        self.body.addStretch(1)
        self._checks: dict[str, works.Work] = {}  # The trials that go on, by the connection.
        self._states: dict[str, str] = {}  # What the last trial of a connection has shown.
        self._shown: object = None
        app.works.changed.connect(self._checked)
        self.refresh()

    # Lists -------------------------------------------------------------------------------------

    def refresh(self) -> None:
        """Show the settings."""
        super().refresh()
        s = self.app.settings
        parts = (s["ai_connections"], s["ai_main"], s["ai_actions"], s["ai_links"], self._states, list(self._checks))
        if self._shown != (now := repr(parts)):  # The widgets are built anew only when something else is there.
            self._shown = now
            self._fill(self.list, [self._connection(c) for c in s["ai_connections"]], tr("Подключений пока нет"))
            self._fill(self.own, [self._action(a) for a in s["ai_actions"]], tr("Своих действий пока нет"))
            self._fill_links()
        self.lost.setVisible(bool(s["ai_connections"]) and connections.main(s) is None)
        for code, box in self.languages.items():
            box.setChecked(code in s["ai_languages"])
        self.auto.select(s["ai_auto"])
        self.auto.setEnabled(s["ai_auto"] or bool(s["ai_connections"]))
        names = [(name, actions.BY_ID[name].name) for name in tasks.AUTO]
        names += [(OWN + a["id"], a["name"]) for a in s["ai_actions"] if a["needs"] == "text"]
        if s["ai_auto_action"] not in dict(names):
            names.append((s["ai_auto_action"], tr("Действие удалено")))
        self.auto_action.fill(names, s["ai_auto_action"])

    @staticmethod
    def _clear(layout) -> None:
        while layout.count():
            if old := layout.takeAt(0).widget():
                old.hide()
                old.deleteLater()

    def _fill(self, layout: QVBoxLayout, rows: list, nothing: str) -> None:
        self._clear(layout)
        for item in rows or [label(nothing, "muted")]:
            layout.addWidget(item)

    def _connection(self, connection: dict) -> Card:
        card, name = Card(), connection["id"]
        first = name == self.app.settings["ai_main"]
        choose = button(tr("Сделать основным"), lambda: self.app.change(ai_main=name))
        head = [label(connection["name"], "cardTitle"), *([label(tr("Основное"), "pill")] if first else []), None]
        busy = name in self._checks
        test = button(tr("Остановить") if busy else tr("Проверить"), lambda: self._check(connection))
        edit = button(tr("Изменить…"), lambda: self._edit(connection))
        delete = button(tr("Удалить"), lambda: self._delete(connection))
        for item in (choose, test, edit, delete):
            item.setAccessibleName(f"{item.text()}: {connection['name']}")
        card.add(row(*head, *([] if first else [choose]), test, edit, delete))
        card.add(label(of_connection({**connection, "name": ""}), "muted", wrap=True))
        if text := self._states.get(name):
            card.add(label(text, "muted", wrap=True))
        return card

    def _action(self, action: dict) -> Card:
        card = Card()
        edit = button(tr("Изменить…"), lambda: self._edit_own(action))
        delete = button(tr("Удалить"), lambda: self._delete_own(action))
        for item in (edit, delete):
            item.setAccessibleName(f"{item.text()}: {action['name']}")
        card.add(row(label(action["name"], "cardTitle"), None, edit, delete))
        card.add(label(action["prompt"][:300], "muted", wrap=True))
        return card

    def _fill_links(self) -> None:
        self._clear(self.links)
        s = self.app.settings
        self.linked.setVisible(bool(s["ai_connections"]))
        if not s["ai_connections"]:
            return
        there = [(c["id"], c["name"]) for c in s["ai_connections"]]
        rows = [(a.id, a.name.rstrip("…")) for a in actions.ordered(s, actions.ONLINE)]
        rows.append((tasks.QUESTION, tr("Вопрос по файлу или записи")))
        for number, (name, title) in enumerate(rows):
            own = connections.chosen_for(s, name)
            items = [("", tr("Основное подключение")), *there]
            if own and own not in dict(there):
                items.append((own, tr("Удалено: выберите другое")))
            choice = Choice(items, own, lambda value, n=name: connections.link(self.app, n, value), 250)
            choice.setAccessibleName(title)
            self.links.addWidget(label(title), number, 0)
            self.links.addWidget(choice, number, 1, Qt.AlignmentFlag.AlignRight)
        self.links.setColumnStretch(0, 1)

    # Connections -------------------------------------------------------------------------------

    def _new(self, name: str, url: str, example: str) -> None:
        rows = self.app.settings["ai_connections"]
        if len(rows) >= connections.MOST:
            self.app.notice.emit(tr("Подключений может быть не больше {count}", count=connections.MOST), "warning")
            return
        fresh = {"id": connections.new_id(self.app.settings), "name": name, "url": url, "model": "", "prompt": ""}
        dialog = ConnectionDialog(self, {**fresh, "example": example})
        if dialog.exec():
            values = dialog.values()
            rows = self.app.settings["ai_connections"]
            self.app.change(ai_connections=[*rows, values], **({} if rows else {"ai_main": values["id"]}))

    def _edit(self, connection: dict) -> None:
        dialog = ConnectionDialog(self, connection)
        if dialog.exec():
            values = dialog.values()
            self._states.pop(values["id"], None)
            rows = [values if c["id"] == values["id"] else c for c in self.app.settings["ai_connections"]]
            self.app.change(ai_connections=rows)

    def _delete(self, connection: dict) -> None:
        text = tr(
            "Его ключ тоже будет удалён. Действия, которым выбрано это подключение, спросят, что взять вместо него."
        )
        if not confirm(self, tr("Удалить подключение «{name}»?", name=connection["name"]), text, tr("Удалить")):
            return
        name = connection["id"]
        if work := self._checks.pop(name, None):
            self.app.works.cancel(work)
        self._states.pop(name, None)
        connections.drop_key(name)
        s = self.app.settings
        rows = [c for c in s["ai_connections"] if c["id"] != name]
        changes = {"ai_main": ""} if s["ai_main"] == name else {}
        if not rows:  # Nobody can send anything: then the switch has no meaning either.
            changes["ai_auto"] = False
        self.app.change(ai_connections=rows, **changes)

    def _check(self, connection: dict) -> None:
        name = connection["id"]
        if work := self._checks.pop(name, None):
            self.app.works.cancel(work)
            self._states[name] = ""
        else:
            self._states[name] = tr("Проверка…")
            try:
                task = Task(CHECK, "Write one word: OK")
                self._checks[name] = self.app.works.start(task, "", connection)
            except ai.AiError as error:
                self._states[name] = tr("Не работает: {problem}", problem=str(error))
        self.refresh()

    def _checked(self, work: works.Work) -> None:
        name = next((n for n, known in self._checks.items() if known is work), None)
        if name is None or work.open:
            return
        del self._checks[name]
        good = work.state == works.DONE
        text = tr("Работает, модель ответила") if good else tr("Не работает: {problem}", problem=work.problem)
        self._states[name] = text
        self.refresh()

    # Actions of the person ---------------------------------------------------------------------

    def _edit_own(self, action: dict | None) -> None:
        old = action or {"name": "", "prompt": "", "needs": "text"}
        needs = [("text", tr("С выделенным текстом")), ("nothing", tr("И без выделенного текста"))]
        fields = [
            ("name", tr("Название"), old["name"], None),
            ("prompt", tr("Что сделать"), old["prompt"], MULTILINE),
            ("needs", tr("Работает"), old["needs"], needs),
        ]
        hint = tr("Например: «Переведи на турецкий и сделай вежливее». Действие появится в меню.")
        dialog = EntryDialog(self, tr("Своё действие"), fields, hint)
        if not dialog.exec():
            return
        values, rows = dialog.values(), self.app.settings["ai_actions"]
        prompt = values["prompt"][:MAX_ORDER]
        row_ = actions.new_own([] if action else rows, values["name"], prompt, values["needs"])
        if row_ is None:
            self.app.notice.emit(tr("Своих действий уже слишком много"), "warning")
        elif action:
            row_["id"] = action["id"]
            self.app.change(ai_actions=[row_ if a["id"] == action["id"] else a for a in rows])
        else:
            self.app.change(ai_actions=[*rows, row_])

    def _delete_own(self, action: dict) -> None:
        title = tr("Удалить действие «{name}»?", name=action["name"])
        if not confirm(self, title, tr("Его клавиша тоже освободится."), tr("Удалить")):
            return
        actions.forget_own(self.app, action["id"])

    # The rest ----------------------------------------------------------------------------------

    def _language(self, code: str) -> None:
        chosen = self.app.settings["ai_languages"]
        new = [c for c in chosen if c != code] if code in chosen else [*chosen, code]
        if new:
            last = self.app.settings["ai_language_last"]
            self.app.change(ai_languages=new, ai_language_last=last if last in new else "")
        else:  # The menu needs at least one.
            self.refresh()

    def _automatic(self, on: bool) -> None:
        connection = connections.for_action(self.app.settings, self.app.settings["ai_auto_action"])
        if on and connection is None:
            self.app.notice.emit(tr("Сначала выберите основное подключение"), "warning")
            on = False
        elif on:
            title = tr("Отправлять каждую диктовку?")
            text = tr("Текст каждой диктовки будет получать {service}.", service=of_connection(connection))
            on = confirm(self, title, text, tr("Включить"))
        if on == self.app.settings["ai_auto"]:
            self.refresh()
        else:
            self.app.change(ai_auto=on)

    def hidden(self) -> None:
        """Stop the trials that were left running."""
        for name, work in list(self._checks.items()):
            del self._checks[name]
            self._states.pop(name, None)
            self.app.works.cancel(work)


class AiPage(QWidget):
    """Both parts, always apart: a switch at the top shows one of them."""

    def __init__(self, app):
        super().__init__()
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.parts = {"offline": SmartPage(app), "online": ServicePage(app)}
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.group = QButtonGroup(self)
        self.stack = QStackedWidget()
        self.tabs = {}
        titles = {"offline": tr("SpeechPad · без интернета"), "online": tr("ИИ · через интернет")}
        for number, (key, page) in enumerate(self.parts.items()):
            tab = Button(titles[key], checkable=True)
            tab.setObjectName(f"{key}Tab")
            tab.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tabs[key] = tab
            self.group.addButton(tab, number)
            self.stack.addWidget(page)
        head = row(*self.tabs.values(), None)
        head.setContentsMargins(32, 18, 32, 0)
        body.addLayout(head)
        body.addWidget(self.stack, 1)
        self.tabs["offline"].setChecked(True)
        self.group.idToggled.connect(lambda number, on: on and self._show(number))

    @property
    def current(self) -> SettingsPage:
        """The part that is visible."""
        return self.stack.currentWidget()

    def choose(self, key: str) -> None:
        """Show one part."""
        self.tabs[key].setChecked(True)

    def _show(self, number: int) -> None:
        if self.isVisible():
            self.current.hidden()
        self.stack.setCurrentIndex(number)
        if self.isVisible():
            self.current.shown()

    def shown(self) -> None:
        """Called when the page becomes visible."""
        self.current.shown()

    def hidden(self) -> None:
        """Called when the page is left or the window is closed."""
        self.current.hidden()

    def refresh(self) -> None:
        """Show the settings."""
        for page in self.parts.values():
            page.refresh()
