# ruff: noqa
"""Temporary: the small program with a real sound driver."""

import os
import sys
import time
import winsound
from pathlib import Path

sys.argv = ["", sys.argv[1], "none"]
source = Path("scripts/windows_test.py").read_text(encoding="utf-8").split("\nsay(\n    json.dumps(")[0]
exec(compile(source, "windows_test.py", "exec"))
import numpy as np

sys.path.insert(0, ".")
from speechpad.engine.media import decode

os.environ.pop("SPEECHPAD_FAKE_MIC", None)
settings(wizard_done=True, check_updates=False, load="first", ui_language="ru", unload_minutes=5, sound=False)
start(SPEECHPAD_TEST_MINUTES_ARE_SECONDS="1")
window().close()
target = Target()
for turn in range(3):
    ok = target.until(lambda: trays() and not program_processes(), 60)
    target.until(lambda: False, 2)
    target.click()
    before = target.text()
    # The clean-up of recordings is off, so the newest file is this one.
    hotkey()
    target.until(lambda: False, 0.3)
    winsound.PlaySound(os.environ["TEST_WAV"], winsound.SND_FILENAME | winsound.SND_ASYNC)
    target.until(lambda: False, 7.4)
    hotkey()
    took = target.until(lambda: len(target.text()) > len(before), 60)
    target.until(lambda: False, 2)
    say(f"REAL {turn} parked={ok:.1f} took={took:.2f} text={target.text()[len(before) :]!r}")
    newest = max((DATA / "audio").glob("*.ogg"), key=lambda p: p.stat().st_mtime, default=None)
    if newest:
        sound = np.concatenate(list(decode(str(newest))))
        loud = np.flatnonzero(np.abs(sound) > 0.02)
        say(
            f"REAL length={len(sound) / 16000:.2f} peak={np.abs(sound).max():.2f} "
            f"first sound at {loud[0] / 16000 if len(loud) else -1:.2f} s"
        )
say((DATA / "speechpad.log").read_text(encoding="utf-8")[-5000:])
stop_all()
