"""Global hotkey through RegisterHotKey: no keyboard hook, so no work while idle."""

import ctypes
import logging
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

log = logging.getLogger(__name__)
WM_HOTKEY = 0x0312
MOD = {"Alt": 1, "Ctrl": 2, "Shift": 4, "Win": 8}
_NOREPEAT = 0x4000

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
    """Catches WM_HOTKEY in the message loop of the app.

    It must be a class of its own: PySide6 never calls the filter of a class that is also a `QObject`.
    """

    def __init__(self, action):
        super().__init__()
        self._action = action

    def nativeEventFilter(self, _kind, message):  # noqa: N802
        """Called by Qt for every message of the thread."""
        from ctypes import wintypes

        if message and wintypes.MSG.from_address(int(message)).message == WM_HOTKEY:
            self._action()
            return True, 0
        return False, 0


class Hotkey(QObject):
    """One global hotkey."""

    pressed = Signal()

    def __init__(self):
        super().__init__()
        self._registered = False
        if sys.platform == "win32":
            self._filter = _Filter(self.pressed.emit)
            QCoreApplication.instance().installNativeEventFilter(self._filter)

    def register(self, text: str) -> bool:
        """Replace the hotkey. Returns False when another program already uses it."""
        self.unregister()
        combination = parse(text)
        if combination is None or sys.platform != "win32":
            return False
        modifiers, vk = combination
        self._registered = bool(ctypes.windll.user32.RegisterHotKey(None, 1, modifiers | _NOREPEAT, vk))
        log.info("Hotkey %s: %s", text, "registered" if self._registered else "refused by Windows")
        return self._registered

    def unregister(self) -> None:
        """Release the hotkey."""
        if self._registered:
            ctypes.windll.user32.UnregisterHotKey(None, 1)
            self._registered = False
