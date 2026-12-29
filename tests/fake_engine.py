"""Stands in for the recognition process: it speaks like the worker, but knows only one sentence and may hang."""

import os
import time
from pathlib import Path


def run(conn, _models, device, _log, _light) -> None:
    """Answer every request. While the file `hang` exists in the folder of the test, a dictation takes forever."""
    folder = Path(os.environ["SPEECHPAD_TEST_ENGINE"])
    conn.send(("loaded", device, 0.1, 0.1))
    while (request := conn.recv())[0] != "quit":
        kind, job = request[:2]
        with (folder / "asked").open("a") as file:
            file.write(f"{kind}\n")
        if kind == "preview":
            conn.send(("partial", job, [], 0.01))
            continue
        if kind == "file":
            conn.send(("file_done", job, [("yozilgan", 0.0, 0.5), ("gap", 0.5, 1.0)], 1.0))
            continue
        hang = folder / "hang"
        if hang.exists():
            left = int(hang.read_text())
            hang.write_text(str(left - 1)) if left > 1 else hang.unlink()
            time.sleep(600)
        if (folder / "late").exists():
            time.sleep(0.4)
        conn.send(("result", job, "oddiy gap", len(request[2]) / 32_000, 0.01))
        if request[-1]:
            Path(request[-1]).write_bytes(b"opus")
            conn.send(("saved", request[-1]))
