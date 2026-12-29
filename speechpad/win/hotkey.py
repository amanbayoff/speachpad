"""Global hotkey through RegisterHotKey: no keyboard hook, so no work while idle."""

import ctypes
import logging
import re
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

log = logging.getLogger(__name__)
WM_HOTKEY = 0x0312
MOD = {"Alt": 1, "Ctrl": 2, "Shift": 4, "Win": 8}
_NOREPEAT = 0x4000
_VK_ESCAPE = 0x1B
_ESCAPE, _ESCAPE_HELD = 2, 3  # Ids for RegisterHotKey.
# The hotkeys that change the selected text, and what they do. They never turn the microphone on.
SELECTED = {"smart_selected_hotkey": "format", "hotkey_alphabet": "alphabet", "hotkey_case": "case"}
MENU = "hotkey_menu"  # Opens the menu of SpeechPad above the program in front.
# The setting of each hotkey and its id.
SLOTS = {"hotkey": 1, "hotkey2": 4, "hotkey_paste": 5, "smart_hotkey": 6} | {s: 7 + i for i, s in enumerate(SELECTED)}
SLOTS[MENU] = 10
# The hotkeys for single actions of the menu are rows of one setting, `hotkey_actions`. Such a slot is "action:<name>".
ACTION = "action:"
ACTION_NAME = re.compile(r"[a-z0-9_.-]{1,40}")
FIRST_ACTION, MOST_ACTIONS = 20, 24  # Their ids, and how many there may be.
RECORDING = ("ai.speak",)  # The actions that begin with a recording: the microphone goes on at once.

_NAMES = {
    0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x13: "Pause", 0x14: "CapsLock", 0x20: "Space", 0x21: "PageUp",
    0x22: "PageDown", 0x23: "End", 0x24: "Home", 0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down",
    0x2C: "PrintScreen", 0x2D: "Insert", 0x2E: "Delete", 0x5D: "Menu", 0x91: "ScrollLock", 0xBA: ";", 0xBB: "=",
    0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/", 0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
    0x6A: "Num*", 0x6B: "NumPlus", 0x6D: "Num-", 0x6E: "Num.", 0x6F: "Num/",
}  # fmt: skip
_NAMES |= {c: chr(c) for c in (*range(0x30, 0x3A), *range(0x41, 0x5B))}
_NAMES |= {0x60 + i: f"Num{i}" for i in range(10)} | {0x70 + i: f"F{i + 1}" for i in range(24)}
_CODES = {name: code for code, name in _NAMES.items()}
MODIFIER_KEYS = {
    0x10: "Shift", 0x11: "Ctrl", 0x12: "Alt", 0xA0: "Shift", 0xA1: "Shift", 0xA2: "Ctrl", 0xA3: "Ctrl",
    0xA4: "Alt", 0xA5: "Alt", 0x5B: "Win", 0x5C: "Win",
}  # fmt: skip
# Keys that may be used alone because they do not type anything.
_ALONE = {f"F{i}" for i in range(1, 25)} | {"Pause", "ScrollLock", "Insert", "PrintScreen", "Menu"}


def describe(modifiers: set[str], vk: int) -> str | None:
    """Return the text of a combination, or `None` for an unknown key."""
    name = _NAMES.get(vk)
    return "+".join([m for m in ("Ctrl", "Win", "Alt", "Shift") if m in modifiers] + [name]) if name else None


def parse(text: str) -> tuple[int, int] | None:
    """Return modifier flags and the key code, or `None` when the combination is not usable."""
    *modifiers, key = text.split("+")
    if key not in _CODES or any(m not in MOD for m in modifiers):
        return None
    if key not in _ALONE and not set(modifiers) - {"Shift"}:
        return None  # A letter alone would no longer be possible to type.
    return sum(MOD[m] for m in set(modifiers)), _CODES[key]


class _Filter(QAbstractNativeEventFilter):
    """Catches WM_HOTKEY in the message loop of the app."""

    def __init__(self, action):
        super().__init__()
        self._action = action

    def nativeEventFilter(self, _kind, message):  # noqa: N802
        """Called by Qt for every message of the thread."""
        from ctypes import wintypes

        # Do not test `message` itself: the pointer object of PySide6 is always false.
        event = wintypes.MSG.from_address(int(message))
        if event.message == WM_HOTKEY:
            self._action(event.wParam)
            return True, 0
        return False, 0


