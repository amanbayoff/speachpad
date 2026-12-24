"""Work with other windows: insert text, undo it, detect full-screen programs."""

import ctypes
import sys
import time
from ctypes import wintypes

from PySide6.QtCore import QByteArray, QMimeData, QTimer
from PySide6.QtGui import QGuiApplication

WINDOWS = sys.platform == "win32"
_VK_BACK, _VK_CONTROL, _VK_V, _VK_RETURN = 0x08, 0x11, 0x56, 0x0D
_KEY_UP = 2
_MODIFIERS = (0x10, 0x11, 0x12, 0x5B, 0x5C)
# Tells clipboard managers and the Windows clipboard history to leave our text alone.
_PRIVATE = ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard")


class _Keyboard(ctypes.Structure):
    _fields_ = [
        ("vk", wintypes.WORD),
        ("scan", wintypes.WORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("extra", ctypes.c_size_t),
    ]


class _Union(ctypes.Union):
    _fields_ = [("ki", _Keyboard), ("size", ctypes.c_byte * 32)]  # MOUSEINPUT is the largest member.


class _Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _Union)]


def _press(*keys: tuple[int, int]) -> bool:
    """Send `(virtual key, flags)` events. Returns False when Windows refuses them."""
    events = (_Input * len(keys))()
    for event, (vk, flags) in zip(events, keys, strict=True):
        event.type = 1
        event.u.ki = _Keyboard(vk, ctypes.windll.user32.MapVirtualKeyW(vk, 0), flags, 0, 0)
    return ctypes.windll.user32.SendInput(len(keys), events, ctypes.sizeof(_Input)) == len(keys)


def foreground() -> int:
    """Return the handle of the active window."""
    if not WINDOWS:
        return 0
    ctypes.windll.user32.GetForegroundWindow.restype = wintypes.HWND
    return ctypes.windll.user32.GetForegroundWindow() or 0


def is_ours(window: int) -> bool:
    """Whether the window belongs to this process."""
    if not WINDOWS or not window:
        return False
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(pid))
    return pid.value == ctypes.windll.kernel32.GetCurrentProcessId()


def activate(window: int) -> bool:
    """Bring a window to the front."""
    if not WINDOWS or not ctypes.windll.user32.IsWindow(wintypes.HWND(window)):
        return False
    ctypes.windll.user32.SetForegroundWindow(wintypes.HWND(window))
    for _ in range(20):
        if foreground() == window:
            return True
        time.sleep(0.01)
    return False


def _wait_for_free_keys() -> None:
    """A held Ctrl or Win would turn our keys into another shortcut."""
    state = ctypes.windll.user32.GetAsyncKeyState
    for _ in range(100):
        if not any(state(vk) & 0x8000 for vk in _MODIFIERS):
            return
        time.sleep(0.01)
    _press(*((vk, _KEY_UP) for vk in _MODIFIERS))


def insert(text: str) -> bool:
    """Paste text where the cursor is and give the clipboard back afterwards."""
    if not WINDOWS:
        return False
    clipboard = QGuiApplication.clipboard()
    old, saved = clipboard.mimeData(), QMimeData()
    for name in old.formats() if old else ():
        saved.setData(name, old.data(name))
    data = QMimeData()
    data.setText(text)
    for name in _PRIVATE:
        data.setData(f'application/x-qt-windows-mime;value="{name}"', QByteArray(b"\0\0\0\0"))
    clipboard.setMimeData(data)
    _wait_for_free_keys()
    sent = _press((_VK_CONTROL, 0), (_VK_V, 0), (_VK_V, _KEY_UP), (_VK_CONTROL, _KEY_UP))

    def restore() -> None:
        if clipboard.text() == text:  # Something newer in the clipboard stays.
            if saved.formats():
                clipboard.setMimeData(saved)
            else:
                clipboard.clear()

    if sent:  # Slow programs read the clipboard a moment after Ctrl+V.
        QTimer.singleShot(800, restore)
    return sent


def erase(count: int) -> bool:
    """Press Backspace `count` times."""
    if not WINDOWS:
        return False
    _wait_for_free_keys()
    for start in range(0, count, 50):
        part = min(50, count - start)
        if not _press(*[(_VK_BACK, 0), (_VK_BACK, _KEY_UP)] * part):
            return False
        time.sleep(0.01)
    return True


def fullscreen() -> bool:
    """Whether a game, a film or a presentation covers the screen."""
    if not WINDOWS:
        return False
    state = ctypes.c_int()
    if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)):
        return False
    return state.value in (2, 3, 4)  # Busy, Direct3D full screen, presentation.
