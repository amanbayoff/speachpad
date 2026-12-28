"""Stands for `speechpad-format` in the tests: talks the same way, but has no model.

It answers with the words it got. `SPEECHPAD_FAKE_FORMAT` says how it misbehaves, for the processor and the video card
apart: "Vulkan0=crash,cpu=slow". The words: nocards, noload, nomemory, crash, hang, wrong, slow, stuck.
"""

import json
import os
import sys
import threading
import time


def say(**message):
    print(json.dumps(message), flush=True)


def answer(request, mode):
    rules = request["rules"]
    words = list(rules["words"])
    if mode == "wrong":
        words[1] = "other"
    title = "# " + " ".join(words[:2]) + "\n\n" if rules.get("title") else ""
    middle = next((i for i in rules.get("stop", []) if i > 2), 0)
    if middle and rules.get("lines", True):
        return f"{title}{' '.join(words[:middle])}.\n\n{' '.join(words[middle:])}."
    return title + " ".join(words) + "."


def main():
    modes = dict(part.split("=") for part in os.environ.get("SPEECHPAD_FAKE_FORMAT", "").split(",") if "=" in part)
    if "--devices" in sys.argv:
        if modes.get("cards") == "crash":
            os.abort()
        if modes.get("cards") == "hang":
            time.sleep(60)
        card = {"id": "Vulkan0", "name": "Test card", "kind": "gpu", "free": 8 << 30, "total": 8 << 30}
        say(event="devices", devices=[] if modes.get("cards") == "none" else [card])
        return
    device = sys.argv[sys.argv.index("--device") + 1]
    mode = modes.get(device, "")
    if mode in ("noload", "nomemory"):
        say(event="failed", why={"noload": "model", "nomemory": "memory"}[mode])
        return
    say(event="ready", device=device, seconds=0.0)
    cancelled = threading.Event()

    def work(request):
        number = request["id"]
        if mode == "crash" and not request.get("warm"):
            os._exit(3)
        if mode == "hang":
            time.sleep(60)
        if mode == "slow" and cancelled.wait(20):
            say(event="error", id=number, why="cancelled")
        elif mode == "stuck":
            say(event="error", id=number, why="stuck")
        else:
            say(event="done", id=number, text="" if request.get("warm") else answer(request, mode))

    for line in sys.stdin:
        request = json.loads(line)
        if "cancel" in request:
            cancelled.set()
        else:
            cancelled.clear()
            threading.Thread(target=work, args=(request,), daemon=True).start()
    os._exit(0)


if __name__ == "__main__":
    main()
