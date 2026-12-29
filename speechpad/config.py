"""Settings stored as JSON. Unknown or broken values never stop the app."""

import copy
import json
import logging
import os
import re
from pathlib import Path

from speechpad import computer, connections, wake_words
from speechpad.i18n import UI_LANGUAGES, tr
from speechpad.languages import LANGUAGES
from speechpad.paths import data_dir
from speechpad.tasks import FIX, TARGETS
from speechpad.text.commands import ACTIONS, COMMANDS_VERSION, DEFAULT_COMMANDS, with_new
from speechpad.text.fillers import DEFAULT_FILLERS, MAX_FILLER, MAX_FILLERS, PLACES
from speechpad.text.learn import MAX_REJECTED, MOST_LETTERS
from speechpad.text.snippets import MAX_PHRASE, MAX_SNIPPETS, MAX_TEXT
from speechpad.win.hotkey import ACTION_NAME, MOST_ACTIONS

log = logging.getLogger(__name__)

DEFAULTS = {
    "languages": ["uz", "kk", "ru"],
    "auto_language": True,
    "language": "uz",
    "uz_alphabet": "old",
    "hotkey": "Ctrl+Alt+Space",
    "hotkey_mode": "toggle",
    "escape_cancels": True,
    "hotkey2": "",
    "hotkey2_language": "auto",
    "hotkey2_output": "",
    "hotkey_paste": "",
    "hotkey_alphabet": "",
    "hotkey_case": "",
    "hotkey_menu": "",
    "hotkey_actions": [],  # Rows with the name of an action of the menu and its key.
    "menu_hidden": [],  # Names of actions.
    "menu_order": [],
    "menu_offered": False,  # The home page has told about the menu.
    "add_space": True,
    "restore_clipboard": True,
    "output": "e2e",
    "indicator": True,
    "preview": True,
    "sound": True,
    "duck_audio": False,
    "duck_level": 20,
    "close_to_tray": True,
    "theme": "system",
    "ui_language": "ru",
    "microphone": "",
    "device": "auto",
    "model": "base",
    "load": "first",
    "unload_minutes": 15,
    "ram_unload": False,
    "ram_percent": 85,
    "free_gpu_fullscreen": True,
    "save_history": True,
    "audio_days": 30,
    "text_days": 30,
    "commands_enabled": True,
    "command_languages": ["uz", "ru", "kk"],
    "commands": DEFAULT_COMMANDS,
    "commands_version": COMMANDS_VERSION,
    "dictionary_enabled": True,
    "dictionary": [],
    "learn_words": True,
    "dictionary_rejected": [],  # Corrections that the person does not want in the dictionary.
    "snippets_enabled": True,
    "snippet_variables": False,
    "snippets": [],
    "fillers_enabled": False,
    "fillers": DEFAULT_FILLERS,
    "profiles_enabled": True,
    "profiles": [],
    "click_play": True,
    "ai_connections": [],  # Without the keys: see `connections.py`.
    "ai_main": "",
    "ai_actions": [],  # Those that the person has made.
    "ai_links": [],  # Actions with a connection of their own.
    "ai_languages": ["uz", "ru", "en", "kk"],  # In the menu of the translation.
    "ai_language_last": "",
    "ai_auto": False,  # Send every dictation to the main service.
    "ai_auto_action": FIX,
    "smart_always": False,
    "smart_hotkey": "",
    "smart_selected_hotkey": "",
    "smart_device": "auto",
    "wake_enabled": False,
    "wake_word": wake_words.DEFAULT,
    "wake_actions": ["dictation"],
    "wizard_done": False,
    "check_updates": True,
    "last_update_check": "",
    "last_version": "",
}
MAX_ROWS = 2000
MAX_FILE = 5 * 2**20
MAX_PROFILES = 100
MAX_ACTIONS = 200  # Of the menu, with those of the person.
MAX_NAME = 260
MAX_KEY = 40
MAX_OWN = 50  # Actions that the person has made.
MAX_TITLE = 80
MAX_ADDRESS = 500
_ID = re.compile("[a-z0-9]{1,30}")
# What versions before 1.6.0 knew about their only service.
_OLD_AI = {"ai_enabled": False, "ai_url": connections.DEFAULT_URL, "ai_model": "", "ai_prompt": ""}
_CHOICES = {
    "uz_alphabet": ("old", "new", "cyrillic"),
    "hotkey_mode": ("toggle", "hold"),
    "output": ("e2e", "raw"),
    "theme": ("system", "light", "dark"),
    "ui_language": tuple(UI_LANGUAGES),
    "hotkey2_language": ("auto", *LANGUAGES),
    "hotkey2_output": ("", "e2e", "raw"),
    "duck_level": (0, 20, 50),
    "device": ("auto", "cpu", "gpu"),
    "model": ("base", "lite"),
    "load": ("start", "first"),
    "smart_device": ("auto", "cpu", "gpu"),
    "unload_minutes": (5, 15, 30, 0),
    "audio_days": (1, 7, 30, 90, 0),
    "text_days": (1, 7, 30, 90, 0),
}
# An empty value means "as in the common settings".
PROFILE = {
    "language": ("", "auto", *LANGUAGES),
    "output": ("", "e2e", "raw"),
    "alphabet": ("", "old", "new", "cyrillic"),
    "paste": ("ctrl_v", "ctrl_shift_v"),
    "smart": ("", "always", "never"),  # The formatting. Profiles of older versions do not have it.
}


