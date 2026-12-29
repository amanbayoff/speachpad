"""Temporary: look for the freeze with the real windows, the real engine and a service on this computer."""

import json
import os
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.getcwd())
from PySide6.QtWidgets import QApplication

from speechpad import app as app_module

ERRORS = []
sys.excepthook = lambda *e: (ERRORS.append(e[1]), traceback.print_exception(*e))
MODE = {"kind": "fast"}


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        kind = MODE["kind"]
        if kind == "slow":
            time.sleep(1.5)
        if kind == "dead":
            time.sleep(8)
        try:
            self.send_response(500 if kind == "bad" else 200)
            self.end_headers()
            self.wfile.write(json.dumps({"choices": [{"message": {"content": "Answer text"}}]}).encode())
        except OSError:
            pass

    def log_message(self, *_): ...


def main():
    from speechpad.ui.window import Interface

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    qt = QApplication([])
    qt.setQuitOnLastWindowClosed(False)
    app = app_module.App()
    app.notice.connect(lambda t, k: print("   notice", k, t))
    url = f"http://127.0.0.1:{server.server_port}/v1"
    app.change(wizard_done=True, ai_connections=[{"id": "c1", "name": "x", "url": url, "model": "m", "prompt": ""}],
               ai_main="c1", check_updates=False, preview=True)
    ui = Interface(qt, app)
    ui.start()

    def spin(seconds, until=lambda: False):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            yield
            if until():
                return True
        return False

    def state(name):
        ok = not app._jobs and not app.recording
        print(name, "hears", app.assist.hears, "jobs", len(app._jobs), "engine", app.engine.state, "status", app.status,
              "shown", ui.floating.isVisible(), repr(ui.floating.text.text()), "last", repr(app.last.text[:30]), flush=True)
        return ok

    def plain(name):
        app.last.text = ""
        app.toggle()
        yield from spin(0.3)
        app.toggle()
        yield from spin(60, lambda: not app.recognising)
        yield from spin(0.2)
        state(name)

    def steps():
        yield from spin(2)
        yield from plain("first")
        for kind in ("fast", "slow", "bad", "dead"):
            MODE["kind"] = kind
            for n in range(5):
                app.speak("ru")
                yield from spin(1.3 if n % 2 else 0.3)
                app.stop_recording()
                yield from spin(3, lambda: not app.recognising)
                state(f"speak {kind} {n}")
                yield from plain(f"  plain after {kind}")
                app.assist.open("")
                yield from spin(2, lambda: ui.palette.isVisible())
                app.assist.choose(__import__("speechpad.assist", fromlist=["Row"]).Row("ai.ask", ""))
                yield from spin(2, lambda: bool(ui.answers))
                window = next(iter(ui.answers.values()))
                yield from spin(0.3)
                print("active", window.isActiveWindow(), "hears", app.assist.hears)
                (window.mic.click() if n % 2 else app.toggle())
                yield from spin(0.3)
                if n == 4:
                    window.leave.click()  # While recording.
                else:
                    app.toggle()
                    if n == 3:
                        window.leave.click()  # While recognising.
                    else:
                        yield from spin(20, lambda: not app._jobs)
                        print("order", window.order.toPlainText()[:40])
                        window.send.click()
                        yield from spin(12, lambda: window.talk.state != "wait")
                        window.use.click() if window.use.isVisible() else window.leave.click()
                yield from spin(1)
                state(f"ask {kind} {n}")
                yield from plain(f"  plain after ask {kind} {n}")
        print("ERRORS", len(ERRORS), ERRORS, flush=True)
        app.close()
        os._exit(0)

    run = steps()

    def go():
        try:
            next(run)
        except Exception:
            traceback.print_exc()
            os._exit(1)

    from PySide6.QtCore import QTimer
    timer = QTimer(interval=5)
    timer.timeout.connect(go)
    timer.start()
    qt.exec()


if __name__ == "__main__":
    main()