class Hotkey(QObject):
    """The global hotkeys, and Esc while a recording runs."""

    pressed = Signal()
    second = Signal()
    paste = Signal()
    smart = Signal()
    selected = Signal(str)  # What to do with the selected text.
    menu = Signal()
    action = Signal(str)  # The name of an action of the menu.
    escape = Signal()

    def __init__(self):
        super().__init__()
        self._registered: dict[str, tuple[int, int]] = {}
        self._numbers = dict(SLOTS)  # Also of the actions that have a hotkey now.
        self._last = (0, 0)  # Modifiers and key of the hotkey that was pressed last.
        self._escapes: list[int] = []
        if sys.platform == "win32":
            self._filter = _Filter(self._arrived)
            QCoreApplication.instance().installNativeEventFilter(self._filter)

    def _arrived(self, number: int) -> None:
        signals = {
            "hotkey": self.pressed,
            "hotkey2": self.second,
            "hotkey_paste": self.paste,
            "smart_hotkey": self.smart,
            MENU: self.menu,
        }
        for slot, known in self._numbers.items():
            if number == known:
                self._last = self._registered.get(slot, (0, 0))
                if slot.startswith(ACTION):
                    self.action.emit(slot.removeprefix(ACTION))
                elif slot in SELECTED:
                    self.selected.emit(SELECTED[slot])
                else:
                    signals[slot].emit()
                return
        if number in (_ESCAPE, _ESCAPE_HELD):
            self.escape.emit()

    def register(self, text: str, slot: str = "hotkey") -> bool:
        """Replace a hotkey. Returns False when another program already uses it."""
        self.unregister(slot)
        combination = parse(text)
        number = self._number(slot)
        if combination is None or not number or sys.platform != "win32":
            return False
        modifiers, vk = combination
        done = bool(ctypes.windll.user32.RegisterHotKey(None, number, modifiers | _NOREPEAT, vk))
        if done:
            self._registered[slot] = combination
        log.info("Hotkey %s: %s", text, "registered" if done else "refused by Windows")
        return done

    def _number(self, slot: str) -> int:
        """Return the id of a slot, a free one for an action that is new here, or 0."""
        if slot not in self._numbers:
            free = set(range(FIRST_ACTION, FIRST_ACTION + MOST_ACTIONS)) - set(self._numbers.values())
            if not free or not ACTION_NAME.fullmatch(slot.removeprefix(ACTION)):
                return 0
            self._numbers[slot] = min(free)
        return self._numbers[slot]

    def unregister(self, slot: str | None = None) -> None:
        """Release one hotkey or all of them."""
        for name in [slot] if slot else list(self._numbers):
            if self._registered.pop(name, None):
                ctypes.windll.user32.UnregisterHotKey(None, self._numbers[name])
            if name not in SLOTS:
                self._numbers.pop(name, None)

    def pressed_before(self, text: str) -> None:
        """Remember a hotkey that the background program has noticed: `is_down` must watch the right key."""
        self._last = parse(text) or (0, 0)

    def is_down(self) -> bool:
        """Whether the main key of the last hotkey is still held."""
        return sys.platform == "win32" and bool(ctypes.windll.user32.GetAsyncKeyState(self._last[1]) & 0x8000)

    def watch_escape(self) -> None:
        """Take Esc from the other programs until `release_escape`. A held hotkey changes it to Ctrl+Alt+Esc."""
        if sys.platform != "win32" or self._escapes:
            return
        for number, modifiers in ((_ESCAPE, 0), (_ESCAPE_HELD, self._last[0])):
            if (number == _ESCAPE or modifiers) and ctypes.windll.user32.RegisterHotKey(
                None, number, modifiers | _NOREPEAT, _VK_ESCAPE
            ):
                self._escapes.append(number)

    def release_escape(self) -> None:
        """Give Esc back."""
        while self._escapes:
            ctypes.windll.user32.UnregisterHotKey(None, self._escapes.pop())
