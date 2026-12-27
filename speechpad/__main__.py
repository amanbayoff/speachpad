"""Start of the program."""

import multiprocessing


def main() -> int:
    """Run one instance of the app."""
    import logging
    import sys

    from PySide6.QtCore import QAbstractEventDispatcher, QLibraryInfo, QLocale, QTranslator
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication

    from speechpad import APP_NAME, VERSION
    from speechpad.paths import data_dir
    from speechpad.watch import Watch, crash_log, start_log
    from speechpad.win import tray

    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)
    log_file = data_dir() / "speechpad.log"
    try:
        if log_file.exists() and log_file.stat().st_size > 1_000_000:  # Both processes write here, so rotate at start.
            log_file.replace(log_file.with_suffix(".old.log"))
    except OSError:
        pass  # Another process still writes: the next start will do it.
    start_log(log_file, "app")
    crash_log()
    sys.excepthook = lambda *error: logging.critical("Unexpected error", exc_info=error)

    qt = QApplication(sys.argv)
    qt.setApplicationName(APP_NAME)
    qt.setQuitOnLastWindowClosed(False)
    qt.setStyle("Fusion")
    translator = QTranslator()
    if translator.load(QLocale("ru"), "qtbase", "_", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        qt.installTranslator(translator)

    waiting = tray.token(sys.argv)  # The background program records already and waits for us.
    # A second start only shows the window of the first one, or brings it the recording.
    name = f"{APP_NAME}-{data_dir().as_posix().replace('/', '-').replace(':', '')}"
    for attempt in range(40 if "--updated" in sys.argv else 1):
        socket = QLocalSocket()
        socket.connectToServer(name)
        if not socket.waitForConnected(300):
            break
        if "--updated" not in sys.argv or attempt == 39:
            socket.write(f"handoff {waiting}".encode() if waiting else b"show")
            socket.waitForBytesWritten(500)
            socket.disconnectFromServer()
            return 0
        socket.abort()
        qt.thread().msleep(250)  # The old version is still closing.
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    server.listen(name)

    if not waiting:
        tray.dismiss()  # The icon and the hotkeys are ours now.
    from speechpad.app import App
    from speechpad.ui.window import Interface

    logging.info("%s %s started", APP_NAME, VERSION)
    running = data_dir() / "running"  # Still there at the next start: the program was cut off.
    if running.exists():
        log = logging.getLogger("speechpad")
        log.warning("The last run ended unexpectedly, see crash.log")
    try:
        running.touch()
    except OSError:
        pass  # A full disk.
    watch = Watch(QAbstractEventDispatcher.instance())
    app = App()
    interface = Interface(qt, app)

    def answer(connection) -> None:
        """Do what a second start asks for."""
        words = bytes(connection.readAll().data()).decode("ascii", "replace").split()
        if words[:1] == ["show"]:
            interface.window.show_front()
        elif words[:1] == ["handoff"]:
            interface.join(tray.token([tray.ARGUMENT, *words[1:2]]))

    def arrived() -> None:
        while (connection := server.nextPendingConnection()) is not None:
            connection.readyRead.connect(lambda connection=connection: answer(connection))
            connection.disconnected.connect(connection.deleteLater)
            if connection.bytesAvailable():
                answer(connection)

    server.newConnection.connect(arrived)
    interface.about_to_rest = server.close  # The next SpeechPad must not take this one for a running program.
    qt.aboutToQuit.connect(app.close)
    interface.start(waiting)
    code = qt.exec()
    running.unlink(missing_ok=True)
    logging.info("Closed, frozen %d times", watch.frozen)
    return code


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
