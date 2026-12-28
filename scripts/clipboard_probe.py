"""Temporary: who holds the clipboard while an installed SpeechPad dictates? Usage: clipboard_probe.py <exe> <seconds>."""

import collections
import ctypes
import os
import sys
import threading
import time
import types
from pathlib import Path

import psutil
import win32clipboard

# The steps of the real test without the line that starts one of them.
t = types.ModuleType("steps")
exec(Path(__file__).with_name("windows_test.py").read_text(encoding="utf-8").rpartition("\n{\n")[0], t.__dict__)  # noqa: S102
user = ctypes.windll.user32
held, now, going = collections.Counter(), ["", 0.0], True
longest: dict[str, float] = {}


def name(window: int) -> str:
    """Return the program of a window and its class."""
    pid = ctypes.c_ulong()
    user.GetWindowThreadProcessId(ctypes.c_void_p(window), ctypes.byref(pid))
    kind = ctypes.create_unicode_buffer(100)
    user.GetClassNameW(ctypes.c_void_p(window), kind, 100)
    try:
        return f"{psutil.Process(pid.value).name()}/{kind.value}"
    except psutil.Error:
        return f"?{pid.value}/{kind.value}"


def look() -> None:
    """Watch the clipboard a thousand times in a second."""
    user.GetOpenClipboardWindow.restype = ctypes.c_void_p
    names: dict[int, str] = {}
    while going:
        window = user.GetOpenClipboardWindow() or 0
        who = names.get(window) or (names.setdefault(window, name(window)) if window else "")
        if who != now[0]:
            if now[0]:
                took = time.perf_counter() - now[1]
                held[now[0]] += took
                longest[now[0]] = max(longest.get(now[0], 0), took)
            now[:] = [who, time.perf_counter()]
        time.sleep(0.001)


ctypes.windll.winmm.timeBeginPeriod(1)
threading.Thread(target=look, daemon=True).start()
real, refused = win32clipboard.OpenClipboard, []


def patient(*args) -> None:
    """Open the clipboard and write down every refusal."""
    for attempt in range(200):
        try:
            return real(*args)
        except win32clipboard.error:
            if not attempt:
                refused.append(name(user.GetOpenClipboardWindow() or 0))
                began = time.perf_counter()
            last = time.perf_counter() - began
            time.sleep(0.005)
    raise RuntimeError(f"held for {last}")


win32clipboard.OpenClipboard = patient
os.environ["SOAK"] = "100"
t.soak()
t.say(f"PROBE soak refused={refused}")

t.settings(wizard_done=True, check_updates=False, load="first", ui_language="ru", unload_minutes=5, escape_cancels=True)
target, missed, rounds, end = t.Target(), [], 0, time.monotonic() + float(sys.argv[2])
while time.monotonic() < end:
    rounds += 1
    t.start(
        SPEECHPAD_FAKE_MIC=os.environ["TEST_WAV"], SPEECHPAD_TEST_MINUTES_ARE_SECONDS="1", SPEECHPAD_FAKE_MIC_LIVE="1"
    )
    main = t.window()
    target.until(lambda: False, 8)
    main.close()
    target.click()
    target.field.delete("1.0", "end")
    target.root.clipboard_clear()
    target.root.clipboard_append("old clipboard")
    t.hotkey()
    target.until(lambda: False, 0.7)
    front = name(user.GetForegroundWindow())
    t.hotkey()
    if target.until(target.text, 20) < 0:
        after = name(user.GetForegroundWindow())
        missed.append((rounds, front, after, now[0], target.held()))
        t.picture(f"missed{rounds}")
    target.until(lambda: False, 1)
    t.stop_all()
going = False
t.say(f"PROBE first dictation rounds={rounds} missed={missed}")
t.say(
    f"PROBE held_s={ {k: round(v, 3) for k, v in held.items()} } longest_ms={ {k: round(v * 1000) for k, v in longest.items()} }"
)
