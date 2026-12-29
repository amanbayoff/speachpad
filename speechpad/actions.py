"""What the menu of SpeechPad can do. The part without internet and the part with an AI service are always apart."""

from dataclasses import dataclass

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
]
BY_ID = {action.id: action for action in ALL}
CONNECT = Action("ai.connect", "Подключить модель", "plug", ONLINE)
PAGES = {"open.file": "files", "open.converter": "converter", "open.history": "history", "open.settings": "menu"}


def ordered(settings: dict, part: str) -> list[Action]:
    """Return all actions of a part in the order of the person. New ones come at their usual place, at the end."""
    actions = [action for action in ALL if action.part == part]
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
