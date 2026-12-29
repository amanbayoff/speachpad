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
_VK_BACK, _VK_SHIFT, _VK_CONTROL, _VK_C, _VK_V, _VK_Z, _VK_LEFT = 0x08, 0x10, 0x11, 0x43, 0x56, 0x5A, 0x25
_KEY_UP, _EXTENDED = 2, 1
_MODIFIERS = (0x10, 0x11, 0x12, 0x5B, 0x5C)
_BACKUP_SECONDS = 0.4  # For all formats of the clipboard together.
_KEEP = ("text/plain", "text/html", "text/uri-list", "text/rtf", "Rich Text Format", "Preferred DropEffect")
# Tells clipboard managers and the Windows clipboard history to leave our text alone.
_PRIVATE = ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard")
# Here Ctrl+C stops the running program instead of copying.
_TERMINAL_CLASSES = {
    "consolewindowclass", "pseudoconsolewindow", "cascadia_hosting_window_class", "mintty", "putty", "kitty",
    "virtualconsoleclass", "org.wezfurlong.wezterm",
}  # fmt: skip
_TERMINALS = {
    "windowsterminal", "windowsterminalpreview", "cmd", "powershell", "powershell_ise", "pwsh", "conhost",
    "openconsole", "mintty", "putty", "kitty", "alacritty", "wezterm-gui", "conemu", "conemu64", "tabby", "hyper",
    "warp", "rio", "termius", "mobaxterm", "securecrt", "xshell", "wsl", "bash", "ubuntu", "far", "cmder",
}  # fmt: skip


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


def is_terminal(window: int) -> bool:
    """Whether a window is a console or another program where Ctrl+C means "stop"."""
    if not WINDOWS or not window:
        return False
    name = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetClassNameW(wintypes.HWND(window), name, 256)
    return name.value.lower() in _TERMINAL_CLASSES or program(window).removesuffix(".exe") in _TERMINALS


class _Focus(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        *((name, wintypes.HWND) for name in ("active", "focus", "capture", "menu", "moving", "caret")),
        ("rect", wintypes.RECT),
    ]


def focus(window: int) -> int:
    """Return the field of a window that takes the keys, or 0 when Windows does not know it."""
    if not WINDOWS or not window:
        return 0
    thread = ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(window), None)
    info = _Focus(size=ctypes.sizeof(_Focus))
    return (info.focus or 0) if ctypes.windll.user32.GetGUIThreadInfo(thread, ctypes.byref(info)) else 0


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


def bring(window: int) -> bool:
    """Ask Windows to bring a window to the front, without waiting. Returns False when it is closed."""
    if not WINDOWS or not ctypes.windll.user32.IsWindow(wintypes.HWND(window)):
        return False
    _touch()
    ctypes.windll.user32.SetForegroundWindow(wintypes.HWND(window))
    return True


def _touch() -> None:
    """Move the mouse by nothing: Windows gives the front only to the program that had the last input."""
    event = (_Input * 1)()  # The type 0 is the mouse.
    ctypes.windll.user32.SendInput(1, event, ctypes.sizeof(_Input))


def caret(window: int) -> tuple[int, int, int] | None:
    """Return the left, the top and the bottom of the text cursor in pixels of the screen, when Windows knows them."""
    if not WINDOWS or not window:
        return None
    thread = ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(window), None)
    info = _Focus(size=ctypes.sizeof(_Focus))
    if not ctypes.windll.user32.GetGUIThreadInfo(thread, ctypes.byref(info)) or not info.caret:
        return None
    top, bottom = wintypes.POINT(info.rect.left, info.rect.top), wintypes.POINT(info.rect.left, info.rect.bottom)
    for point in (top, bottom):
        ctypes.windll.user32.ClientToScreen(wintypes.HWND(info.caret), ctypes.byref(point))
    return (top.x, top.y, bottom.y) if bottom.y > top.y else None


def keys_are_free() -> bool:
    """Whether no key like Ctrl is held: it would turn our keys into another shortcut."""
    return not WINDOWS or not any(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000 for vk in _MODIFIERS)


