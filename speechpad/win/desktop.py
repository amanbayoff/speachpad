"""Work with other windows: insert text, undo it, detect full-screen programs."""

import ctypes
import logging
import sys
import time
from ctypes import wintypes

from PySide6.QtCore import QByteArray, QMimeData, QTimer
from PySide6.QtGui import QGuiApplication

log = logging.getLogger(__name__)
WINDOWS = sys.platform == "win32"
_VK_BACK, _VK_SHIFT, _VK_CONTROL, _VK_V, _VK_Z = 0x08, 0x10, 0x11, 0x56, 0x5A
_KEY_UP = 2
_MODIFIERS = (0x10, 0x11, 0x12, 0x5B, 0x5C)
# Tells clipboard managers and the Windows clipboard history to leave our text alone.
_BACKUP_SECONDS = 0.4  # For all formats of the clipboard together.
_KEEP = ("text/plain", "text/html", "text/uri-list", "text/rtf", "Rich Text Format", "Preferred DropEffect")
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


def _process_name(window: int) -> str:
    kernel, pid = ctypes.windll.kernel32, wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(pid))
    kernel.OpenProcess.restype = wintypes.HANDLE
    process = kernel.OpenProcess(0x1000, False, pid.value) if pid.value else None  # Only the name may be asked.
    if not process:
        return ""
    try:
        path, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        done = kernel.QueryFullProcessImageNameW(wintypes.HANDLE(process), 0, path, ctypes.byref(size))
        return path.value.rsplit("\\", 1)[-1].lower() if done else ""
    finally:
        kernel.CloseHandle(wintypes.HANDLE(process))


def program(window: int) -> str:
    """Return the file name of the program that owns a window, for example `winword.exe`."""
    if not WINDOWS or not window:
        return ""
    name = _process_name(window)
    if name == "applicationframehost.exe":  # Programs from the Store live inside a window of Windows.
        find = ctypes.windll.user32.FindWindowExW
        find.restype = wintypes.HWND
        inner = find(wintypes.HWND(window), None, "Windows.UI.Core.CoreWindow", None)
        name = (_process_name(inner) if inner else "") or name
    return name


def open_programs() -> list[str]:
    """Return the file names of the programs that have a window now."""
    if not WINDOWS:
        return []
    user, found = ctypes.windll.user32, set()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(window, _):
        handle = wintypes.HWND(window)
        shown = user.IsWindowVisible(handle) and user.GetWindowTextLengthW(handle) and not is_ours(window)
        if shown and (name := program(window)):
            found.add(name)
        return True

    user.EnumWindows(visit, 0)
    return sorted(found)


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


def _clipboard_answers() -> bool:
    """Whether the program that owns the clipboard is alive. Reading waits for it without any limit."""
    if not WINDOWS:
        return True
    user = ctypes.windll.user32
    user.GetClipboardOwner.restype = wintypes.HWND
    owner = user.GetClipboardOwner()
    if not owner or is_ours(owner):
        return True
    answer = ctypes.c_size_t()
    return bool(user.SendMessageTimeoutW(wintypes.HWND(owner), 0, 0, 0, 2, 300, ctypes.byref(answer)))


def clipboard_text() -> str:
    """Return the text of the clipboard, or nothing when its owner hangs."""
    return QGuiApplication.clipboard().text() if _clipboard_answers() else ""


def backup(old: QMimeData | None) -> QMimeData:
    """Copy what people miss: text, pictures, files. Other formats are made on request and can take seconds."""
    saved, end = QMimeData(), time.monotonic() + _BACKUP_SECONDS
    names = old.formats() if old else []
    for name in names:
        if name.startswith("text/plain") or any(name == k or f'"{k}"' in name for k in _KEEP):
            saved.setData(name, old.data(name))
        if time.monotonic() > end:
            return saved
    if not saved.formats() and old and old.hasImage():
        saved.setImageData(old.imageData())
    return saved


def _type_keys(text: str) -> bool:
    """Send the text as single characters, without the clipboard."""
    units = text.encode("utf-16-le")
    codes = [int.from_bytes(units[i : i + 2], "little") for i in range(0, len(units), 2)]
    for start in range(0, len(codes), 100):
        part = codes[start : start + 100]
        events = (_Input * (2 * len(part)))()
        for number, event in enumerate(events):
            event.type = 1
            event.u.ki = _Keyboard(0, part[number // 2], 4 | (_KEY_UP if number % 2 else 0), 0, 0)
        if ctypes.windll.user32.SendInput(len(events), events, ctypes.sizeof(_Input)) != len(events):
            return False
    return True


def rich(text: str, html: str = "") -> QMimeData:
    """Return a content for the clipboard: every program takes the form it knows."""
    data = QMimeData()
    data.setText(text)
    if html:
        data.setHtml(html)
    return data


def insert(text: str, with_shift: bool = False, give_back: bool = True, html: str = "") -> bool:
    """Paste text where the cursor is with Ctrl+V or Ctrl+Shift+V, and give the clipboard back afterwards."""
    if not WINDOWS:
        return False
    clipboard = QGuiApplication.clipboard()
    answers = _clipboard_answers()
    if not answers:
        log.warning("The program that owns the clipboard does not answer")
        if "\n" not in text:  # A typed Enter would send a message in a chat.
            _wait_for_free_keys()
            return _type_keys(text)
    give_back = give_back and answers
    saved = backup(clipboard.mimeData()) if give_back else QMimeData()
    data = rich(text, html)
    for name in _PRIVATE:
        data.setData(f'application/x-qt-windows-mime;value="{name}"', QByteArray(b"\0\0\0\0"))
    clipboard.setMimeData(data)
    _wait_for_free_keys()
    keys = [_VK_CONTROL, _VK_SHIFT, _VK_V] if with_shift else [_VK_CONTROL, _VK_V]
    sent = _press(*((vk, 0) for vk in keys), *((vk, _KEY_UP) for vk in reversed(keys)))

    def restore() -> None:
        if clipboard.ownsClipboard() and clipboard.text() == text:  # Something newer in the clipboard stays.
            if saved.formats():
                clipboard.setMimeData(saved)
            else:
                clipboard.clear()

    if sent and give_back:  # Slow programs read the clipboard a moment after Ctrl+V.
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


def take_back() -> bool:
    """Press Ctrl+Z: a formatted text has other characters in every program, so they cannot be counted."""
    if not WINDOWS:
        return False
    _wait_for_free_keys()
    return _press((_VK_CONTROL, 0), (_VK_Z, 0), (_VK_Z, _KEY_UP), (_VK_CONTROL, _KEY_UP))


def fullscreen() -> bool:
    """Whether a game, a film or a presentation covers the screen."""
    if not WINDOWS:
        return False
    state = ctypes.c_int()
    if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)):
        return False
    return state.value in (2, 3, 4)  # Busy, Direct3D full screen, presentation.
