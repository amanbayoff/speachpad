"""What the menu of SpeechPad can do. The part without internet and the part with an AI service are always apart."""

import secrets
from dataclasses import dataclass

from speechpad import tasks
from speechpad.i18n import tr
from speechpad.tasks import OWN
from speechpad.win.hotkey import ACTION

OFFLINE, ONLINE = "offline", "online"


@dataclass(frozen=True)
class Action:
    """One line of the menu. The title is the key of a translation."""

    id: str
    title: str
    icon: str
    part: str = OFFLINE
    text: bool = False  # Works only on a selected text.
    more: bool = False  # Opens a list.
    slot: str = ""  # The setting of its hotkey, when it has one of its own.
    own: bool = False  # The person has given it its name.

    @property
    def name(self) -> str:
        """The title in the language of the interface."""
        return self.title if self.own else tr(self.title)


ALL = [
    Action("text.alphabet", "Сменить алфавит", "swap", text=True, slot="hotkey_alphabet"),
    Action("text.case", "Сменить регистр", "case", text=True, slot="hotkey_case"),
    Action("text.format", "Отформатировать", "list", text=True, slot="smart_selected_hotkey"),
    Action("text.word", "Добавить в словарь…", "book", text=True),
    Action("talk.start", "Начать диктовку", "mic", slot="hotkey"),
    Action("talk.paste", "Вставить последний текст", "again", slot="hotkey_paste"),
    Action("talk.undo", "Отменить последнюю вставку", "undo"),
    Action("insert.snippets", "Фрагменты", "command", more=True),
    Action("insert.recent", "Последние тексты", "clock", more=True),
    Action("open.file", "Распознать файл", "file"),
    Action("open.converter", "Конвертер", "swap"),
    Action("open.history", "История", "clock"),
    Action("open.settings", "Настройки", "settings"),
    Action(tasks.TRANSLATE, "Перевести", "globe", ONLINE, text=True, more=True),
    Action(tasks.FIX, "Исправить ошибки", "check", ONLINE, text=True),
    Action(tasks.FORMAL, "Официальный стиль", "pen", ONLINE, text=True),
    Action(tasks.SIMPLE, "Проще", "pen", ONLINE, text=True),
    Action(tasks.SHORTER, "Короче", "pen", ONLINE, text=True),
    Action(tasks.LONGER, "Подробнее", "pen", ONLINE, text=True),
    Action(tasks.SUMMARY, "Краткое содержание", "list", ONLINE, text=True),
    Action(tasks.TASKS, "Список задач", "list", ONLINE, text=True),
    Action(tasks.ASK, "Своё задание…", "edit", ONLINE),
    Action(tasks.SPEAK, "Сказать и перевести", "mic", ONLINE, more=True),
]
BY_ID = {action.id: action for action in ALL}
CONNECT = Action("ai.connect", "Подключить модель", "plug", ONLINE)
PAGES = {"open.file": "files", "open.converter": "converter", "open.history": "history", "open.settings": "menu"}


def own(settings: dict, name: str) -> dict | None:
    """Return an action that the person has made."""
    return next((row for row in settings["ai_actions"] if OWN + row["id"] == name), None)


def own_names(settings: dict) -> dict[str, str]:
    """Return the names of the actions that the person has made."""
    return {OWN + row["id"]: row["name"] for row in settings["ai_actions"]}


def new_own(rows: list[dict], name: str, prompt: str, needs: str) -> dict | None:
    """Return a new action of the person, or nothing when there are too many. Its id was never used before."""
    from speechpad.config import MAX_OWN, MAX_TITLE

    if len(rows) >= MAX_OWN:
        return None
    return {"id": secrets.token_hex(4), "name": name.strip()[:MAX_TITLE], "prompt": prompt.strip(), "needs": needs}


def forget_own(app, own_id: str) -> None:
    """Delete an action of the person with its hotkey and its place in the menu."""
    name, s = OWN + own_id, app.settings
    app.drop_hotkey(ACTION + name)
    app.change(
        ai_actions=[row for row in s["ai_actions"] if row["id"] != own_id],
        ai_links=[row for row in s["ai_links"] if row["action"] != name],
        menu_hidden=[n for n in s["menu_hidden"] if n != name],
        menu_order=[n for n in s["menu_order"] if n != name],
        **({"ai_auto": False, "ai_auto_action": tasks.FIX} if s["ai_auto_action"] == name else {}),
    )


def _own(settings: dict) -> list[Action]:
    return [
        Action(OWN + row["id"], row["name"], "spark", ONLINE, text=row["needs"] == "text", own=True)
        for row in settings["ai_actions"]
    ]


def find(settings: dict, name: str) -> Action | None:
    """Return an action by its id."""
    return BY_ID.get(name) or next((action for action in _own(settings) if action.id == name), None)


def ordered(settings: dict, part: str) -> list[Action]:
    """Return all actions of a part in the order of the person. New ones come at their usual place, at the end."""
    actions = [action for action in (*ALL, *_own(settings)) if action.part == part]
    places = {name: number for number, name in enumerate(settings["menu_order"])}
    return sorted(actions, key=lambda action: places.get(action.id, len(places)))


def moved(settings: dict, part: str, name: str, step: int) -> list[str]:
    """Return the order after one action was moved up or down inside of its part."""
    names = {p: [action.id for action in ordered(settings, p)] for p in (OFFLINE, ONLINE)}
    row = names[part]
    old = row.index(name)
    new = min(max(old + step, 0), len(row) - 1)
    row.insert(new, row.pop(old))
    return names[OFFLINE] + names[ONLINE]


def key_of(settings: dict, action: Action) -> str:
    """Return the hotkey of an action, or nothing."""
    if action.slot:
        return settings[action.slot]
    return next((row["key"] for row in settings["hotkey_actions"] if row["action"] == action.id), "")
