"""Use the installed program the way a person does and report what really happened.

Runs on a Windows desktop. Usage: windows_test.py <SpeechPad.exe> <step>
Steps: first-start, offline-start, dictation, window, modes, features, wake, smart, smart-card, selected, menu, texts, tray, measure, autostart, power-failure,
update, setup-says <text> (with a setup as the program)
"""

import base64
import contextlib
import ctypes
import http.server
import io
import json
import os
import re
import sqlite3
import struct
import subprocess
import sys
import threading
import time
import tkinter
from pathlib import Path

import psutil
from PIL import ImageGrab
from pywinauto import Desktop, mouse

EXE = Path(sys.argv[1])
TRAY = EXE.with_name("speechpad-tray.exe")
DATA = Path(os.environ["LOCALAPPDATA"]) / "SpeechPad"
VK = {"ctrl": 0x11, "alt": 0x12, "space": 0x20, "esc": 0x1B, "r": 0x52, "p": 0x50, "f": 0x46, "up": 0x26, "enter": 0x0D}
VK |= {"down": 0x28, "left": 0x25, "m": 0x4D, "y": 0x59}
VK |= {"c": 0x43, "g": 0x47, "j": 0x4A, "k": 0x4B}
USER = ctypes.windll.user32
SMART_SECONDS = 25  # How long the dictations for the formatting are.
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def say(text: str) -> None:
    """Show a line in the log at once."""
    print(text, flush=True)


def check(name: str, good: bool, note: object = "") -> None:
    """Report one fact and stop on a failure."""
    say(f"{'PASS' if good else 'FAIL'}  {name}  {note}")
    if not good:
        picture("failure")
        log = DATA / "speechpad.log"
        say(log.read_text(encoding="utf-8")[-6000:] if log.exists() else "no log")
        raise SystemExit(1)


def picture(name: str) -> None:
    """Put a small screenshot into the log."""
    try:
        buffer = io.BytesIO()
        ImageGrab.grab().convert("RGB").save(buffer, "JPEG", quality=60)
        say(f"PICTURE {name} {base64.b64encode(buffer.getvalue()).decode()}")
    except OSError as error:
        say(f"no screenshot: {error}")


