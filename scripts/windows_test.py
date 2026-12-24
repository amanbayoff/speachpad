"""Use the installed program the way a person does and report what really happened.

Runs on a Windows desktop. Usage: windows_test.py <SpeechPad.exe> <step>
Steps: first-start, dictation, power-failure, update
"""

import base64
import ctypes
import io
import json
import os
import re
import subprocess
import sys
import time
import tkinter
from pathlib import Path

import psutil
from PIL import ImageGrab
from pywinauto import Desktop

EXE = Path(sys.argv[1])
DATA = Path(os.environ["LOCALAPPDATA"]) / "SpeechPad"
VK = {"ctrl": 0x11, "alt": 0x12, "space": 0x20}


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
    item = parent.child_window(title_re=rf"\s*{re.escape(text)}\s*", control_type=kind)
    item.wait("exists enabled visible", timeout=30)
    if kind == "Button":
        item.invoke()
    else:
        item.toggle()


def hotkey() -> None:
    """Press Ctrl+Alt+Space like a keyboard."""
    for key in ("ctrl", "alt", "space"):
        ctypes.windll.user32.keybd_event(VK[key], 0, 0, 0)
    for key in ("space", "alt", "ctrl"):
        ctypes.windll.user32.keybd_event(VK[key], 0, 2, 0)


def engines() -> list[psutil.Process]:
    """Return the engine processes."""
    everything = [p for p in psutil.process_iter(["name"]) if p.info["name"] == EXE.name]
    ids = {p.pid for p in everything}
    return [p for p in everything if p.ppid() in ids]


def stop_all() -> None:
    """Close what this test started."""
    for process in psutil.process_iter(["name", "exe"]):
        if process.info["name"] == EXE.name:
            process.kill()
    time.sleep(1)


def first_start() -> None:
    """No model yet: the wizard downloads it."""
    began = time.monotonic()
    start()
    wizard = window("SpeechPad — первый запуск")
    say(f"start of the program: {time.monotonic() - began:.1f} s")
    picture("wizard")
    began = time.monotonic()
    click(wizard, "Загрузить")
    time.sleep(6)
    picture("download")
    done = wait(lambda: (DATA / "models/base.ok").exists(), 900, 1)
    check("the program downloaded the model itself", bool(done), f"{time.monotonic() - began:.0f} s")
    for _ in range(3):
        click(wizard, "Далее  →")
        time.sleep(0.5)
    picture("wizard-end")
    click(wizard, "Готово")
    main = window()
    time.sleep(3)
    main.close()
    time.sleep(1)
    check("closing the window keeps the program in the tray", any(p.name() == EXE.name for p in psutil.process_iter()))
    stop_all()


def dictation() -> None:
    """Without internet: hotkey, text into another program, undo, memory."""
    start(SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"])
    main = window()
    time.sleep(2)
    main.close()
    root = tkinter.Tk()
    root.title("Target")
    root.geometry("620x300+40+40")
    root.attributes("-topmost", True)
    field = tkinter.Text(root)
    field.pack()

    def until(condition, seconds: float = 60) -> float:
        began = time.monotonic()
        while time.monotonic() - began < seconds:
            root.update()
            if condition():
                return time.monotonic() - began
            time.sleep(0.01)
        return -1.0

    text = lambda: field.get("1.0", "end-1c")  # noqa: E731
    root.clipboard_clear()
    root.clipboard_append("old clipboard")
    root.update()
    root.focus_force()
    field.focus_set()
    until(lambda: False, 1)
    hotkey()
    until(lambda: False, 0.7)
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
    click(main, "Система", "CheckBox")
    until(lambda: False, 1.5)
    picture("system")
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
    root.destroy()
    stop_all()


def update() -> None:
    """Move to a newer version through the buttons of the program."""
    log = DATA / "speechpad.log"
    log.unlink(missing_ok=True)
    settings = DATA / "settings.json"  # The program looks for updates once a day; let it look again.
    values = json.loads(settings.read_text(encoding="utf-8"))
    values["last_update_check"] = ""
    settings.write_text(json.dumps(values), encoding="utf-8")
    start(SPEECHPAD_UPDATE_URL=os.environ["TEST_MANIFEST"])
    offer = window("Доступно обновление", 30)
    picture("update-offer")
    click(offer, "Обновить")
    news = window("Что нового", 90)
    picture("news")
    click(news, "Понятно")
    text = log.read_text(encoding="utf-8")
    check("the new version runs", f"SpeechPad {os.environ['TEST_VERSION']} started" in text)
    time.sleep(2)
    left = [p.name for p in EXE.parent.rglob("*.old-version")]
    say(f"files of the old version still present: {left}")
    stop_all()


def power_failure() -> None:
    """Imitate an update that stopped half-way; the next start must repair the program."""
    folder = EXE.parent
    names = ["_internal/speechpad/changelog.json", "_internal/PySide6/Qt6Core.dll"]
    good = {n: (folder / n).read_bytes() for n in names}
    for name in names:
        (folder / name).rename(folder / (name + ".old-version"))
    (folder / names[0]).write_bytes(b"half")  # The second file is missing: Qt cannot even load.
    (folder / "update.journal").write_text(json.dumps(names))
    start()
    window()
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
{"first-start": first_start, "dictation": dictation, "update": update, "power-failure": power_failure}[sys.argv[2]]()
