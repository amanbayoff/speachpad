"""Write what the background program (tray/, in Rust) shares with the Python code: texts, keys, defaults.

Usage: tray_data.py. A test compares the file with the code, so the two cannot drift apart.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
TARGET = ROOT / "tray/data.json"
TEXTS = {
    "open": "Открыть {app_name}",
    "start": "Начать запись",
    "stop": "Остановить запись",
    "quit": "Выход",
    "busy": "Клавиша {key} занята. Выберите другую в «Настройки → Горячие клавиши».",
    "failed": "SpeechPad не запустился.\n{reason}",
    "old_processor": "Процессор этого компьютера слишком старый: программе нужны инструкции SSE4.2",
}
SETTINGS = (  # And the hotkeys.
    "hotkey_actions", "ui_language", "hotkey_mode", "escape_cancels", "sound", "microphone", "load", "wake_enabled", "wizard_done",
)  # fmt: skip


def content() -> str:
    """Return the file as it must be."""
    from speechpad import i18n
    from speechpad.config import DEFAULTS
    from speechpad.win import hotkey

    settings = (*hotkey.SLOTS, *SETTINGS)
    before, texts = i18n.language, {}
    for language in i18n.UI_LANGUAGES:
        i18n.set_language(language)
        texts[language] = {key: i18n.tr(text).replace("{app_name}", "SpeechPad") for key, text in TEXTS.items()}
    i18n.set_language(before)
    data = {
        "texts": texts,
        "keys": hotkey._CODES,
        "alone": sorted(hotkey._ALONE),
        "modifiers": hotkey.MOD,
        "recording_actions": hotkey.RECORDING,
        "defaults": {key: DEFAULTS[key] for key in settings},
    }
    return json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    TARGET.write_text(content(), encoding="utf-8", newline="\n")
