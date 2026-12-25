"""Measure the text during speech: delay, load of the processor and whether the final text stays the same.

Plays files into the real program at the speed of real speech. Usage: preview_bench.py <audio file>...
"""

import json
import sys
import threading
import time

import numpy as np
import psutil
from PySide6.QtWidgets import QApplication

BLOCK = 800


class LiveStream:
    """A microphone that gives 50 ms of sound every 50 ms."""

    samples = np.zeros(0, dtype=np.int16)

    def __init__(self, _path: str, add):
        self._add, self._end = add, threading.Event()
        self.done = False
        self._thread = threading.Thread(target=self._play, daemon=True)
        self._thread.start()

    def _play(self) -> None:
        began = time.monotonic()
        for index in range(0, len(self.samples), BLOCK):
            if self._end.wait(max(0.0, began + (index + BLOCK) / 16000 - time.monotonic())):
                return
            self._add(self.samples[index : index + BLOCK])
        self.done = True

    def stop(self) -> None:
        """Stop the sound."""
        self._end.set()
        self._thread.join()

    def close(self) -> None:
        """Nothing to close."""


def main(files: list[str]) -> None:
    """Dictate the same sound with and without the preview and print the numbers as JSON."""
    from speechpad import audio
    from speechpad.app import App
    from speechpad.engine.client import READY
    from speechpad.engine.media import decode

    sound = np.concatenate([block for path in files for block in decode(path)])
    LiveStream.samples = (sound * 32767).astype(np.int16)
    audio._FakeStream = LiveStream
    qt = QApplication(sys.argv[:1])
    app = App()
    app.load_model()

    def wait(condition) -> None:
        while not condition():
            qt.processEvents()
            time.sleep(0.002)

    wait(lambda: app.engine.state == READY)
    engine, own = psutil.Process(app.engine.pid), psutil.Process()
    asked, took, waits, shown, finals = [], [], [], [], []
    ask = app.engine.preview
    app.engine.preview = lambda *data: (asked.append(time.monotonic()), ask(*data))[1]
    app.engine.partial.connect(lambda *data: (took.append(data[2]), waits.append(time.monotonic() - asked[-1])))
    app.engine.result.connect(lambda _, text, *rest: finals.append((text, time.monotonic())))
    cpu = lambda: sum(sum(p.cpu_times()[:2]) for p in (engine, own))  # noqa: E731
    report: dict = {"seconds_of_sound": round(len(sound) / 16000, 1), "cores": psutil.cpu_count()}
    for name, on in (("without", False), ("with", True)):
        shown.clear()
        app.settings.update(preview=on, indicator=True, audio_days=0)
        began, used = time.monotonic(), cpu()
        app.start_recording()
        while not app.recorder._stream.done:
            qt.processEvents()
            time.sleep(0.005)
            if app.preview and (not shown or shown[-1][1] != app.preview):
                shown.append((round(time.monotonic() - began, 2), app.preview))
        load = (cpu() - used) / (time.monotonic() - began)
        stopped, count = time.monotonic(), len(finals)
        app.stop_recording()
        wait(lambda count=count: len(finals) > count)
        report[name] = {
            "cpu_percent_of_one_core": round(100 * load),
            "final_after_s": round(finals[-1][1] - stopped, 2),
        }
    piece = LiveStream.samples[: 10 * 16000].tobytes()
    for name, busy in (("final_of_10_s", False), ("final_of_10_s_asked_during_a_preview", True)):
        times = []
        for _ in range(5):
            began, count = time.monotonic(), len(finals)
            if busy:
                app.engine.preview(piece, "auto", True)
            app.engine.dictate(piece, "auto", True, None)
            wait(lambda count=count: len(finals) > count)
            times.append(finals[-1][1] - began)
        report[name] = round(float(np.median(times)), 2)
    began, used = time.monotonic(), cpu()
    while time.monotonic() - began < 5:
        qt.processEvents()
        time.sleep(0.05)
    report["idle_cpu_percent_with_this_test_loop"] = round(100 * (cpu() - used) / 5, 1)
    report["recognition_s"] = {k: round(float(f(took)), 2) for k, f in (("median", np.median), ("max", np.max))}
    report["request_to_screen_s"] = {k: round(float(f(waits)), 2) for k, f in (("median", np.median), ("max", np.max))}
    report["same_final_text"] = finals[0][0] == finals[1][0]
    report["final"] = finals[1][0]
    report["shown"] = shown
    app.close()
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
