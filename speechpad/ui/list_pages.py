"""Settings that are lists: languages and filler words, commands, snippets, the dictionary, profiles of programs."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QWidget,
)

from speechpad.config import MAX_NAME, MAX_PROFILES
from speechpad.i18n import tr
from speechpad.languages import LANGUAGES
from speechpad.text import fillers, snippets, wordlist
from speechpad.text.commands import ACTIONS, whole_command
from speechpad.ui import theme
from speechpad.ui.dialogs import EDITABLE, MULTILINE, EntryDialog, confirm
from speechpad.ui.settings_pages import OUTPUTS, SettingsPage
from speechpad.ui.widgets import Button, Card, button, label, row
from speechpad.win import desktop

COMMAND_LANGUAGES = [("uz", "Узбекский"), ("ru", "Русский"), ("kk", "Казахский")]
ALPHABETS = [
    ("old", "Старая латиница (oʻ gʻ sh ch)"),
    ("new", "Новая латиница (ö ğ ş ç)"),
    ("cyrillic", "Кириллица"),
]
PLACES = {"anywhere": "Везде", "apart": "Между запятыми"}
FORMATTING = [("always", "Всегда"), ("never", "Никогда")]
PASTE = {"ctrl_v": "Ctrl+V", "ctrl_shift_v": "Ctrl+Shift+V"}


def _named(items) -> list[tuple[str, str]]:
    return [(key, tr(title)) for key, title in items]


class ListPage(SettingsPage):
    """A page with tables. Every line can be changed and deleted."""

    @staticmethod
    def _table(titles: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(titles) + 1)
        table.setHorizontalHeaderLabels([*titles, ""])
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(38)
        table.setShowGrid(False)
        table.setWordWrap(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(len(titles), QHeaderView.ResizeMode.Fixed)
        header.resizeSection(len(titles), 84)
        return table

    def _head(self, card: Card, hint: str, *buttons) -> None:
        """Add the explanation of a list and its buttons."""
        card.add(label(hint, "muted", wrap=True), row(None, *buttons))

    def _fill(self, table: QTableWidget, key: str, rows: list, height: int) -> None:
        table.setRowCount(len(rows))
        for line, (index, texts) in enumerate(rows):
            for column, text in enumerate(texts):
                table.setItem(line, column, QTableWidgetItem(text))
            holder = QWidget()
            tools = QHBoxLayout(holder)
            tools.setContentsMargins(0, 0, 8, 0)
            tools.setSpacing(2)
            pairs = (("edit", tr("Изменить"), self._edit), ("delete", tr("Удалить"), self._delete))
            for picture, tip, action in pairs:
                tool = QToolButton(icon=theme.icon(picture, size=17), toolTip=tip)
                tool.setAccessibleName(tip)
                tool.setCursor(Qt.CursorShape.PointingHandCursor)
                tool.clicked.connect(lambda _, a=action, i=index: a(key, i))
                tools.addWidget(tool)
            table.setCellWidget(line, len(texts), holder)
        table.setFixedHeight(min(height, 38 * max(1, len(rows)) + 40))

    def _form(self, key: str, old: dict | None, others: list[dict]) -> tuple:
        """Return the fields of the dialog, a hint and a check of the values. `old` is `None` for a new line."""
        raise NotImplementedError

    def _edit(self, key: str, index: int | None) -> None:
        rows = list(self.app.settings[key])
        others = [r for i, r in enumerate(rows) if i != index]
        fields, hint, check = self._form(key, rows[index] if index is not None else None, others)
        title = tr("Изменить") if index is not None else tr("Добавить")
        dialog = EntryDialog(self, title, fields, hint, check)
        if dialog.exec():
            if index is None:
                rows.append(dialog.values())
            else:
                rows[index] = dialog.values()
            self.app.change(**{key: rows})

    def _delete(self, key: str, index: int) -> None:
        rows = list(self.app.settings[key])
        del rows[index]
        self.app.change(**{key: rows})


class LanguagesPage(ListPage):
    """What is spoken and how it is written."""

    def __init__(self, app):
        super().__init__(app, tr("Языки и текст"))
        search = QLineEdit(placeholderText=tr("Поиск языка…"), clearButtonEnabled=True)
        search.textChanged.connect(self._filter)
        self.grid = QGridLayout()
        self.boxes: dict[str, QCheckBox] = {}
        for code, name in LANGUAGES.items():
            box = QCheckBox(f"{tr(name)} ({code})")
            box.clicked.connect(lambda _, c=code: self._language(c))
            self.boxes[code] = box
        hint = tr(
            "Отмечайте только нужные языки. Модель считает это подсказкой: речь на другом языке она тоже может записать."
        )
        card = self.group(tr("Языки распознавания"), search, self.grid, label(hint, "muted", wrap=True))
        self._filter("")
        self.toggle(
            card,
            "auto_language",
            tr("Автоматическое определение языка"),
            tr("Среди отмеченных языков. Если выключить, язык выбирается на главной странице"),
        )
        card = self.group(tr("Текст"))
        self.choice(
            card,
            "uz_alphabet",
            tr("Алфавит узбекского языка"),
            _named(ALPHABETS),
            tr("Как записывать узбекскую речь. Другие языки не меняются"),
        )
        self.choice(
            card, "output", tr("Режим вывода"), _named(OUTPUTS), tr("Сырой текст — слова без знаков и заглавных букв")
        )
        card = self.group(tr("Слова-паразиты"))
        self.toggle(
            card,
            "fillers_enabled",
            tr("Убирать слова-паразиты"),
            tr("«Эээ, ну, встретимся завтра» станет «Встретимся завтра». В сыром тексте ничего не убирается"),
        )
        self.add_filler = button(tr("＋ Добавить слово"), lambda: self._edit("fillers", None))
        self.reset = button(tr("Вернуть начальный список"), self._reset)
        hint = tr(
            "«Везде» — для звуков вроде «эм». «Между запятыми» — для настоящих слов: они убираются, только если "
            "отделены знаками, поэтому «эта дорога короче» не изменится."
        )
        self._head(card, hint, self.reset, self.add_filler)
        self.fillers = self._table([tr("Слово"), tr("Язык"), tr("Где убирать")])
        card.add(self.fillers)
        self.body.addStretch(1)
        self.refresh()

    def _filter(self, text: str) -> None:
        for box in self.boxes.values():
            self.grid.removeWidget(box)
            box.hide()
        matching = [b for b in self.boxes.values() if text.strip().lower() in b.text().lower()]
        for index, box in enumerate(matching):
            self.grid.addWidget(box, index // 3, index % 3)
            box.show()

    def _language(self, code: str) -> None:
        chosen = [c for c, box in self.boxes.items() if box.isChecked()]
        if chosen:
            self.app.set_languages(chosen)
        else:  # At least one language stays.
            self.boxes[code].setChecked(True)

    def refresh(self) -> None:
        """Show the settings."""
        super().refresh()
        s = self.app.settings
        for code, box in self.boxes.items():
            box.setChecked(code in s["languages"])
        names = {"all": tr("Все"), **dict(_named(COMMAND_LANGUAGES))}
        shown = [(i, (r["word"], names[r["lang"]], tr(PLACES[r["where"]]))) for i, r in enumerate(s["fillers"])]
        self._fill(self.fillers, "fillers", shown, 260)
        for widget in (self.fillers, self.reset):
            widget.setEnabled(s["fillers_enabled"])
        self.add_filler.setEnabled(s["fillers_enabled"] and len(shown) < fillers.MAX_FILLERS)

    def _form(self, _key: str, old: dict | None, others: list[dict]) -> tuple:
        old = old or {"word": "", "lang": "all", "where": "apart"}
        fields = [
            ("word", tr("Слово"), old["word"], None),
            ("lang", tr("Язык"), old["lang"], [("all", tr("Все")), *_named(COMMAND_LANGUAGES)]),
            ("where", tr("Где убирать"), old["where"], _named(PLACES.items())),
        ]

        def check(values: dict) -> str:
            if not snippets.key(values["word"]) or len(values["word"]) > fillers.MAX_FILLER:
                return tr("Нужно короткое слово из букв")
            same = (values["word"].lower(), values["lang"])
            return tr("Такое слово уже есть") if same in [(r["word"].lower(), r["lang"]) for r in others] else ""

        return fields, "", check

    def _reset(self) -> None:
        text = tr("Ваши изменения в этом списке пропадут.")
        if confirm(self, tr("Вернуть начальный список?"), text, tr("Вернуть")):
            self.app.change(fillers=[dict(r) for r in fillers.DEFAULT_FILLERS])


class CommandsPage(ListPage):
    """Voice commands, snippets and the personal dictionary."""

    def __init__(self, app):
        super().__init__(app, tr("Команды и словарь"))
        card = self.group(tr("Голосовые команды"))
        hint = tr(
            "Знаки и переносы работают внутри фразы. «Отменить ввод», «Копировать» и «Отформатировать выделенный "
            "текст» — только если сказаны отдельно."
        )
        self.toggle(card, "commands_enabled", tr("Выполнять команды из речи"), hint)
        self.chips = {}
        for code, name in COMMAND_LANGUAGES:
            chip = Button(tr(name), checkable=True)
            chip.setObjectName("chip")
            chip.clicked.connect(self._languages)
            self.chips[code] = chip
        self.add_command = button(tr("＋ Добавить"), lambda: self._edit("commands", None))
        card.add(row(*self.chips.values(), None, self.add_command))
        self.commands = self._table([tr("Фраза"), tr("Действие"), tr("Язык")])
        card.add(self.commands)

        card = self.group(tr("Фрагменты"))
        self.toggle(
            card,
            "snippets_enabled",
            tr("Вставлять фрагменты"),
            tr("Скажите только эту фразу, и вставится весь сохранённый текст: адрес, реквизиты, подпись."),
        )
        self.variables = self.toggle(
            card,
            "snippet_variables",
            tr("Подставлять дату, время и буфер обмена"),
            tr(
                "Вместо {{date}}, {{time}} и {{clipboard}} в тексте фрагмента появятся сегодняшняя дата, время и "
                "скопированный текст. Он попадёт и в историю"
            ),
        )
        self.add_snippet = button(tr("＋ Добавить фрагмент"), lambda: self._edit("snippets", None))
        card.add(row(None, self.add_snippet))
        self.snippets = self._table([tr("Фраза"), tr("Текст")])
        card.add(self.snippets)

        card = self.group(tr("Личный словарь"))
        self.toggle(
            card,
            "dictionary_enabled",
            tr("Исправлять слова по словарю"),
            tr("Слова, которые модель пишет неправильно: имена, названия, термины."),
        )
        self.learn = self.toggle(
            card,
            "learn_words",
            tr("Предлагать исправленные слова"),
            tr("Когда вы исправляете слово в окне SpeechPad. Без вашего согласия ничего не добавляется."),
        )
        self.add_word = button(tr("＋ Добавить слово"), lambda: self._edit("dictionary", None))
        self.save_words = button(tr("Экспорт"), self._export)
        hint = tr("Файл TXT, в строке «как распознаётся = как писать», или CSV с двумя столбцами из Excel")
        self.load_words = button(tr("Импорт"), self._import)
        self._head(card, hint, self.load_words, self.save_words, self.add_word)
        self.words = self._table([tr("Как распознаётся"), tr("Правильное написание")])
        card.add(self.words)
        self.body.addStretch(1)
        self.refresh()

    def _languages(self) -> None:
        self.app.change(command_languages=[c for c, chip in self.chips.items() if chip.isChecked()])

    def refresh(self) -> None:
        """Fill the tables."""
        super().refresh()
        s = self.app.settings
        for code, chip in self.chips.items():
            chip.setChecked(code in s["command_languages"])
            chip.setEnabled(s["commands_enabled"])
        names = {"all": tr("Все"), **dict(_named(COMMAND_LANGUAGES))}
        shown = [
            (i, (c["phrase"], tr(ACTIONS[c["action"]]), names.get(c["lang"], c["lang"])))
            for i, c in enumerate(s["commands"])
            if c["lang"] == "all" or c["lang"] in s["command_languages"]
        ]
        self._fill(self.commands, "commands", shown, 330)
        self.commands.setEnabled(s["commands_enabled"])
        self.add_command.setEnabled(s["commands_enabled"])
        saved = [(i, (r["phrase"], " ".join(r["text"].split())[:200])) for i, r in enumerate(s["snippets"])]
        self._fill(self.snippets, "snippets", saved, 260)
        self.snippets.setEnabled(s["snippets_enabled"])
        self.variables.setEnabled(s["snippets_enabled"])
        self.add_snippet.setEnabled(s["snippets_enabled"] and len(saved) < snippets.MAX_SNIPPETS)
        words = [(i, (d["heard"], d["write"])) for i, d in enumerate(s["dictionary"])]
        self._fill(self.words, "dictionary", words, 260)
        self.words.setEnabled(s["dictionary_enabled"])
        self.learn.setEnabled(s["dictionary_enabled"])
        self.add_word.setEnabled(s["dictionary_enabled"] and len(words) < wordlist.MAX_WORDS)
        self.save_words.setEnabled(bool(words))

    def _form(self, key: str, old: dict | None, others: list[dict]) -> tuple:
        if key == "commands":
            old = old or {"phrase": "", "action": "newline", "lang": "all"}
            fields = [
                ("phrase", tr("Фраза"), old["phrase"], None),
                ("action", tr("Действие"), old["action"], _named(ACTIONS.items())),
                ("lang", tr("Язык"), old["lang"], [("all", tr("Все")), *_named(COMMAND_LANGUAGES)]),
            ]
            return fields, "", None
        if key == "snippets":
            old = old or {"phrase": "", "text": ""}
            fields = [
                ("phrase", tr("Фраза"), old["phrase"], None),
                ("text", tr("Текст"), old["text"], MULTILINE),
            ]
            hint = tr("Например, фраза «manzil», а текст — ваш полный адрес. Текст хранится только на этом компьютере.")
            if self.app.settings["snippet_variables"]:
                hint += "\n" + tr("Можно писать {{date}}, {{time}} и {{clipboard}}.")
            return fields, hint, lambda values: self._snippet_problem(values, others)
        old = old or {"heard": "", "write": ""}
        fields = [
            ("heard", tr("Как распознаётся"), old["heard"], None),
            ("write", tr("Правильное написание"), old["write"], None),
        ]
        return fields, "", None

    def _snippet_problem(self, values: dict, others: list[dict]) -> str:
        s, phrase = self.app.settings, snippets.key(values["phrase"])
        if not phrase:
            return tr("Во фразе должны быть буквы или цифры")
        if len(values["phrase"]) > snippets.MAX_PHRASE or len(values["text"]) > snippets.MAX_TEXT:
            limits = {"phrase": snippets.MAX_PHRASE, "text": snippets.MAX_TEXT}
            return tr("Слишком длинно: фраза до {phrase} знаков, текст до {text}", **limits)
        if whole_command(phrase, s["commands"], s["command_languages"]):
            return tr("Эта фраза уже занята голосовой командой")
        if any(snippets.same(phrase, snippets.key(r["phrase"])) for r in others):
            return tr("Фрагмент с такой фразой уже есть")
        return ""

    def _export(self) -> None:
        path, kind = QFileDialog.getSaveFileName(
            self, tr("Экспорт словаря"), "SpeechPad-words.txt", "TXT (*.txt);;CSV (*.csv)"
        )
        if not path:
            return
        if not path.lower().endswith((".txt", ".csv")):
            path += ".csv" if "csv" in kind else ".txt"
        try:
            wordlist.write(path, self.app.settings["dictionary"])
        except OSError as error:
            self.app.notice.emit(tr("Файл не сохранён: {reason}", reason=error.strerror), "error")
        else:
            self.app.notice.emit(tr("Словарь сохранён"), "info")

    def _import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Импорт словаря"), "", "TXT, CSV (*.txt *.csv)")
        if not path:
            return
        try:
            new = wordlist.read(path)
        except ValueError as error:
            self.app.notice.emit(str(error), "error")
            return
        rows, lost = wordlist.merge(self.app.settings["dictionary"], new)
        self.app.change(dictionary=rows)
        if lost:
            text = tr("Словарь заполнен: не поместилось слов: {lost}", lost=lost)
            self.app.notice.emit(text, "warning")
        else:
            self.app.notice.emit(tr("Добавлено слов: {count}", count=len(new)), "info")


class ProfilesPage(ListPage):
    """Other settings for some programs."""

    def __init__(self, app):
        super().__init__(app, tr("Профили программ"))
        card = self.group(tr("Профили"))
        self.toggle(
            card,
            "profiles_enabled",
            tr("Использовать профили"),
            tr("Профиль выбирается по программе, в которой стоит курсор в начале записи"),
        )
        self.add_profile = button(tr("＋ Добавить программу"), lambda: self._edit("profiles", None))
        hint = tr(
            "Например, в Word — кириллица, в чате — сырой текст, а в терминале — вставка через Ctrl+Shift+V. "
            "Для остальных программ действуют общие настройки."
        )
        self._head(card, hint, self.add_profile)
        titles = [tr("Программа"), tr("Язык"), tr("Текст"), tr("Алфавит"), tr("Формат"), tr("Вставка")]
        self.profiles = self._table(titles)
        for column in range(1, len(titles)):  # The name of the program gets all the room that is left.
            self.profiles.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        card.add(self.profiles)
        self.body.addStretch(1)
        self.refresh()

    def refresh(self) -> None:
        """Fill the table."""
        super().refresh()
        s, same = self.app.settings, "—"
        languages = {"": same, "auto": tr("Авто"), **LANGUAGES}
        short = {"old": "oʻ gʻ sh ch", "new": "ö ğ ş ç", "cyrillic": tr("Кириллица")}
        rows = [
            (
                index,
                (
                    p["exe"],
                    tr(languages[p["language"]]),
                    tr(dict(OUTPUTS).get(p["output"], same)),
                    short.get(p["alphabet"], same),
                    tr(dict(FORMATTING).get(p.get("smart"), same)),
                    PASTE[p["paste"]],
                ),
            )
            for index, p in enumerate(s["profiles"])
        ]
        self._fill(self.profiles, "profiles", rows, 420)
        self.profiles.setVisible(bool(rows))
        self.profiles.setEnabled(s["profiles_enabled"])
        self.add_profile.setEnabled(s["profiles_enabled"] and len(rows) < MAX_PROFILES)

    def _form(self, _key: str, old: dict | None, others: list[dict]) -> tuple:
        old = old or {"exe": "", "language": "", "output": "", "alphabet": "", "smart": "", "paste": "ctrl_v"}
        common = ("", tr("Как в общих настройках"))
        fields = [
            ("exe", tr("Программа"), old["exe"], (EDITABLE, desktop.open_programs())),
            ("language", tr("Язык"), old["language"], [common, ("auto", tr("Авто")), *_named(LANGUAGES.items())]),
            ("output", tr("Текст"), old["output"], [common, *_named(OUTPUTS)]),
            ("alphabet", tr("Узбекский алфавит"), old["alphabet"], [common, *_named(ALPHABETS)]),
            ("smart", tr("Форматирование текста"), old.get("smart", ""), [common, *_named(FORMATTING)]),
            ("paste", tr("Вставка"), old["paste"], list(PASTE.items())),
        ]

        def check(values: dict) -> str:
            name = values["exe"].lower()
            if not name.endswith(".exe") or len(name) > MAX_NAME or any(c in name for c in '\\/:*?"<>|'):
                return tr("Нужно имя файла программы, например winword.exe")
            return tr("Для этой программы профиль уже есть") if name in [r["exe"].lower() for r in others] else ""

        return fields, tr("Выберите открытую программу из списка или напишите имя её файла."), check