def wait(condition, seconds: float, pause: float = 0.05):
    """Wait for a true value and return it."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if value := condition():
                return value
        except Exception:  # Windows that are just being created or closed.
            pass
        time.sleep(pause)
    return None


def start(**environment) -> subprocess.Popen:
    """Start the program."""
    return subprocess.Popen([str(EXE)], env={**os.environ, **environment})


def window(title: str = "SpeechPad", seconds: float = 40):
    """Find a window of the program."""
    found = wait(
        lambda: next(
            (w for w in Desktop(backend="win32").windows(visible_only=True) if w.window_text() == title), None
        ),
        seconds,
    )
    check(f"window «{title}» is open", found is not None)
    return Desktop(backend="uia").window(handle=found.handle)


def click(parent, text: str, kind: str = "Button") -> None:
    """Press a button by its text. The entries of the side bar are of the kind `CheckBox`."""
    end = "$" if kind == "CheckBox" else ""  # «ИИ» is also the beginning of another title.
    item = parent.child_window(title_re=rf"\s*{re.escape(text)}\s*{end}", control_type=kind)
    item.wait("exists enabled visible", timeout=30)
    if kind == "Button":
        item.invoke()
    else:
        item.toggle()


def click_shown(parent, text: str) -> None:
    """Press the first visible button with a text: other pages may have the same one."""

    def pressed() -> bool:
        for item in parent.descendants(control_type="Button"):
            if item.window_text().strip() == text and item.is_visible() and item.is_enabled():
                item.invoke()
                return True
        return False

    check(f"the button «{text}»", wait(pressed, 30, 0.3) is not None)


def hotkey(key: str = "space") -> None:
    """Press Ctrl+Alt and a key like a keyboard."""
    press("ctrl", "alt", key)
    release(key, "alt", "ctrl")


def press(*keys: str) -> None:
    """Hold keys down."""
    for key in keys:
        USER.keybd_event(VK[key], 0, 0, 0)


def release(*keys: str) -> None:
    """Let keys go."""
    for key in keys:
        USER.keybd_event(VK[key], 0, 2, 0)


def settings(**values) -> None:
    """Change the settings file while the program is closed."""
    path = DATA / "settings.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    path.parent.mkdir(exist_ok=True)
    new = {name: value for name, value in {**old, **values}.items() if value is not None}  # None: as it was at first.
    path.write_text(json.dumps(new), encoding="utf-8")


def open_clipboard() -> None:
    """Open the clipboard. Windows, its history and SpeechPad hold it for some milliseconds after every change."""
    import win32clipboard

    if not wait(lambda: win32clipboard.OpenClipboard() is None, 2, 0.01):
        raise RuntimeError("Another program keeps the clipboard open")


def says(parent, text: str) -> bool:
    """Whether a window shows a text that contains `text`."""
    return any(text in (t.window_text() or "") for t in parent.descendants(control_type="Text"))


def centered(title: str) -> None:
    """Check that a panel is in the middle of the lower edge of the screen."""
    panel = wait(
        lambda: next(
            (w for w in Desktop(backend="win32").windows(visible_only=True) if w.window_text() == title), None
        ),
        5,
        0.02,
    )
    check(f"«{title}» is shown", panel is not None)
    place, width, height = panel.rectangle(), USER.GetSystemMetrics(0), USER.GetSystemMetrics(1)
    middle = abs((place.left + place.right) / 2 - width / 2) <= 2
    check(f"«{title}» is in the middle below", middle and place.top > height * 0.7 and place.bottom < height, place)


class Target:
    """Another program with a text field."""

    def __init__(self):
        self.root = tkinter.Tk()
        self.root.title("Target")
        self.root.geometry("620x300+40+40")
        self.root.attributes("-topmost", True)
        self.field = tkinter.Text(self.root)
        self.field.pack()
        self.with_shift = 0  # How often Ctrl+Shift+V was pressed: a terminal pastes with it.
        self.field.bind("<Control-V>", self._paste)

    def _paste(self, _event) -> str:
        self.with_shift += 1
        self.field.event_generate("<<Paste>>")
        return "break"

    def focus(self) -> None:
        """Put the cursor into the field."""
        self.root.focus_force()
        self.field.focus_set()
        self.until(lambda: False, 0.5)

    def click(self) -> None:
        """Click into the field. Windows lets a click bring a window to the front when `focus` may not."""
        self.root.update()
        x = self.field.winfo_rootx() + self.field.winfo_width() // 2
        y = self.field.winfo_rooty() + self.field.winfo_height() // 2
        USER.SetCursorPos(x, y)
        USER.mouse_event(2, 0, 0, 0, 0)  # The left button goes down and up.
        USER.mouse_event(4, 0, 0, 0, 0)
        self.focus()

    def text(self) -> str:
        """Return what was typed."""
        return self.field.get("1.0", "end-1c")

    def held(self) -> str:
        """Return the text in the clipboard, or nothing while it changes."""
        try:
            return self.root.clipboard_get()
        except tkinter.TclError:
            return ""

    def until(self, condition, seconds: float = 60) -> float:
        """Keep the window alive until something happens; -1 means it did not."""
        began = time.monotonic()
        while time.monotonic() - began < seconds:
            self.root.update()
            if condition():
                return time.monotonic() - began
            time.sleep(0.01)
        return -1.0


def engines() -> list[psutil.Process]:
    """Return the engine processes."""
    everything = [p for p in psutil.process_iter(["name"]) if p.info["name"] == EXE.name]
    ids = {p.pid for p in everything}
    return [p for p in everything if p.ppid() in ids]


def stop_all() -> None:
    """Close what this test started."""
    for process in psutil.process_iter(["name", "exe"]):
        if process.info["name"] in (EXE.name, TRAY.name):
            process.kill()
    time.sleep(1)


def first_start() -> None:
    """No model yet: the wizard downloads it."""
    began = time.monotonic()
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    wizard = window("SpeechPad — первый запуск")
    say(f"start of the program: {time.monotonic() - began:.1f} s")
    picture("wizard")
    click(wizard, "Пропустить")  # The microphone can be tried before any model is there.
    for _ in range(2):
        time.sleep(0.4)
        click(wizard, "Далее  →")
    time.sleep(0.4)
    click(wizard, "●  Начать тестовую запись")
    check("the test recording starts without a model", wait(lambda: says(wizard, "Говорите"), 5) is not None)
    picture("wizard-test")
    click(wizard, "Остановить")
    check("the microphone test answers without a model", wait(lambda: says(wizard, "Микрофон работает"), 5) is not None)
    for _ in range(3):
        click(wizard, "Назад")
        time.sleep(0.4)
    began = time.monotonic()
    click(wizard, "Загрузить: Модель для процессора")
    time.sleep(6)
    picture("download")
    done = wait(lambda: (DATA / "models/base.ok").exists(), 900, 1)
    check("the program downloaded the model itself", bool(done), f"{time.monotonic() - began:.0f} s")
    for _ in range(3):
        click(wizard, "Далее  →")
        time.sleep(0.5)
    try_recording(wizard, "Internet")
    picture("wizard-end")
    click(wizard, "Готово")
    main = window()
    saved = json.loads((DATA / "settings.json").read_text(encoding="utf-8"))
    weak = psutil.virtual_memory().total < 4.5 * 2**30, psutil.cpu_count(logical=False) <= 2
    check("the first settings suit this computer", saved["preview"] is not any(weak), f"{weak} {saved['preview']}")
    time.sleep(3)
    main.close()
    time.sleep(1)
    check("closing the window keeps the program in the tray", any(p.name() == EXE.name for p in psutil.process_iter()))
    stop_all()


def setup_says() -> None:
    """The setup shows a message with a text before anything is installed."""
    setup = subprocess.Popen([str(EXE)])

    def shown() -> bool:
        ids = {p.pid for p in psutil.Process(setup.pid).children(recursive=True)} | {setup.pid}
        windows = [w for w in Desktop(backend="uia").windows() if w.process_id() in ids]
        return any(sys.argv[3] in (t.window_text() or "") for w in windows for t in (w, *w.descendants()))

    check(f"the setup says «{sys.argv[3]}»", wait(shown, 60, 0.5) is not None)
    picture("setup-message")
    for process in (*psutil.Process(setup.pid).children(recursive=True), setup):
        process.kill()


def try_recording(wizard, answer: str) -> None:
    """Record on the last page of the wizard and wait for a text."""
    click(wizard, "●  Начать тестовую запись")
    time.sleep(0.5)
    click(wizard, "Остановить")
    check(f"the wizard answers «{answer}»", wait(lambda: says(wizard, answer), 60) is not None)


def offline_start() -> None:
    """The setup brought a model: the first start needs no internet."""
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    wizard = window("SpeechPad — первый запуск")
    check(
        "the wizard says that the model is there", wait(lambda: says(wizard, "Модель уже установлена"), 5) is not None
    )
    picture("wizard-offline")
    for _ in range(3):
        click(wizard, "Далее  →")
        time.sleep(0.5)
    # This computer has no video card, so the model for one can only explain that.
    try_recording(wizard, "Internet" if (DATA / "models/base.ok").exists() else "Видеокарта NVIDIA не найдена")
    picture("wizard-offline-end")
    click(wizard, "Готово")
    window()
    stop_all()


def dictation() -> None:
    """Without internet: hotkey, text into another program, undo, memory."""
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    main = window()
    time.sleep(2)
    main.close()
    centered("SpeechPad: сообщение")
    target = Target()
    root, field, until, text = target.root, target.field, target.until, target.text
    root.clipboard_clear()
    root.clipboard_append("old clipboard")
    root.update()
    root.focus_force()
    field.focus_set()
    until(lambda: False, 1)
    hotkey()
    until(lambda: False, 0.7)
    centered("SpeechPad: запись")
    picture("recording")
    hotkey()
    took = until(text)
    check("first dictation went into the other program", took > 0, f"{took:.2f} s with loading: {text()!r}")
    first = text()
    check("the text is right", "Internet o'zida" in first)
    until(lambda: False, 1.5)
    check("the clipboard was given back", root.clipboard_get() == "old clipboard")
    hotkey()
    until(lambda: False, 0.3)
    hotkey()
    took = until(lambda: len(text()) > len(first))
    check("second dictation", text() == first * 2, f"{took:.2f} s")
    picture("dictated")
    engine = engines()
    check("one engine process", len(engine) == 1)
    parent = engine[0].parent()
    for name, process in (("program", parent), ("engine", engine[0])):
        memory = process.memory_info()
        own = memory.rss - mapped(process)
        check(f"{name} keeps little for itself", own < 450 * 2**20, f"{own / 2**20:.0f} MiB")
        say(f"memory of {name}: {memory.rss / 2**20:.0f} MiB, private {memory.private / 2**20:.0f} MiB")
    for process in (parent, engine[0]):
        process.cpu_percent()
    until(lambda: False, 20)
    load = [p.cpu_percent() for p in (parent, engine[0])]
    check("idle in the tray takes no CPU", sum(load) < 2, f"{load} % of one core")
    subprocess.Popen([str(EXE)])  # A second start shows the first window.
    main = window()
    until(lambda: False, 1)
    click(main, "Отменить последнее")
    until(lambda: len(text()) == len(first), 10)
    check("undo removed the last text only", text() == first, repr(text()))
    click(main, "Настройки")
    until(lambda: False, 0.5)
    click(main, "Модели и память", "CheckBox")
    until(lambda: False, 1.5)
    picture("models")
    click(main, "Освободить память сейчас")
    check("free memory ends the engine", wait(lambda: not engines(), 10) is not None)
    before = text()
    root.focus_force()
    field.focus_set()
    until(lambda: False, 0.5)
    hotkey()
    until(lambda: False, 0.5)
    hotkey()
    until(lambda: engines(), 10)
    engines()[0].kill()  # A crash while the request is waiting.
    took = until(lambda: len(text()) > len(before), 60)
    check("the request survived a crash of the engine", took > 0, f"{took:.1f} s")
    recordings = lambda: list((DATA / "audio").glob("*.ogg"))  # noqa: E731
    say(f"recordings right after the text: {len(recordings())}")
    wait(lambda: len(recordings()) >= 3, 5)  # They are written after the text was sent.
    check("recordings are saved", len(recordings()) == 3, [p.stat().st_size for p in recordings()])
    click(main, "История", "CheckBox")
    until(lambda: False, 1)
    picture("history")
    click(main, "Очистить историю")
    question = window("Очистить историю?", 10)
    picture("clear")
    click(question, "Удалить всё")
    check("one button deletes all recordings", wait(lambda: not recordings(), 5) is not None)
    check("and all texts", wait(lambda: says(main, "Записей нет"), 5) is not None)
    root.destroy()
    stop_all()


# Like Word, Excel and browsers, it promises the text and gives it only when somebody asks: then it hangs.
HUNG = """
import ctypes, time
from ctypes import wintypes
user = ctypes.windll.user32
user.CreateWindowExW.restype = wintypes.HWND
user.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
window = wintypes.HWND(user.CreateWindowExW(0, "STATIC", "frozen", 0, 0, 0, 0, 0, None, None, None, None))
assert user.OpenClipboard(window) and user.EmptyClipboard()
user.SetClipboardData(13, None)
user.CloseClipboard()
print("ready", flush=True)
time.sleep(45)
"""


def hung(pid: int) -> bool:
    """Whether Windows says «not responding» about a window of the program: it took no input for five seconds."""
    user, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    def visit(handle, _):
        owner = ctypes.c_ulong()
        user.GetWindowThreadProcessId(ctypes.c_void_p(handle), ctypes.byref(owner))
        if owner.value == pid and user.IsHungAppWindow(ctypes.c_void_p(handle)):
            found.append(handle)
        return 1

    user.EnumWindows(visit, None)
    return bool(found)


def soak() -> None:
    """Many dictations in a row with different things in the clipboard: nothing may freeze, grow or end."""
    import win32clipboard

    count = int(os.environ.get("SOAK", "60"))
    settings(
        wizard_done=True,
        check_updates=False,
        model=os.environ.get("SOAK_MODEL", "base"),
        load="start",
        ui_language="ru",
        profiles=[],
    )
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    main = window()
    wait(engines, 20)
    time.sleep(8)
    if limit := int(os.environ.get("SOAK_LIMIT_MIB", "0")):  # As if other programs needed the memory.
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = ctypes.c_void_p(kernel.OpenProcess(0x500, False, engines()[0].pid))
        sizes = ctypes.c_size_t(2**20), ctypes.c_size_t(limit * 2**20)
        check("the memory is limited", kernel.SetProcessWorkingSetSizeEx(handle, *sizes, 4), f"{limit} MiB")
    target = Target()
    program = engines()[0].parent()
    user, begin, frozen, missed = ctypes.windll.user32, None, 0, 0

    def state() -> dict:
        handle = ctypes.windll.kernel32.OpenProcess(0x400, False, program.pid)
        gui = [user.GetGuiResources(ctypes.c_void_p(handle), kind) for kind in (0, 1)]
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(handle))
        private = [round(p.memory_info().private / 2**20) for p in (program, *engines())]
        return {"private_mib": private, "handles": program.num_handles(), "threads": program.num_threads(), "gui": gui}

    for number in range(count):
        if number == 5:
            begin = state()
        open_clipboard()
        win32clipboard.EmptyClipboard()
        if number % 3 == 0:
            win32clipboard.SetClipboardText("text " * 20_000)
        elif number % 3 == 1:  # A picture of the whole screen.
            head = struct.pack("<IiiHHIIiiII", 40, 1920, 1080, 1, 32, 0, 0, 0, 0, 0, 0)
            win32clipboard.SetClipboardData(8, head + bytes(1920 * 1080 * 4))
        win32clipboard.CloseClipboard()
        if number % 10 == 9:
            main.close()
        elif number % 10 == 0 and number:
            subprocess.Popen([str(EXE)])
        target.click()
        before = target.text()
        hotkey()
        target.until(lambda: False, 0.4)
        hotkey()
        missed += target.until(lambda before=before: len(target.text()) > len(before), 20) <= 0
        frozen += hung(program.pid)
        target.until(lambda: False, 1)
    say(f"MEASURE soak dictations={count} frozen={frozen} missed={missed} begin={begin} end={state()}")
    check("the program is alive after many dictations", program.is_running() and not frozen and not missed)
    target.root.destroy()
    stop_all()
    settings(load="first")


def hung_clipboard() -> None:
    """Another program owns the clipboard and does not answer: the text must come and the window must stay alive."""
    settings(wizard_done=True, check_updates=False, model="base", load="start", ui_language="ru", profiles=[])
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    window().close()
    wait(engines, 20)
    time.sleep(6)
    pid = engines()[0].parent().pid
    target = Target()
    target.click()
    other = subprocess.Popen([sys.executable, "-c", HUNG], stdout=subprocess.PIPE, text=True)
    other.stdout.readline()
    time.sleep(6)  # Windows calls a program hung after five seconds.
    target.click()
    hotkey()
    target.until(lambda: False, 0.7)
    hotkey()
    began, took, silent = time.monotonic(), -1.0, 0
    while time.monotonic() - began < 20:
        target.until(lambda: False, 0.1)
        if took < 0 and target.text():
            took = time.monotonic() - began
        silent += hung(pid)
    say(f"MEASURE hung_window: Windows called the program frozen in {silent} checks")
    check("the window answers all the time", not silent)
    say(f"MEASURE hung_clipboard_s={took:.1f}")
    check("a frozen program does not freeze ours", 0 < took < 15, f"{took:.1f} s: {target.text()[:100]!r}")
    other.kill()
    target.root.destroy()
    stop_all()
    settings(check_updates=True, load="first")


def lite() -> None:
    """The light model without internet: a text into another program, the speed and the memory."""
    settings(wizard_done=True, check_updates=False, model="lite", load="first", ui_language="ru")
    for little in (True, False):  # Where memory is left the weights are rearranged in it: that is faster.
        start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"], **({"SPEECHPAD_LITTLE_MEMORY": "1"} if little else {}))
        window().close()
        target = Target()
        target.click()
        times = []
        for _ in range(4):
            before = target.text()
            hotkey()
            target.until(lambda: False, 0.7)
            hotkey()
            times.append(target.until(lambda before=before, target=target: len(target.text()) > len(before), 90))
            target.until(lambda: False, 1.5)
        check("the light model types", min(times) > 0, [round(t, 2) for t in times])
        check("the text is right", "Internet o'zida" in target.text(), target.text()[:200])
        process = engines()[0]
        memory = process.memory_info()
        rss, private, own = (round(n / 2**20) for n in (memory.rss, memory.private, memory.rss - mapped(process)))
        say(f"MEASURE lite {little=} rss_mib={rss} private_mib={private} own_mib={own}")
        check(
            "the weights stay in the mapped file" if little else "the memory has a limit",
            own < (500 if little else 1000),
        )
        target.root.destroy()
        stop_all()
    log = (DATA / "speechpad.log").read_text("utf-8")
    check("the window never froze", "did not answer" not in log)
    settings(model="base", check_updates=True)


def frame() -> None:
    """Our own title bar must behave like the one of Windows."""
    from ctypes import wintypes

    start()
    main = window()
    time.sleep(1.5)
    handle = wintypes.HWND(main.handle)

    def inside() -> tuple[int, int, int, int]:
        area, origin = wintypes.RECT(), wintypes.POINT(0, 0)
        USER.GetClientRect(handle, ctypes.byref(area))
        USER.ClientToScreen(handle, ctypes.byref(origin))
        return origin.x, origin.y, origin.x + area.right, origin.y + area.bottom

    def kind(x: int, y: int) -> int:
        return USER.SendMessageW(handle, 0x0084, 0, ctypes.c_ssize_t((y & 0xFFFF) << 16 | x & 0xFFFF))

    normal = inside()
    whole = main.rectangle()
    check("the old title bar is gone", normal == (whole.left, whole.top, whole.right, whole.bottom), (normal, whole))
    left, top, right, bottom = normal
    kinds = [kind(*p) for p in ((left + 300, top + 20), (left + 1, bottom - 200), (right - 20, top + 20),
                                (right - 1, bottom - 1), (left + 400, top + 300))]  # fmt: skip
    check("title, edge, button, corner and contents are told apart", kinds == [2, 10, 1, 17, 1], kinds)
    picture("window")
    mouse.press(coords=(left + 300, top + 20))
    for step in range(1, 11):
        mouse.move(coords=(left + 300 + step * 4, top + 20 + step * 3))
        time.sleep(0.02)
    mouse.release(coords=(left + 340, top + 50))
    time.sleep(0.5)
    moved = inside()
    check("the title drags the window", moved[0] > left + 20 and moved[1] > top + 15, (normal, moved))
    check("dragging keeps the size", (moved[2] - moved[0], moved[3] - moved[1]) == (right - left, bottom - top))
    click(main, "Развернуть")
    time.sleep(1)
    work = wintypes.RECT()
    USER.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)
    picture("maximized")
    screen = (work.left, work.top, work.right, work.bottom)
    check(
        "maximised fills the screen above the taskbar", USER.IsZoomed(handle) and inside() == screen, (inside(), screen)
    )
    click(main, "Восстановить")
    time.sleep(1)
    check("and comes back to its size", not USER.IsZoomed(handle) and inside() == moved, (inside(), moved))
    mouse.double_click(coords=(moved[0] + 300, moved[1] + 20))
    check("a double click on the title maximises", wait(lambda: USER.IsZoomed(handle), 5) is not None)
    time.sleep(0.5)
    click(main, "Восстановить")
    time.sleep(0.5)
    click(main, "Свернуть")
    check("minimise", wait(lambda: USER.IsIconic(handle), 5) is not None)
    subprocess.Popen([str(EXE)])
    check("the second start brings it back", wait(lambda: not USER.IsIconic(handle), 10) is not None)
    time.sleep(0.5)
    check("with the same size", inside() == moved, (inside(), moved))
    click(main, "Настройки")
    names = ("Диктовка", "Горячие клавиши", "Меню", "Языки и текст", "Команды и словарь", "Профили программ", "Микрофон и звук",
             "Модели и память", "ИИ", "Хранение данных", "О программе", "Вид и запуск")  # fmt: skip
    for name in names:
        click(main, name, "CheckBox")
        title = {"ИИ": "Умное форматирование"}.get(name, name)  # This page begins with its part without internet.
        check(f"the page «{name}» opens", wait(lambda title=title: says(main, title), 5) is not None)
    click(main, "ИИ", "CheckBox")
    click(main, "ИИ · через интернет", "CheckBox")
    check("and its other part", wait(lambda: says(main, "Подключений пока нет"), 5) is not None)
    picture("ai-settings")
    click(main, "Вид и запуск", "CheckBox")
    picture("settings")
    click(main, "Закрыть")
    check("close", wait(lambda: not USER.IsWindowVisible(handle), 5) is not None)
    stop_all()
    settings(close_to_tray=False)
    program = start()
    main = window()
    time.sleep(1)
    click(main, "Закрыть")
    code = wait(lambda: program.poll() is not None and str(program.returncode), 15)
    check("without the tray the button ends the program cleanly", code == "0", code)
    settings(close_to_tray=True)


def modes() -> None:
    """Esc cancels; a held key records until it is let go."""
    target = Target()
    texts = lambda: len(list((DATA / "audio").glob("*.ogg")))  # noqa: E731
    kept = texts()  # Of the tests before.
    settings(preview=True)  # A computer with two cores, like this one, starts without it.
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    main = window()
    time.sleep(1.5)
    main.close()
    target.focus()
    hotkey()
    target.until(lambda: False, 0.7)
    press("esc")
    release("esc")
    centered("SpeechPad: сообщение")
    picture("cancelled")
    target.until(lambda: False, 8)
    check("Esc cancels the recording", not target.text() and texts() == kept, repr(target.text()))
    hotkey()
    target.until(lambda: False, 0.4)
    hotkey()
    check("the next dictation works", target.until(target.text) > 0, repr(target.text()))
    first = target.text()
    stop_all()

    settings(hotkey_mode="hold")
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    main = window()
    time.sleep(1.5)
    main.close()
    target.focus()
    press("ctrl", "alt", "space")
    shown = lambda: any(  # noqa: E731
        "internet" in (t.window_text() or "").lower()
        for w in Desktop(backend="win32").windows(visible_only=True)
        if w.window_text() == "SpeechPad: запись"
        for t in Desktop(backend="uia").window(handle=w.handle).descendants(control_type="Text")
    )
    began = time.monotonic()
    seen = wait(shown, 25, 0.2)
    check("the text is on the screen during the recording", seen is not None, f"{time.monotonic() - began:.1f} s")
    picture("preview")
    target.until(lambda: False, 4)
    check("nothing is typed while the key is held", target.text() == first)
    release("space", "alt", "ctrl")
    check("letting go types the text", target.until(lambda: len(target.text()) > len(first)) > 0, repr(target.text()))
    target.until(lambda: False, 1)
    before = target.text()
    press("ctrl", "alt", "space")
    target.until(lambda: False, 0.5)
    press("esc")
    release("esc", "space", "alt", "ctrl")
    target.until(lambda: False, 5)
    check("Esc cancels a held recording too", target.text() == before, repr(target.text()))
    stop_all()

    phrase = " ".join(first.split())  # The only sentence of the test microphone becomes the phrase of a snippet.
    address = "Toshkent sh., Chilonzor tumani, 12-uy\nФрагмент әө"
    settings(hotkey_mode="toggle", snippets=[{"phrase": phrase, "text": address}])
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    main = window()
    time.sleep(1.5)
    main.close()
    target.focus()
    hotkey()
    target.until(lambda: False, 0.5)
    hotkey()
    target.until(lambda: len(target.text()) > len(before))
    check("a snippet types the saved text", target.text() == before + address + " ", repr(target.text()))
    settings(snippets=[])
    target.root.destroy()
    stop_all()


def features() -> None:
    """Another language of the interface, a profile for a program, more hotkeys, quiet sound."""
    target = Target()
    profile = {"language": "", "output": "", "alphabet": "cyrillic", "paste": "ctrl_shift_v"}
    settings(
        ui_language="uz", hotkey_mode="toggle", hotkey2="Ctrl+Alt+R", hotkey2_output="raw", duck_audio=True,
        hotkey_paste="Ctrl+Alt+P", profiles=[{"exe": Path(sys.executable).name.lower(), **profile}],
    )  # fmt: skip
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    main = window()
    click(main, "Sozlamalar")
    for name in ("Dastur profillari", "Tezkor tugmalar"):
        click(main, name, "CheckBox")
        check(f"the interface is Uzbek: «{name}»", wait(lambda name=name: says(main, name), 5) is not None)
    picture("uzbek")
    main.close()
    target.focus()

    def dictate(key: str) -> str:
        before = target.text()
        hotkey(key)
        target.until(lambda: False, 0.7)
        hotkey(key)
        check(f"dictation with the key {key}", target.until(lambda: len(target.text()) > len(before)) > 0)
        target.until(lambda: False, 0.5)
        return target.text()[len(before) :]

    text = dictate("space")
    check("the profile writes Cyrillic", "Интернет" in text, repr(text))
    check("and pastes with Ctrl+Shift+V", target.with_shift == 1)
    raw = dictate("r")
    check("the second hotkey writes raw text", raw == raw.lower() and "." not in raw and "интернет" in raw, repr(raw))
    before = target.text()
    hotkey("p")
    target.until(lambda: len(target.text()) > len(before), 10)
    check("the third hotkey types the last text again", target.text() == before + raw, repr(target.text()))
    check("the note about the sound is gone", not (DATA / "volume.json").exists())
    settings(ui_language="ru", hotkey2="", hotkey2_output="", hotkey_paste="", profiles=[], duck_audio=False)
    target.root.destroy()
    stop_all()


def program_processes() -> list[psutil.Process]:
    """Return every process of the program."""
    return [p for p in psutil.process_iter(["name"]) if p.info["name"] == EXE.name]


def busy(processes: list[psutil.Process], seconds: float = 30) -> float:
    """Return the processor time the processes took while waiting, in percent of one core."""
    taken = lambda: sum(sum(p.cpu_times()[:2]) for p in processes)  # noqa: E731
    before = taken()
    time.sleep(seconds)
    return round(100 * (taken() - before) / seconds, 2)


def memory(processes: list[psutil.Process]) -> list[int]:
    """Return the working set of each process in MiB."""
    return [round(p.memory_info().rss / 2**20) for p in processes]


def mapped(process: psutil.Process) -> int:
    """Return the bytes of model files that Windows reads from the disk and can drop at any time."""
    return sum(m.rss for m in process.memory_maps(grouped=True) if "_encoder." in m.path)


def wake() -> None:
    """The wake phrase: the model is downloaded, a quiet room costs nothing, the phrase starts a dictation."""
    import wave

    import numpy as np

    sys.path.insert(0, str(Path(__file__).parents[1]))
    os.environ["SPEECHPAD_MODELS"] = str(DATA / "models")
    from speechpad import packs
    from speechpad.engine.media import decode

    packs.install(packs.WAKE)
    check("the keyword model was downloaded and checked", packs.installed(packs.WAKE))

    def sound(name: str, *parts) -> str:
        with wave.open(name, "wb") as file:
            file.setparams((1, 2, 16_000, 0, "NONE", ""))
            for part in parts:
                samples = (
                    np.zeros(int(part * 16_000))
                    if isinstance(part, float)
                    else np.concatenate(list(decode(part))) * 32767
                )
                file.writeframes(samples.astype(np.int16).tobytes())
        return str(Path(name).resolve())

    silence = sound("silence.wav", 1.0)
    # The other program gets the cursor while the room is still quiet.
    said = sound("wake.wav", 12.0, "tests/hey_speechbot.ogg", 1.0, "tests/uzbek.ogg")
    settings(wake_enabled=True, wake_word="Hey Speechbot", wake_actions=["dictation"], load="first")

    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"], SPEECHPAD_FAKE_WAKE=silence)
    window().close()
    time.sleep(8)
    processes = program_processes()
    check("a listening process runs beside the program", len(processes) == 2, len(processes))
    say(f"MEASURE wake idle_cpu_pct={busy(processes)} rss_mib={memory(processes)}")
    stop_all()

    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"], SPEECHPAD_FAKE_WAKE=said)
    window().close()
    target = Target()
    target.click()
    took = target.until(target.text, 90)
    check("the wake phrase started a dictation that was typed", took > 0, repr(target.text()))
    check("and it ended by itself", "internet" in target.text().lower())
    settings(wake_enabled=False)
    target.root.destroy()
    stop_all()


def rich_clipboard() -> str:
    """Return the HTML in the clipboard."""
    import win32clipboard

    kind = win32clipboard.RegisterClipboardFormat("HTML Format")
    open_clipboard()
    try:
        data = win32clipboard.GetClipboardData(kind) if win32clipboard.IsClipboardFormatAvailable(kind) else b""
    finally:
        win32clipboard.CloseClipboard()
    return data.decode("utf-8", "replace")


def formatters() -> list[psutil.Process]:
    """Return the processes with the formatting model."""
    return [p for p in psutil.process_iter(["name"]) if p.info["name"] == "speechpad-format.exe"]


def words(text: str) -> list[str]:
    """Return the words without marks and capitals."""
    return re.findall(r"\w+", text.lower())


def log_text() -> str:
    """Return the log of the program."""
    return (DATA / "speechpad.log").read_text("utf-8")


def smart() -> None:
    """The offline formatting with the real model: the key, Esc, a crash, the clipboard, the small program."""
    target = Target()
    long = os.environ["TEST_LONG_WAV"]
    common = {"wizard_done": True, "check_updates": False, "wake_enabled": False, "load": "first", "ui_language": "ru"}
    settings(
        **common, hotkey_mode="toggle", smart_hotkey="Ctrl+Alt+F", smart_device="cpu",
        smart_always=False, unload_minutes=15, restore_clipboard=True, escape_cancels=True,
    )  # fmt: skip
    start(SPEECHPAD_FAKE_MIC=long)
    main = window()
    click(main, "Настройки")
    click(main, "ИИ", "CheckBox")
    check("the page of the settings", wait(lambda: says(main, "Модель форматирования"), 10) is not None)
    time.sleep(1)
    picture("smart-settings")
    main.close()

    def started() -> int:
        return log_text().count("Formatting started")

    def speak(key: str) -> None:
        """Dictate. The sound of the test lasts longer than the recording."""
        speak.before, speak.count = target.text(), started()
        target.click()
        target.field.mark_set("insert", "end")  # The click lands in the middle of what is there already.
        hotkey(key)
        target.until(lambda: False, SMART_SECONDS)
        hotkey(key)

    def formatting() -> bool:
        return target.until(lambda: started() > speak.count, 40) >= 0

    def typed(name: str, seconds: float = 150) -> str:
        took = target.until(lambda: len(target.text()) > len(speak.before), seconds)
        target.until(lambda: False, 1.5)
        text = target.text()[len(speak.before) :]
        check(name, took >= 0, f"{took:.1f} s: {text!r}")
        return text

    target.root.clipboard_clear()
    target.root.clipboard_append("old clipboard")
    speak("space")
    plain = typed("the ordinary key types the plain text")
    check("without a new line and without the model", "\n" not in plain and not formatters())
    check("it is long enough to be formatted", len(plain.split()) >= 25, len(plain.split()))

    speak("f")
    check("the panel says that it is being formatted", formatting())
    picture("smart-formatting")
    done = typed("the key for formatting types the formatted text")
    check("with the same words", words(plain) == words(done)[-len(words(plain)) :], repr(done))
    check("in paragraphs or lists and without signs", "\n" in done and "#" not in done and "**" not in done)
    check("the text was typed once", target.text() == plain + done)
    check("the clipboard is given back", target.root.clipboard_get() == "old clipboard")
    own = formatters()
    check("one process holds the model", len(own) == 1)
    use = own[0].memory_info()
    own[0].cpu_percent()
    load = busy(own, 10)
    say(f"MEASURE formatting idle_cpu_pct={load} rss_mib={use.rss / 2**20:.0f} private_mib={use.private / 2**20:.0f}")
    check("which rests when there is nothing to do", load == 0)

    speak("f")
    formatting()
    press("esc")
    release("esc")
    check("Esc types the plain text at once", typed("Esc in the middle", 5) == plain)

    speak("f")
    formatting()
    target.until(lambda: False, 1)
    for process in formatters():
        process.kill()
    check("a crash of the model types the plain text", typed("a crash in the middle", 150) == plain)
    speak("f")
    check("and the next text is formatted again", "\n" in typed("after the crash"))

    speak("f")
    formatting()
    for process in program_processes():
        process.kill()
    check("the model never stays alone", wait(lambda: not formatters(), 10) is not None)

    settings(restore_clipboard=False, smart_always=True, unload_minutes=5)
    start(SPEECHPAD_FAKE_MIC=long, SPEECHPAD_TEST_MINUTES_ARE_SECONDS="1")
    window().close()
    speak("space")
    done = typed("«always»: the ordinary key formats too")
    page = rich_clipboard()
    say(page[:1500])
    check("the clipboard has HTML", "<p>" in page or "<li>" in page)
    check("and the plain text", target.root.clipboard_get().strip() == done.strip())
    settled = lambda: trays() and not program_processes() and not formatters()  # noqa: E731
    check("everything leaves the memory", target.until(settled, 60) >= 0)
    speak("f")
    check("the key works from the small program", "\n" in typed("through the small program", 200))
    check("it was handed over by the small program", "Taken over from" in log_text())
    stop_all()
    check("nothing is left", wait(lambda: not formatters(), 10) is not None)
    settings(restore_clipboard=True, smart_always=False, smart_hotkey="", unload_minutes=15)
    target.root.destroy()


def smart_card() -> None:
    """A real Vulkan driver without a real card: it is slow, so either it finishes or the processor takes over."""
    target = Target()
    settings(smart_hotkey="Ctrl+Alt+F", smart_device="gpu", wizard_done=True, check_updates=False)
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_LONG_WAV"])
    window().close()
    target.click()
    hotkey("f")
    target.until(lambda: False, SMART_SECONDS)
    hotkey("f")
    took = target.until(target.text, 420)
    check("a text comes with the software video card", took > 0, f"{took:.1f} s: {target.text()!r}")
    log = log_text()
    check("the video card was found and tried", "llvmpipe" in log, [x for x in log.splitlines() if "ormatting" in x])
    check("and the text is formatted", "\n" in target.text())
    settings(smart_hotkey="", smart_device="auto")
    target.root.destroy()
    stop_all()


def told(text: str, seconds: float = 10) -> bool:
    """Whether the program shows a message with this text."""

    def shown() -> bool:
        panels = (w for w in Desktop(backend="uia").windows() if w.window_text() == "SpeechPad: сообщение")
        return any(says(panel, text) for panel in panels)

    return wait(shown, seconds) is not None


NOTES = (
    "yig'ilishda uchta masala ko'rildi birinchi masala maktab ta'miri bo'yicha edi unga 25 million tenge ajratildi "
    "ikkinchi masala o'quvchilar ovqati haqida bo'ldi Karimov hisobot berdi uchinchi masala sport zali qurilishi "
    "lekin bu masala hal bo'lmadi keyingi yig'ilish 14 martda soat 10 da bo'ladi hamma o'qituvchilar qatnashishi shart"
)


def selected() -> None:
    """Change the text that is selected in another program: the alphabet, the letters, the formatting."""
    target, own = Target(), "old clipboard"
    field = target.field
    keys = {"smart_selected_hotkey": "Ctrl+Alt+G", "hotkey_alphabet": "Ctrl+Alt+K", "hotkey_case": "Ctrl+Alt+J"}
    common = {"wizard_done": True, "check_updates": False, "wake_enabled": False, "load": "first", "ui_language": "ru"}
    settings(
        **common, **keys, hotkey_mode="toggle", smart_device="cpu", smart_always=False, unload_minutes=15,
        restore_clipboard=True, escape_cancels=True, uz_alphabet="old", add_space=True, profiles=[],
    )  # fmt: skip
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    window().close()

    def put(text: str, before: str = "", after: str = "", mark: bool = True) -> None:
        """Write a text into the field and select it, as with the mouse."""
        target.click()
        field.delete("1.0", "end")
        field.insert("1.0", before + text + after)
        field.tag_remove("sel", "1.0", "end")
        begin = f"1.0+{len(before)}c"
        field.mark_set("insert", f"{begin}+{len(text)}c")
        if mark:
            field.tag_add("sel", begin, f"{begin}+{len(text)}c")
        target.root.clipboard_clear()
        target.root.clipboard_append(own)
        target.until(lambda: False, 0.3)

    def back(name: str) -> None:
        took = target.until(lambda: target.held() == own, 5)
        check(f"the clipboard is given back: {name}", took >= 0, target.held()[:80])

    def quiet(name: str, seconds: float = 2) -> None:
        old = target.text()
        target.until(lambda: False, seconds)
        check(f"the text stays: {name}", target.text() == old, repr(target.text()[:80]))

    # The alphabet.
    times = []
    latin, cyrillic = "O'zbekiston yangi yo'lda", "Ўзбекистон янги йўлда"
    for old, new in ((latin, cyrillic), (cyrillic, latin), (latin, cyrillic)):
        put(old, "Boshi ", " oxiri.")
        hotkey("k")
        times.append(target.until(lambda new=new: target.text() == f"Boshi {new} oxiri.", 10))
        check(f"the alphabet: {new}", times[-1] >= 0, f"{times[-1]:.2f} s {target.text()!r}")
        back("the alphabet")
    check("the alphabet needs less than half a second", sorted(times)[1] < 0.5, times)

    # The letters: the text stays selected, so the next press goes on.
    put("o'zbekiston. ғалым келди", "Boshi ", " oxiri.")
    times = []
    sentence = "O'zbekiston. Ғалым келди"
    for new in (sentence, sentence.upper(), sentence.lower(), sentence):
        hotkey("j")
        times.append(target.until(lambda new=new: target.text() == f"Boshi {new} oxiri.", 10))
        check(f"the letters: {new}", times[-1] >= 0, f"{times[-1]:.2f} s {target.text()!r}")
        again = lambda new=new: field.tag_ranges("sel") and field.get("sel.first", "sel.last") == new  # noqa: E731
        check("the text is selected again", target.until(again, 5) >= 0)
        target.until(lambda: False, 0.2)
    check("the letters need less than half a second", sorted(times)[1] < 0.5, times)
    back("the letters")
    for _ in range(4):  # Faster than the program can answer.
        hotkey("j")
    target.until(lambda: False, 3)
    check("fast presses do no harm", target.text().lower() == "boshi o'zbekiston. ғалым келди oxiri.", target.text())
    back("fast presses")

    # Nothing is selected.
    put("Hech narsa belgilanmagan", mark=False)
    for key in "gkj":
        hotkey(key)
        target.until(lambda: False, 1.6)
        check(f"without a selection the program says so ({key})", told("Сначала выделите текст"))
        quiet("nothing was selected", 0.5)
    back("nothing was selected")
    put("ism\tyosh\tsinf\nAli\t12\t6\nVali\t13\t7")
    hotkey("g")
    target.until(lambda: False, 1)
    check("a table is not formatted", told("Это таблица"))
    quiet("a table", 0.5)

    # The formatting.
    def formatting(count: int) -> bool:
        return target.until(lambda: log_text().count("Formatting started") > count, 60) >= 0

    def begin() -> None:
        put(NOTES, "Boshi. ", " Oxiri.")
        count = log_text().count("Formatting started")
        hotkey("g")
        check("the model gets the text", formatting(count))

    begin()
    check("the panel is there", wait(lambda: window("SpeechPad: запись", 5), 6) is not None)
    picture("selected-formatting")
    check("the clipboard is free meanwhile", target.held() == own)
    old = target.text()
    took = target.until(lambda: target.text() != old, 200)
    target.until(lambda: False, 1.5)
    text = target.text()
    check("the formatting", took >= 0, f"{took:.1f} s {text!r}")
    check("the text around it stays", text.startswith("Boshi. ") and text.endswith(" Oxiri."))
    check("every word is there", words(text) == words(old), words(text))
    check("marks and lines were added", text.count(".") > 3 and "\n" in text and not text.endswith("  Oxiri."))
    back("the formatting")
    picture("selected-formatted")

    begin()
    press("esc")
    release("esc")
    target.until(lambda: False, 1)
    check("Esc stops it", told("Форматирование отменено"))
    quiet("Esc", 3)
    back("Esc")

    begin()
    field.tag_remove("sel", "1.0", "end")
    old = target.text()
    check(
        "another selection: the text goes to the clipboard",
        target.until(lambda: "\n" in target.held(), 200) >= 0,
    )
    check("with the same words", words(target.held()) == words(NOTES), target.held())
    check("and the field stays", target.text() == old and told("Окно или выделение изменилось"))

    begin()
    other = tkinter.Toplevel(target.root)
    other.title("Other")
    other.geometry("300x200+700+40")
    other.attributes("-topmost", True)
    entry = tkinter.Text(other)
    entry.pack()
    entry.insert("1.0", "Begona matn")
    entry.tag_add("sel", "1.0", "end-1c")
    other.update()
    USER.SetCursorPos(other.winfo_rootx() + 100, other.winfo_rooty() + 100)
    USER.mouse_event(2, 0, 0, 0, 0)
    USER.mouse_event(4, 0, 0, 0, 0)
    other.focus_force()
    entry.focus_set()
    entry.tag_add("sel", "1.0", "end-1c")
    old = target.text()
    came = target.until(lambda: "\n" in target.held(), 200)
    target.until(lambda: False, 1)
    check("another window: the text goes to the clipboard", came >= 0)
    check("and no window is changed", target.text() == old and entry.get("1.0", "end-1c") == "Begona matn")
    other.destroy()

    # A terminal: Ctrl+C would stop the program in it.
    note = DATA / "terminal.txt"
    note.unlink(missing_ok=True)
    code = (
        "import sys,time,pathlib;p=pathlib.Path(sys.argv[1]);p.write_text('runs')\n"
        "try: time.sleep(600)\nexcept KeyboardInterrupt: p.write_text('stopped')"
    )
    console = subprocess.Popen(["conhost.exe", sys.executable, "-c", code, str(note)])
    handle = wait(lambda: USER.FindWindowW("ConsoleWindowClass", None) if note.exists() else 0, 20)
    check("a terminal is open", bool(handle))
    Desktop(backend="win32").window(handle=handle).set_focus()
    target.until(lambda: USER.GetForegroundWindow() == handle, 5)
    check("the terminal is in front", USER.GetForegroundWindow() == handle)
    for key in "gkj":
        hotkey(key)
        target.until(lambda: False, 1.5)
        check(f"the terminal is refused ({key})", told("В терминале это не работает"))
    check("the program in the terminal goes on", note.read_text() == "runs")
    press("ctrl", "c")
    release("c", "ctrl")
    check("a real Ctrl+C would have stopped it", target.until(lambda: note.read_text() == "stopped", 10) >= 0)
    console.kill()
    note.unlink(missing_ok=True)
    stop_all()

    # The voice command. The sentence of the test sound plays its part.
    commands = json.loads((DATA / "settings.json").read_text(encoding="utf-8")).get("commands")
    settings(commands_enabled=False)
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    window().close()
    put("", mark=False)
    hotkey()
    target.until(lambda: False, 0.7)
    hotkey()
    check("a dictation", target.until(target.text) > 0)
    target.until(lambda: False, 1)
    phrase = target.text().strip()
    stop_all()
    settings(commands_enabled=True, commands=[{"phrase": phrase, "action": "format", "lang": "all"}])
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    window().close()
    put(NOTES, "Boshi. ", " Oxiri.")
    old = target.text()
    hotkey()
    target.until(lambda: False, 0.7)
    hotkey()
    took = target.until(lambda: target.text() != old, 200)
    target.until(lambda: False, 1.5)
    check("the voice command formats the selected text", took >= 0, repr(target.text()))
    check("with the same words and nothing else", words(target.text()) == words(old))
    stop_all()

    # Only the small program is there.
    log = DATA / "speechpad.log"
    log.unlink(missing_ok=True)
    settings(commands_enabled=True, commands=commands, unload_minutes=5)
    program = start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"], SPEECHPAD_TEST_MINUTES_ARE_SECONDS="1")
    window().close()
    put(latin, "Boshi ", " oxiri.")
    hotkey("k")
    check("the alphabet once more", target.until(lambda: cyrillic in target.text(), 10) >= 0)

    def alone() -> None:
        took = target.until(lambda: trays() and not program_processes(), 60)
        target.until(lambda: False, 1)
        check("only the small program is there", took >= 0)

    alone()
    check("SpeechPad ended without a crash", program.wait(10) == 0, program.returncode)
    check("the clipboard outlives it", target.held() == own)
    for key, old, new in (("k", latin, cyrillic), ("j", latin.lower(), latin)):
        put(old, "Boshi ", " oxiri.")
        hotkey(key)
        took = target.until(lambda new=new: target.text() == f"Boshi {new} oxiri.", 60)
        check(f"the key {key} works from the small program", took >= 0, f"{took:.2f} s {target.text()!r}")
        back("the small program")
        alone()
    put(NOTES, "Boshi. ", " Oxiri.")
    old = target.text()
    hotkey("g")
    took = target.until(lambda: target.text() != old, 200)
    target.until(lambda: False, 1.5)
    check(
        "the formatting works from the small program", took >= 0 and words(target.text()) == words(old), target.text()
    )
    alone()
    text = log_text()
    check("the small program handed it over", text.count("Taken over from the background program: selected") == 3)
    check("the microphone was never on", "Recording started" not in text and "Recognised" not in text)
    settings(**dict.fromkeys(keys, ""), unload_minutes=15)
    target.root.destroy()
    stop_all()


MENU_TITLE = "SpeechPad: меню"


class Menu:
    """The menu of the program above another program, used with the keyboard."""

    def __init__(self, target: Target):
        self.target = target
        self.times: list[float] = []

    @staticmethod
    def handle() -> int:
        """Return the window of the menu while it is visible, else 0."""
        found = USER.FindWindowW(None, MENU_TITLE)
        return found if found and USER.IsWindowVisible(found) else 0

    def open(self, key: str = "m", seconds: float = 10) -> None:
        """Press the hotkey and wait until the menu has the keyboard."""
        hotkey(key)
        took = self.target.until(self.handle, seconds)
        self.times.append(took)
        check("the menu opens", took >= 0, f"{took:.2f} s")
        front = self.target.until(lambda: USER.GetForegroundWindow() == self.handle(), 3)
        check("the menu has the keyboard", front >= 0)

    def type(self, *keys: str) -> None:
        """Press keys one after another."""
        for key in keys:
            press(key)
            release(key)
            self.target.until(lambda: False, 0.1)

    def search(self, text: str) -> None:
        """Write into the search and choose what is found."""
        # Reading a window needs its thread only, the target may wait meanwhile.
        field = Desktop(backend="uia").window(handle=self.handle()).child_window(control_type="Edit")
        field.set_edit_text(text)
        self.target.until(lambda: False, 0.2)
        self.type("enter")

    def says(self, text: str) -> bool:
        """Whether the menu shows a text."""
        return bool(wait(lambda: says(Desktop(backend="uia").window(handle=self.handle()), text), 4))

    def gone(self) -> None:
        """Check that it is closed and that the program below has the keyboard again."""
        good = self.target.until(lambda: not self.handle(), 5) >= 0
        front = lambda: USER.GetForegroundWindow() == int(self.target.root.wm_frame(), 16)  # noqa: E731
        check("the menu is closed and the other program is in front", good and self.target.until(front, 5) >= 0)


def menu() -> None:
    """One hotkey opens the menu above another program; its actions change, insert and dictate there."""
    target, own = Target(), "old clipboard"
    field, shown = target.field, Menu(target)
    common = {"wizard_done": True, "check_updates": False, "wake_enabled": False, "load": "first", "ui_language": "ru"}
    settings(
        **common, hotkey_menu="Ctrl+Alt+M", hotkey_actions=[{"action": "open.history", "key": "Ctrl+Alt+Y"}],
        hotkey_mode="toggle", smart_always=False, unload_minutes=15, restore_clipboard=True, escape_cancels=True,
        uz_alphabet="old", add_space=True, profiles=[], snippets=[{"phrase": "manzil", "text": "Toshkent shahri"}],
    )  # fmt: skip
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    window().close()

    def put(text: str, before: str = "", after: str = "", mark: bool = True) -> None:
        """Write a text into the field and select it."""
        target.click()
        field.delete("1.0", "end")
        field.insert("1.0", before + text + after)
        begin = f"1.0+{len(before)}c"
        field.mark_set("insert", f"{begin}+{len(text)}c")
        if mark:
            field.tag_add("sel", begin, f"{begin}+{len(text)}c")
        target.root.clipboard_clear()
        target.root.clipboard_append(own)
        target.until(lambda: False, 0.3)

    def back(name: str) -> None:
        check(f"the clipboard is given back: {name}", target.until(lambda: target.held() == own, 5) >= 0, target.held())

    latin, cyrillic = "O'zbekiston yangi yo'lda", "Ўзбекистон янги йўлда"
    for _ in range(3):
        put(latin, "Boshi ", " oxiri.")
        shown.open()
        if len(shown.times) == 1:
            check("the menu knows the selected text", shown.says("Выделено слов: 3"))
            check("the part without internet is there", shown.says("SpeechPad · без интернета"))
            check("and the other part", shown.says("ИИ · через интернет"))
            picture("menu-selected")
        back("while the menu is open")
        shown.type("enter")
        took = target.until(lambda: target.text() == f"Boshi {cyrillic} oxiri.", 10)
        check("the alphabet from the menu", took >= 0, f"{took:.2f} s {target.text()!r}")
        shown.gone()
        back("the alphabet from the menu")
    check("the menu opens in less than a second", sorted(shown.times)[1] < 1, shown.times)
    put("salom dunyo")
    shown.open()
    shown.type("down", "enter")
    check("the letters from the menu", target.until(lambda: target.text() == "Salom dunyo", 10) >= 0, target.text())
    shown.gone()

    # Nothing is selected.
    put("Boshi ", mark=False)
    shown.open()
    check("nothing is selected, and the menu says so", shown.says("Текст не выделен"))
    picture("menu-nothing-selected")
    shown.type("esc")
    shown.gone()
    check("Esc changes nothing", target.text() == "Boshi ")
    shown.open()
    shown.search("Фрагменты")
    shown.type("enter")
    took = target.until(lambda: target.text() == "Boshi Toshkent shahri ", 10)
    check("a snippet is written at the cursor", took >= 0, repr(target.text()))
    shown.gone()
    back("a snippet")
    put("", mark=False)
    shown.open()
    shown.search("Начать диктовку")
    target.until(lambda: False, 2)
    hotkey()
    check("a dictation from the menu", target.until(target.text) >= 0, repr(target.text()))
    old = target.text()
    shown.open()
    target.until(lambda: False, 1.6)
    USER.SetCursorPos(target.root.winfo_rootx() + 5, target.root.winfo_rooty() + 5)
    corner = wait(lambda: Desktop(backend="win32").window(handle=shown.handle()).rectangle(), 2)
    USER.SetCursorPos(corner.right + 20 if corner.right + 20 < USER.GetSystemMetrics(0) else corner.left - 20, 5)
    USER.mouse_event(2, 0, 0, 0, 0)
    USER.mouse_event(4, 0, 0, 0, 0)
    check("a click outside closes it", target.until(lambda: not shown.handle(), 5) >= 0)
    check("and changes nothing", target.text() == old)

    # The place changes while the menu is open.
    put(latin, "Boshi ", " oxiri.")
    shown.open()
    back("before the change")
    field.tag_remove("sel", "1.0", "end")
    shown.type("enter")
    check("another selection: the text is in the clipboard", target.until(lambda: target.held() == cyrillic, 10) >= 0)
    check("and the program says so", told("Окно или выделение изменилось"))
    check("the field stays", target.text() == f"Boshi {latin} oxiri.", target.text())

    # A terminal.
    note = DATA / "terminal.txt"
    note.unlink(missing_ok=True)
    code = (
        "import sys,time,pathlib;p=pathlib.Path(sys.argv[1]);p.write_text('runs')\n"
        "try: time.sleep(600)\nexcept KeyboardInterrupt: p.write_text('stopped')"
    )
    console = subprocess.Popen(["conhost.exe", sys.executable, "-c", code, str(note)])
    handle = wait(lambda: USER.FindWindowW("ConsoleWindowClass", None) if note.exists() else 0, 20)
    Desktop(backend="win32").window(handle=handle).set_focus()
    check("the terminal is in front", target.until(lambda: USER.GetForegroundWindow() == handle, 5) >= 0)
    shown.open()
    check("the menu knows the terminal", shown.says("Терминал"))
    shown.type("esc")
    target.until(lambda: False, 1)
    check("the program in the terminal goes on", note.read_text() == "runs")
    console.kill()
    note.unlink(missing_ok=True)

    # A hotkey of a single action, and rest.
    target.click()
    hotkey("y")
    check("the hotkey of an action opens the history", window(seconds=15) is not None)
    window().close()
    target.until(lambda: False, 5)
    # The engine may still be loaded: it waits without work.
    cost = busy(program_processes())
    check("nothing works while nobody uses the program", cost < 1.0, f"{cost} %")
    stop_all()

    _service(target, shown, put, back)

    # Only the small program is there.
    log = DATA / "speechpad.log"
    log.unlink(missing_ok=True)
    settings(unload_minutes=5)
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"], SPEECHPAD_TEST_MINUTES_ARE_SECONDS="1")
    window().close()
    took = target.until(lambda: trays() and not program_processes(), 60)
    check("only the small program is there", took >= 0)
    put(latin, "Boshi ", " oxiri.")
    shown.open(seconds=60)
    shown.type("enter")
    took = target.until(lambda: target.text() == f"Boshi {cyrillic} oxiri.", 20)
    check("the menu works from the small program", took >= 0, target.text())
    back("the small program")
    text = log_text()
    check("the small program handed it over", "Taken over from the background program: menu" in text)
    check("the microphone was never on", "Recording started" not in text)
    settings(hotkey_menu="", hotkey_actions=[], snippets=[], unload_minutes=15)
    target.root.destroy()
    stop_all()


class Service:
    """A made-up AI service on this computer. It keeps what it was asked and answers in capital letters."""

    def __init__(self):
        self.seen: list[dict] = []
        self.slow = threading.Event()  # Set: the answer does not come.
        self.pause, self.code = 0.0, 200
        service = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                service.seen.append(body)
                code = service.code
                time.sleep(service.pause)
                while service.slow.is_set():
                    time.sleep(0.1)
                text = "SALOM DUNYO" if "salom dunyo" in body["messages"][-1]["content"] else "BOSHQA"
                choice = {"message": {"content": text}, "finish_reason": "stop"}
                answer = json.dumps({"choices": [choice]}).encode()
                with contextlib.suppress(OSError):  # The program has cancelled it.
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(answer)))
                    self.end_headers()
                    self.wfile.write(answer)

            def log_message(self, *_) -> None:
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"


ANSWER_TITLE = "SpeechPad: ИИ"


def _service(target: Target, shown: Menu, put, back) -> None:
    """The other part of the menu, with a service on this computer: the answer waits until the person uses it."""
    service = Service()
    row = {"id": "fake", "name": "Sinov", "url": service.url, "model": "fake", "prompt": ""}
    settings(ai_connections=[row], ai_main="fake")
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    window().close()

    def handle() -> int:
        found = USER.FindWindowW(None, ANSWER_TITLE)
        return found if found and USER.IsWindowVisible(found) else 0

    def answer():
        """Wait for the window of the answer. It must have the keyboard."""
        check("the window of the answer", target.until(handle, 10) >= 0)
        check("it has the keyboard", target.until(lambda: USER.GetForegroundWindow() == handle(), 5) >= 0)
        return Desktop(backend="uia").window(handle=handle())

    def ready() -> bool:
        fields = answer().descendants(control_type="Edit")
        return any("SALOM DUNYO" in (f.window_text() or "") or "SALOM DUNYO" in f.get_value() for f in fields)

    def gone(name: str) -> None:
        check(f"the window is closed: {name}", target.until(lambda: not handle(), 5) >= 0)
        front = lambda: USER.GetForegroundWindow() == int(target.root.wm_frame(), 16)  # noqa: E731
        check(f"the other program is in front: {name}", target.until(front, 5) >= 0)

    put("salom dunyo", "Boshi ", " oxiri.")
    target.until(lambda: False, 1)
    check("nothing was sent before the choice", not service.seen)
    shown.open()
    check("nothing is sent while the menu is open", not service.seen)
    shown.search("Исправить ошибки")
    check("the answer is shown", bool(wait(ready, 15)))
    picture("answer")
    check("the text waits for the person", target.text() == "Boshi salom dunyo oxiri.", target.text())
    sent = json.dumps(service.seen, ensure_ascii=False)
    check("only the selected text was sent", len(service.seen) == 1 and "Boshi" not in sent and "oxiri" not in sent)
    shown.type("enter")
    took = target.until(lambda: target.text() == "Boshi SALOM DUNYO oxiri.", 10)
    check("Enter replaces the selected text", took >= 0, target.text())
    gone("the answer is used")
    back("the answer is used")

    put("salom dunyo")
    shown.open()
    shown.search("Исправить ошибки")
    check("the second answer is shown", bool(wait(ready, 15)))
    shown.type("esc")
    gone("Esc")
    check("Esc changes nothing here either", target.text() == "salom dunyo", target.text())
    back("Esc on an answer")

    service.slow.set()
    shown.open()
    shown.search("Исправить ошибки")
    check("the third request is on its way", target.until(lambda: len(service.seen) == 3, 10) >= 0)
    answer()
    shown.type("esc")
    gone("a request is cancelled")
    service.slow.clear()
    target.until(lambda: False, 1.5)
    check("a late answer changes nothing", target.text() == "salom dunyo" and not handle(), target.text())
    back("a cancelled request")
    text = log_text()
    check("the texts are not in the log", "salom dunyo" not in text and "SALOM DUNYO" not in text)
    stop_all()
    settings(ai_connections=[], ai_main="")
    service.server.shutdown()


WORD_FORMATS = ("Rich Text Format", "Embed Source", "Object Descriptor", "Link Source", "Link Source Descriptor")


def copy_as(target: Target, table: bool) -> None:
    """Let the field answer Ctrl+C like Word, with all formats Word gives, or like Excel."""
    import win32clipboard

    def copied(_event) -> str:
        text = target.field.get("sel.first", "sel.last") if target.field.tag_ranges("sel") else ""
        if not text:
            return "break"
        body = f"<p class=MsoNormal>{text}</p>"
        if table:
            body = "<table>" + "".join(f"<tr><td>{word}</td></tr>" for word in text.split("\n")) + "</table>"
        page = f"<html><body><!--StartFragment-->{body}<!--EndFragment--></body></html>".encode()
        head = "Version:0.9\r\nStartHTML:{:010}\r\nEndHTML:{:010}\r\nStartFragment:{:010}\r\nEndFragment:{:010}\r\n"
        size = len(head.format(0, 0, 0, 0))
        begin, end = page.index(b"<!--StartFragment-->") + 20, page.index(b"<!--EndFragment-->")
        page = head.format(size, size + len(page), size + begin, size + end).encode() + page
        open_clipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
            win32clipboard.SetClipboardData(win32clipboard.RegisterClipboardFormat("HTML Format"), page)
            for name in ("Biff12", "XML Spreadsheet") if table else WORD_FORMATS:
                win32clipboard.SetClipboardData(win32clipboard.RegisterClipboardFormat(name), b"{\\rtf1 x}")
        finally:
            win32clipboard.CloseClipboard()
        return "break"

    target.field.bind("<<Copy>>", copied)


def recovery() -> None:
    """What Word copies, twenty tasks and dictations in a row, an engine that hangs, and Esc."""
    target, own = Target(), "old clipboard"
    field, shown, service = target.field, Menu(target), Service()
    row = {"id": "fake", "name": "Sinov", "url": service.url, "model": "fake", "prompt": ""}
    common = {"wizard_done": True, "check_updates": False, "wake_enabled": False, "load": "first", "ui_language": "ru"}
    settings(
        **common, hotkey_menu="Ctrl+Alt+M", hotkey_mode="toggle", smart_always=False, unload_minutes=15,
        hotkey_actions=[{"action": "ai.speak", "key": "Ctrl+Alt+Y"}, {"action": "ai.ask", "key": "Ctrl+Alt+J"}],
        restore_clipboard=True, escape_cancels=True, uz_alphabet="old", add_space=True, profiles=[],
        ai_connections=[row], ai_main="fake", ai_auto=False, ai_language_last="en", save_history=True,
    )  # fmt: skip
    log = DATA / "speechpad.log"
    log.unlink(missing_ok=True)
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    window().close()

    def put(text: str, mark: bool = True) -> None:
        target.click()
        field.delete("1.0", "end")
        field.insert("1.0", text)
        if mark:
            field.tag_add("sel", "1.0", "end-1c")
        target.root.clipboard_clear()
        target.root.clipboard_append(own)
        target.until(lambda: False, 0.3)

    # A text of Word.
    copy_as(target, table=False)
    for text, new in (("Салом дунё", "Salom dunyo"), ("Салом\nдунё", "Salom\ndunyo")):
        put(text)
        shown.open()
        shown.search("Сменить алфавит")
        took = target.until(lambda new=new: target.text() == new, 10)
        check("a text of Word is changed from the menu", took >= 0, f"{took:.2f} s {target.text()!r}")
        check("the clipboard is given back: Word", target.until(lambda: target.held() == own, 5) >= 0, target.held())
        shown.gone()
    copy_as(target, table=True)
    put("Салом\nдунё")
    shown.open()
    shown.search("Сменить алфавит")
    result = window("SpeechPad: готовый текст", 15)
    texts = [f.get_value() for f in result.descendants(control_type="Edit")]
    check("the result of a table is only shown", any("dunyo" in t for t in texts), texts)
    check("the table stays", target.text() == "Салом\nдунё", target.text())
    picture("table-result")
    click(result, "Закрыть")
    copy_as(target, table=False)

    # Twenty times both tasks, with an ordinary dictation after each.
    def dictated(name: str, wanted: str = "") -> None:
        put("", mark=False)
        hotkey()
        target.until(lambda: False, 0.4)
        hotkey()
        took = target.until(target.text, 40)
        good = took >= 0 and (not wanted or target.text() == wanted)
        if not good:
            picture("no-dictation")
        check(f"a dictation {name}", good, f"{took:.2f} s {target.text()!r}")

    dictated("at first")
    sentence = target.text()
    began = time.monotonic()

    def handle() -> int:
        found = USER.FindWindowW(None, ANSWER_TITLE)
        return found if found and USER.IsWindowVisible(found) else 0

    def panel() -> bool:
        found = USER.FindWindowW(None, "SpeechPad: запись")
        return bool(found and USER.IsWindowVisible(found))

    for number in range(20):
        kind = ("fast", "slow", "failing", "silent")[number % 4]
        service.pause, service.code = 1.0 if kind == "slow" else 0.0, 500 if kind == "failing" else 200
        service.slow.set() if kind == "silent" else service.slow.clear()
        put("", mark=False)
        count = len(service.seen)
        hotkey("y")
        target.until(lambda: False, 0.4)
        hotkey("y")
        if kind == "silent":
            check("the service is asked", target.until(lambda count=count: len(service.seen) > count, 40) >= 0)
        else:
            took = target.until(target.text, 40)
            wanted = sentence if kind == "failing" else "BOSHQA "
            check(f"{number}: say and translate, {kind}", target.text() == wanted, f"{took:.2f} s {target.text()!r}")
        dictated(f"after «say and translate», {number} {kind}", sentence)
        put("", mark=False)
        hotkey("j")
        check(f"{number}: the window of the task", target.until(handle, 10) >= 0)
        ours = lambda: USER.GetForegroundWindow() == handle()  # noqa: E731
        check(f"{number}: it has the keyboard", target.until(ours, 5) >= 0)
        hotkey()
        target.until(lambda: False, 0.4)
        hotkey()
        dialog = Desktop(backend="uia").window(handle=handle())
        check(f"{number}: the task is spoken", wait(lambda dialog=dialog: field_says(dialog, "nternet"), 30, 0.2))
        count = len(service.seen)
        click(dialog, "Отправить")
        if kind in ("fast", "slow"):
            check(
                f"{number}: the answer", wait(lambda dialog=dialog: button_is_there(dialog, "Вставить"), 20) is not None
            )
            click(dialog, "Вставить")
            took = target.until(lambda: "BOSHQA" in target.text(), 15)
            check(f"{number}: it is written", took >= 0, target.text())
        else:
            check(
                f"{number}: the service is asked", target.until(lambda count=count: len(service.seen) > count, 10) >= 0
            )
            click(dialog, "Закрыть")
        check(f"{number}: the window is closed", target.until(lambda: not handle(), 10) >= 0)
        dictated(f"after the own task, {number} {kind}", sentence)
        if kind == "silent":  # Esc: nobody waits for the service any more.
            press("esc")
            release("esc")
            service.slow.clear()
    say(f"twenty rounds took {time.monotonic() - began:.0f} s")
    check("the panel is gone", target.until(lambda: not panel(), 10) >= 0)
    for text in [w for w in Desktop(backend="uia").windows() if w.window_text() == "SpeechPad: готовый текст"]:
        text.close()

    # An engine that hangs: it is there, but does nothing.
    old = engines()[0]
    old.suspend()
    put("", mark=False)
    hotkey()
    target.until(lambda: False, 0.7)
    hotkey()
    target.until(lambda: False, 3)
    picture("engine-hangs")
    took = target.until(target.text, 90)
    check("the text comes although the engine hung", target.text() == sentence, f"{took:.1f} s {target.text()!r}")
    check("it is a new engine", not old.is_running() and len(engines()) == 1)
    dictated("after the engine that hung", sentence)

    # Esc while it hangs: the program is ready at once, and what was said is kept.
    engines()[0].suspend()
    put("", mark=False)
    hotkey()
    target.until(lambda: False, 0.7)
    hotkey()
    target.until(lambda: False, 1)
    press("esc")
    release("esc")
    check("Esc ends the waiting", told("Распознавание отменено") and target.until(lambda: not panel(), 5) >= 0)
    kept = lambda: list((DATA / "audio").glob("*.wav"))  # noqa: E731
    check("the recording is kept", wait(kept, 5) is not None)
    hotkey()  # The next one waits until the engine is known to hang.
    target.until(lambda: False, 0.7)
    hotkey()
    took = target.until(target.text, 90)
    check("only the next text comes", target.text() == sentence, f"{took:.1f} s {target.text()!r}")
    start()
    main = window()
    click_shown(main, "Распознать заново")
    check(
        "the kept recording is recognised", wait(lambda: not button_is_there(main, "Распознать заново"), 40) is not None
    )
    picture("recognised-again")
    main.close()
    text = log_text()
    check("the texts are not in the log", "nternet o" not in text and "BOSHQA" not in text)
    check("no error is in the log", "Traceback" not in text, text[-3000:] if "Traceback" in text else "")
    stop_all()
    settings(ai_connections=[], ai_main="", hotkey_menu="", hotkey_actions=[], ai_language_last=None)
    service.server.shutdown()
    target.root.destroy()


def field_says(parent, text: str) -> bool:
    """Whether a field of a window has this text."""
    return any(text in field.get_value() for field in parent.descendants(control_type="Edit"))


def button_is_there(parent, text: str) -> bool:
    """Whether a window shows a button."""
    return any(b.window_text().strip() == text and b.is_visible() for b in parent.descendants(control_type="Button"))


_NEWEST = "SELECT text, plain FROM history WHERE blocks IS NOT NULL AND id = (SELECT MAX(id) FROM history)"


def texts() -> None:
    """The formatting for one program, of the history and of a file."""
    target = Target()
    long = Path(os.environ["TEST_LONG_WAV"])
    profile = {
        "exe": Path(sys.executable).name.lower(),
        "language": "",
        "output": "",
        "alphabet": "",
        "paste": "ctrl_v",
    }
    common = {"wizard_done": True, "check_updates": False, "wake_enabled": False, "load": "first", "ui_language": "ru"}
    settings(
        **common, hotkey_mode="toggle", smart_device="cpu", unload_minutes=15, commands_enabled=False,
        profiles=[{**profile, "smart": "always"}], smart_always=False, preview=False,
    )  # fmt: skip

    def speak() -> str:
        before = target.text()
        target.click()
        target.field.mark_set("insert", "end")
        hotkey()
        target.until(lambda: False, SMART_SECONDS)
        hotkey()
        check("a text comes", target.until(lambda: len(target.text()) > len(before), 200) >= 0)
        target.until(lambda: False, 1.5)
        return target.text()[len(before) :]

    start(SPEECHPAD_FAKE_MIC=str(long))
    window().close()
    text = speak()
    check("«always» in the profile of the program", "\n" in text.strip(), repr(text))
    stop_all()
    settings(profiles=[{**profile, "smart": "never"}], smart_always=True)
    start(SPEECHPAD_FAKE_MIC=str(long))
    window().close()
    plain = speak()
    check("«never» is stronger than the common setting", "\n" not in plain.strip(), repr(plain))

    start()  # The program is there already and shows its window.
    main = window()
    click(main, "История", "CheckBox")
    click_shown(main, "Отформатировать")
    newest = sqlite3.connect(DATA / "history.db", isolation_level=None)
    row = wait(lambda: newest.execute(_NEWEST).fetchone(), 200, 0.5)
    check("the history formats", row is not None)
    newest.close()
    time.sleep(1)
    picture("history-formatted")
    check("both texts are kept", row[1] == plain.strip() and "\n" in row[0], row)
    check("with the same words", words(row[1]) == words(row[0])[-len(words(row[1])) :])

    def choose(title: str, path: str) -> None:
        """Type a name into a dialog of Windows."""
        dialog = Desktop(backend="win32").window(title=title)
        dialog.wait("visible", timeout=20)
        dialog.child_window(class_name="Edit", found_index=0).set_edit_text(path)
        dialog.child_window(class_name="Button", control_id=1).click()

    click(main, "Файлы", "CheckBox")
    click_shown(main, "Выбрать файлы")
    choose("Выберите файлы", str(long))
    check("the file is recognised", wait(lambda: says(main, "Готово"), 200, 0.5) is not None)
    click_shown(main, "Отформатировать")

    def formatted() -> bool:
        """The button is there before, says «stop» meanwhile, comes back after a failure and goes after a success."""
        buttons = [b.window_text().strip() for b in main.descendants(control_type="Button") if b.is_visible()]
        return "Сохранить…" in buttons and not {"Отформатировать", "Остановить форматирование"} & {*buttons}

    check("the text of a file is formatted", wait(formatted, 400, 0.5) is not None)
    picture("file-formatted")
    out = long.with_suffix(".txt")
    out.unlink(missing_ok=True)
    click_shown(main, "Сохранить…")
    choose("Сохранить", str(out))
    check("it is saved", wait(out.exists, 20) is not None)
    saved = out.read_text("utf-8-sig")
    check("with paragraphs", "\n\n" in saved, repr(saved))
    target.root.destroy()
    stop_all()
    settings(profiles=[], smart_always=False, commands_enabled=True, preview=True)


def trays() -> list[psutil.Process]:
    """Return the processes of the background program."""
    return [p for p in psutil.process_iter(["name"]) if p.info["name"] == TRAY.name]


def tray() -> None:
    """SpeechPad ends when nobody uses it. The small program keeps the icon and the keys and loses not one word."""
    import wave

    with wave.open(os.environ["TEST_WAV"]) as file:
        length = file.getnframes() / file.getframerate()
    common = {"wizard_done": True, "check_updates": False, "wake_enabled": False, "load": "first", "ui_language": "ru"}
    settings(**common, unload_minutes=5, hotkey_mode="toggle", hotkey_paste="Ctrl+Alt+P", escape_cancels=True)
    test = {"SPEECHPAD_FAKE_MIC": os.environ["TEST_WAV"], "SPEECHPAD_TEST_MINUTES_ARE_SECONDS": "1"}
    # The microphone of the small program speaks at the speed of a person from the moment of the key on.
    live = {**test, "SPEECHPAD_FAKE_MIC_LIVE": "1"}
    target = Target()

    def parked(seconds: float = 40) -> float:
        took = target.until(lambda: trays() and not program_processes(), seconds)
        target.until(lambda: False, 1)
        return took

    def alone(name: str) -> None:
        took = parked()
        check(name, took >= 0 and len(trays()) == 1 and not program_processes(), f"{took:.1f} s")

    start(**live)
    main = window()
    target.until(lambda: False, 8)
    check("an open window keeps the program", program_processes() and not trays())
    main.close()
    target.click()
    target.root.clipboard_clear()
    target.root.clipboard_append("old clipboard")
    hotkey()
    target.until(lambda: False, 0.7)
    hotkey()
    check("a dictation before", target.until(target.text) > 0, repr(target.text()))
    first = target.text()
    alone("the program ends when nobody uses it, only the small one stays")
    check("the clipboard outlives the program", target.root.clipboard_get() == "old clipboard")
    small = trays()
    small[0].cpu_percent()
    load, use = busy(small), small[0].memory_info()
    say(
        f"MEASURE tray idle_cpu_pct={load} rss_mib={use.rss / 2**20:.1f} private_mib={use.private / 2**20:.1f} "
        f"exe_kib={TRAY.stat().st_size / 1024:.0f}"
    )
    check("it takes no CPU and little memory", load == 0 and use.rss < 20 * 2**20)

    def speak(name: str, keys=hotkey, let_go=hotkey, at_least: str = first) -> None:
        before = target.text()
        target.click()
        keys()
        target.until(lambda: False, length + 0.3)
        let_go()
        took = target.until(lambda: len(target.text()) > len(before), 60)
        text = target.text()[len(before) :]
        # A microphone that starts late loses the first words.
        check(name, text == at_least, f"{took:.2f} s after the last word: {text!r}")

    speak("the key records at once and the whole sentence comes")
    check("the small program is gone after the handoff", target.until(lambda: not trays(), 10) >= 0)
    speak("the next dictation in the same program")
    alone("it ends again")
    before = target.text()
    target.click()
    hotkey("p")
    target.until(lambda: len(target.text()) > len(before), 30)
    check("the key for the last text works too", target.text() == before + first, repr(target.text()))
    alone("and ends again")
    target.click()
    hotkey()
    target.until(lambda: False, 0.4)
    press("esc")
    release("esc")
    before = target.text()
    target.until(lambda: False, 10)
    check("Esc cancels before the program is there", target.text() == before)
    alone("nothing is left of it")
    # The program takes the recording over about half a second after the key. Esc must count at every moment around that.
    for seconds in (0.2, 0.3, 0.35, 0.4, 0.45, 0.5, 0.6, 1.0):
        target.click()
        hotkey()
        target.until(lambda: False, seconds)
        press("esc")
        release("esc")
        alone(f"Esc after {seconds} s cancels")
    check("and nothing was typed", target.text() == before)

    target.click()
    hotkey()  # Shorter than the start of the program.
    target.until(lambda: False, 0.8)
    hotkey()
    target.until(lambda: program_processes(), 10)
    target.until(lambda: False, 12)
    say(f"0.8 s of speech gave {target.text()[len(before) :]!r}")
    check("a short recording leaves nothing behind", len(trays()) + len(program_processes()) >= 1)
    parked()
    log = (DATA / "speechpad.log").read_text("utf-8")
    check("it was taken over every time", log.count("Taken over from") >= 4 and "was not taken over" not in log)

    subprocess.Popen([str(EXE)], env={**os.environ, **live})
    window()
    check("a start by hand takes the place of the small one", wait(lambda: not trays(), 5) is not None)
    stop_all()

    settings(hotkey_mode="hold")
    start(**live)
    window().close()
    alone("with the held key too")
    speak(
        "a held key records until it is let go",
        lambda: press("ctrl", "alt", "space"),
        lambda: release("space", "alt", "ctrl"),
    )
    alone("and it ends")
    owner = USER.FindWindowW("SpeechPadTray", None)
    USER.PostMessageW(owner, 0x8001, 0, 0x7B)  # A click with the right button on the icon.
    menu = wait(lambda: USER.FindWindowW("#32768", None), 5)
    check("the icon has a menu", bool(menu))
    time.sleep(0.5)
    picture("tray-menu")
    for key in ("up", "enter"):  # The last entry ends the program.
        press(key)
        release(key)
        time.sleep(0.3)
    gone = wait(lambda: not trays() and not program_processes(), 10)
    check("«Выход» ends everything", gone is not None)

    settings(hotkey_mode="toggle", unload_minutes=0)
    start(**test)
    window().close()
    target.until(lambda: False, 20)
    check("«never» keeps the program", program_processes() and not trays())
    stop_all()
    settings(unload_minutes=5)
    hidden = TRAY.with_name("speechpad-tray.hidden")
    TRAY.rename(hidden)
    start(**test)
    window().close()
    target.until(lambda: False, 15)
    check("without the small program the usual icon stays", bool(program_processes()))
    stop_all()
    hidden.rename(TRAY)
    start(**test)
    window().close()
    alone("the last time")
    TRAY.with_name("SpeechPad.exe").rename(EXE.with_name("moved.exe"))
    check("it leaves when the program was removed", wait(lambda: not trays(), 10) is not None)
    EXE.with_name("moved.exe").rename(EXE)
    settings(unload_minutes=15, hotkey_paste="")
    target.root.destroy()
    stop_all()


def measure() -> None:
    """How long the program takes to start and to type, and what it costs while it waits. Numbers only."""
    settings(wizard_done=True, check_updates=False, wake_enabled=False, load="first", ui_language="ru")
    starts = []
    for _ in range(5):
        began = time.monotonic()
        start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
        window()
        starts.append(time.monotonic() - began)
        stop_all()
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    window().close()
    time.sleep(10)
    processes = program_processes()
    say(f"MEASURE start_s={sorted(starts)[2]:.2f} idle_cpu_pct={busy(processes)} rss_mib={memory(processes)}")
    target = Target()
    target.click()
    times, taken = [], 0.0
    for number in range(6):
        before = target.text()
        hotkey()
        target.until(lambda: False, 0.7)
        cpu = sum(sum(p.cpu_times()[:2]) for p in program_processes())
        hotkey()
        times.append(target.until(lambda before=before: len(target.text()) > len(before)))
        target.until(lambda: False, 1.5)
        if number:  # The first one also loads the model.
            taken += sum(sum(p.cpu_times()[:2]) for p in program_processes()) - cpu
    say(
        f"MEASURE first_dictation_s={times[0]:.2f} warm_dictation_s={sorted(times[1:])[2]:.2f} "
        f"dictation_cpu_s={taken / 5:.2f} rss_mib={memory(program_processes())}"
    )
    target.root.destroy()
    stop_all()
    settings(check_updates=True)  # The update tests that follow need it.


def autostart() -> None:
    """The switch writes the Run key, and that command starts the program without a window."""
    import winreg

    def command() -> str:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as key:
                return winreg.QueryValueEx(key, "SpeechPad")[0]
        except OSError:
            return ""

    start()
    main = window()
    click(main, "Настройки")
    click(main, "Вид и запуск", "CheckBox")
    time.sleep(0.5)
    check("autostart is off at first", not command())
    click(main, "Запускать вместе с Windows", "CheckBox")
    check("the switch turns it on", wait(command, 5) is not None, command())
    picture("autostart")
    click(main, "Запускать вместе с Windows", "CheckBox")
    check("and off", wait(lambda: not command(), 5) is not None)
    click(main, "Запускать вместе с Windows", "CheckBox")  # Stays on: the uninstaller must remove it.
    wait(command, 5)
    stop_all()
    check("Windows starts the small program", command() == f'"{TRAY}"', command())
    subprocess.Popen(command(), env={**os.environ, "SPEECHPAD_FAKE_MIC": os.environ["TEST_WAV"]})
    time.sleep(8)
    shown = [w.window_text() for w in Desktop(backend="win32").windows(visible_only=True)]
    check("only it runs, without a window", trays() and not program_processes() and "SpeechPad" not in shown, shown)
    target = Target()
    target.focus()
    hotkey()
    centered("SpeechPad: запись")
    press("esc")
    release("esc")
    stop_all()
    settings(load="start")  # Whoever wants the model from the start gets the whole program.
    subprocess.Popen(command(), env={**os.environ, "SPEECHPAD_FAKE_MIC": os.environ["TEST_WAV"]})
    check("the model is loaded after the login", target.until(engines, 30) >= 0 and not trays())
    shown = [w.window_text() for w in Desktop(backend="win32").windows(visible_only=True)]
    check("into the tray", "SpeechPad" not in shown, shown)
    target.root.destroy()
    stop_all()
    settings(load="first")


def update() -> None:
    """Move to a newer version through the buttons of the program."""
    log = DATA / "speechpad.log"
    log.unlink(missing_ok=True)
    settings(last_update_check="", wizard_done=True)  # The program looks for updates once a day; let it look again.
    start(SPEECHPAD_UPDATE_URL=os.environ["TEST_MANIFEST"])
    offer = window("Доступно обновление", 30)
    picture("update-offer")
    click(offer, "Обновить")
    news = window("Что нового", 90)
    picture("news")
    click(news, "Понятно")
    text = log.read_text(encoding="utf-8")
    check("the new version runs", f"SpeechPad {os.environ['TEST_VERSION']} started" in text)
    check("the small program came with it", TRAY.exists())
    time.sleep(2)
    left = [p.name for p in EXE.parent.rglob("*.old-version")]
    say(f"files of the old version still present: {left}")
    stop_all()


def power_failure() -> None:
    """Imitate an update that stopped half-way; the next start must repair the program."""
    folder = EXE.parent
    names = ["_internal/speechpad/changelog.json", "_internal/PySide6/Qt6Core.dll"]
    good = {n: (folder / n).read_bytes() for n in names}
    for program in (EXE, TRAY):  # By hand, and by Windows after the login.
        for name in names:
            (folder / name).rename(folder / (name + ".old-version"))
        (folder / names[0]).write_bytes(b"half")  # The second file is missing: Qt cannot even load.
        (folder / "update.journal").write_text(json.dumps(names))
        subprocess.Popen([str(program)])
        if program == EXE:
            window()
        else:
            wait(lambda: not (folder / "update.journal").exists(), 30)
            time.sleep(5)
            check("the small program let the whole one start", program_processes() and not trays())
        check("the interrupted update was undone", all((folder / n).read_bytes() == data for n, data in good.items()))
        check("the journal is gone", not (folder / "update.journal").exists())
        stop_all()


say(
    json.dumps(
        {
            "exe": str(EXE),
            "size_mib": round(sum(p.stat().st_size for p in EXE.parent.rglob("*") if p.is_file()) / 2**20),
        }
    )
)
{
    "first-start": first_start,
    "offline-start": offline_start,
    "dictation": dictation,
    "lite": lite,
    "hung-clipboard": hung_clipboard,
    "soak": soak,
    "window": frame,
    "modes": modes,
    "features": features,
    "wake": wake,
    "smart": smart,
    "smart-card": smart_card,
    "selected": selected,
    "menu": menu,
    "texts": texts,
    "recovery": recovery,
    "tray": tray,
    "measure": measure,
    "autostart": autostart,
    "update": update,
    "power-failure": power_failure,
    "setup-says": setup_says,
}[sys.argv[2]]()