def _rows(value: list, limit: int, texts: dict[str, int], choices: dict[str, tuple]) -> bool:
    """Whether a list holds dictionaries with short texts and known values."""
    return len(value) <= limit and all(
        isinstance(r, dict)
        and all(isinstance(r.get(f), str) and len(r[f]) <= n for f, n in texts.items())
        and all(isinstance(r.get(f), str) and r[f] in allowed for f, allowed in choices.items())
        for r in value
    )


def _own_names(rows: list) -> bool:
    names = [row["id"] for row in rows]
    return len(set(names)) == len(names) and all(map(_ID.fullmatch, names))


def _valid(key: str, value) -> bool:
    default = DEFAULTS[key]
    if type(value) is not type(default):
        return False
    if isinstance(default, list) and len(value) > MAX_ROWS:
        return False
    if key in ("languages", "command_languages") and (
        not all(isinstance(v, str) for v in value) or len(set(value)) != len(value)
    ):
        return False
    if key in _CHOICES:
        return value in _CHOICES[key]
    if key == "wake_word":
        return len(value) <= wake_words.MAX_LENGTH
    if key == "wake_actions":
        return bool(value) and all(v in wake_words.ACTIONS for v in value) and len(set(map(str, value))) == len(value)
    if key == "languages":
        return bool(value) and all(v in LANGUAGES for v in value)
    if key == "command_languages":
        return all(v in ("uz", "ru", "kk") for v in value)
    if key == "language":
        return value in LANGUAGES
    if key == "ram_percent":
        return 50 <= value <= 98
    if key == "snippets":  # The limits keep the file far below MAX_FILE.
        return _rows(value, MAX_SNIPPETS, {"phrase": MAX_PHRASE, "text": MAX_TEXT}, {})
    if key == "dictionary_rejected":
        return _rows(value, MAX_REJECTED, {"heard": MOST_LETTERS, "write": MOST_LETTERS}, {})
    if key == "fillers":
        return _rows(value, MAX_FILLERS, {"word": MAX_FILLER}, {"lang": ("all", "uz", "ru", "kk"), "where": PLACES})
    if key == "profiles":
        return _rows(value, MAX_PROFILES, {"exe": MAX_NAME}, PROFILE)
    if key in ("menu_hidden", "menu_order"):
        return len(value) <= MAX_ACTIONS and all(isinstance(v, str) and ACTION_NAME.fullmatch(v) for v in value)
    if key == "hotkey_actions":
        return _rows(value, MOST_ACTIONS, {"action": MAX_KEY, "key": MAX_KEY}, {}) and all(
            ACTION_NAME.fullmatch(r["action"]) for r in value
        )
    if key == "ai_connections":
        texts = {"id": MAX_KEY, "name": MAX_TITLE, "url": MAX_ADDRESS, "model": MAX_ADDRESS, "prompt": MAX_TEXT}
        return _rows(value, connections.MOST, texts, {}) and _own_names(value)
    if key == "ai_actions":
        texts = {"id": MAX_KEY, "name": MAX_TITLE, "prompt": MAX_TEXT}
        return _rows(value, MAX_OWN, texts, {"needs": ("text", "nothing")}) and _own_names(value)
    if key == "ai_links":
        return _rows(value, MAX_ACTIONS, {"action": MAX_KEY, "connection": MAX_KEY}, {})
    if key == "ai_languages":
        known = all(isinstance(v, str) and v in TARGETS for v in value)
        return bool(value) and known and len(set(value)) == len(value)
    if key == "ai_language_last":
        return value == "" or value in TARGETS
    if key == "ai_auto_action":
        return ACTION_NAME.fullmatch(value) is not None
    if key == "ai_main":
        return len(value) <= MAX_KEY
    fields = {"commands": ("phrase", "action", "lang"), "dictionary": ("heard", "write")}.get(key)
    if fields:
        rows_ok = all(isinstance(r, dict) and all(isinstance(r.get(f), str) for f in fields) for r in value)
        return rows_ok and all(r.get("action", "newline") in ACTIONS for r in value)
    return True