def free_keys() -> None:
    """Let the programs believe that the keys like Ctrl are up."""
    _press(*((vk, _KEY_UP) for vk in _MODIFIERS))


def _wait_for_free_keys() -> None:
    for _ in range(100):
        if keys_are_free():
            return
        time.sleep(0.01)
    free_keys()


def clipboard_number() -> int:
    """Return a number that changes with every new content of the clipboard."""
    return ctypes.windll.user32.GetClipboardSequenceNumber() if WINDOWS else 0


def press_copy() -> bool:
    """Press Ctrl+C. The keys like Ctrl must be free."""
    return WINDOWS and _press((_VK_CONTROL, 0), (_VK_C, 0), (_VK_C, _KEY_UP), (_VK_CONTROL, _KEY_UP))


def select_back(count: int) -> None:
    """Select so many characters before the cursor. The keys like Ctrl must be free."""
    if not WINDOWS:
        return
    for start in range(0, count, 100):
        steps = [(_VK_LEFT, _EXTENDED), (_VK_LEFT, _EXTENDED | _KEY_UP)] * min(100, count - start)
        _press((_VK_SHIFT, 0), *steps, (_VK_SHIFT, _KEY_UP))


def clipboard_answers() -> bool:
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
    return QGuiApplication.clipboard().text() if clipboard_answers() else ""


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


class _Loan:
    """What the clipboard held before we needed it."""

    def __init__(self, saved: QMimeData, text: str):
        self.saved, self.text = saved, text


_loan: _Loan | None = None  # Until it is given back.


def borrow() -> QMimeData:
    """Return a copy of what the person has in the clipboard, also a moment after `insert` when our text is there."""
    global _loan
    saved = _loan.saved if lent() else backup(QGuiApplication.clipboard().mimeData())
    _loan = None
    return saved


def lent() -> bool:
    """Whether the clipboard still holds our text and not that of the person."""
    clipboard = QGuiApplication.clipboard()
    return _loan is not None and clipboard.ownsClipboard() and clipboard.text() == _loan.text


def give_back(saved: QMimeData) -> None:
    """Put the content of the person into the clipboard again."""
    if saved.formats():
        QGuiApplication.clipboard().setMimeData(saved)
    else:
        QGuiApplication.clipboard().clear()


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


def insert(
    text: str, with_shift: bool = False, give_back: bool = True, html: str = "", saved: QMimeData | None = None
) -> bool:
    """Paste text where the cursor is with Ctrl+V or Ctrl+Shift+V, and give the clipboard back afterwards.

    `saved` is what the clipboard held before something of ours was put there.
    """
    global _loan
    if not WINDOWS:
        return False
    clipboard = QGuiApplication.clipboard()
    answers = clipboard_answers()
    if not answers:
        log.warning("The program that owns the clipboard does not answer")
        if "\n" not in text:  # A typed Enter would send a message in a chat.
            _wait_for_free_keys()
            return _type_keys(text)
    loan = None
    if give_back and (answers or saved):
        loan = _Loan(saved or borrow(), text)
    data = rich(text, html)
    for name in _PRIVATE:
        data.setData(f'application/x-qt-windows-mime;value="{name}"', QByteArray(b"\0\0\0\0"))
    clipboard.setMimeData(data)
    _loan = loan
    _wait_for_free_keys()
    keys = [_VK_CONTROL, _VK_SHIFT, _VK_V] if with_shift else [_VK_CONTROL, _VK_V]
    sent = _press(*((vk, 0) for vk in keys), *((vk, _KEY_UP) for vk in reversed(keys)))
    if sent and loan:  # Slow programs read the clipboard a moment after Ctrl+V.
        QTimer.singleShot(800, lambda: _return(loan))
    return sent


def _return(loan: _Loan) -> None:
    global _loan
    if _loan is not loan:  # Somebody else has borrowed the clipboard meanwhile and gives everything back.
        return
    ours, _loan = lent(), None
    if ours:  # Something newer in the clipboard stays.
        give_back(loan.saved)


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