def _read(path: Path) -> object:
    """Read JSON. Every kind of damage, also absurd nesting or size, becomes a `ValueError`."""
    try:
        if path.stat().st_size > MAX_FILE:
            raise ValueError("The file is too large")
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, RecursionError) as error:
        raise ValueError(str(error)) from error


def _from_old_ai(data: dict) -> dict:
    """Turn the only service of the versions before 1.6.0 into a connection.

    It does not correct every dictation any more: the person has to turn that on again.
    """
    old = {k: data[k] if type(data.get(k)) is type(default) else default for k, default in _OLD_AI.items()}
    if "ai_connections" in data or old == _OLD_AI:
        return {}
    first = connections.from_old(old["ai_url"], old["ai_model"], old["ai_prompt"])
    return {"ai_connections": [first], "ai_main": first["id"]}


def clean(data: object, defaults: dict | None = None) -> dict:
    """Return complete settings, taking only the valid values from `data`. `defaults` are stronger than the usual ones."""
    result = copy.deepcopy(DEFAULTS) | (defaults or {})
    if isinstance(data, dict):
        for key, value in (data | _from_old_ai(data)).items():
            if key == "profiles" and isinstance(value, list):
                value = [{"smart": ""} | row if isinstance(row, dict) else row for row in value]
            if key in DEFAULTS and _valid(key, value):
                result[key] = value
        if (version := data.get("commands_version", 0)) != COMMANDS_VERSION:
            version = version if type(version) is int else 0
            phrases = [snippet["phrase"] for snippet in result["snippets"]]
            result["commands"] = with_new(result["commands"], version, phrases, MAX_ROWS)
            result["commands_version"] = COMMANDS_VERSION
    if result["language"] not in result["languages"]:
        result["language"] = result["languages"][0]
    return result


class Settings(dict):
    """Settings of the app. Every change is written to disk."""

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = path or data_dir() / "settings.json"
        data = None
        if self.path.exists():
            try:
                data = _read(self.path)
            except ValueError as error:
                log.error("Settings file is damaged, using defaults: %s", error)
                try:  # Keep it: the dictionary inside may be worth saving by hand.
                    self.path.replace(self.path.with_suffix(".damaged.json"))
                except OSError:
                    pass
        # Every saved file is complete, so what the person has now stays as it is.
        self.update(clean(data, None if self.path.exists() else computer.weak_defaults()))

    def change(self, **values) -> None:
        """Set values and save."""
        self.update(values)
        self.save()

    def save(self) -> None:
        """Write through a temporary file so a crash cannot leave half a file."""
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(dict(self), ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError:  # A full disk: the new values work until the program ends.
            log.exception("Settings were not saved")

    def export_to(self, path: str) -> None:
        """Save a copy for another computer."""
        payload = {"app": "SpeechPad", "settings": dict(self)}
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def import_from(self, path: str) -> None:
        """Load a copy. Raises `ValueError` when the file is something else."""
        try:
            data = _read(Path(path))
        except ValueError as error:
            raise ValueError(tr("Неверный файл настроек")) from error
        if not isinstance(data, dict) or data.get("app") != "SpeechPad" or not isinstance(data.get("settings"), dict):
            raise ValueError(tr("Неверный файл настроек"))
        self.update(clean(data["settings"]))
        self.save()
