"""What the app gives to a new process. The app itself never imports the modules that do the work (NumPy, ONNX)."""


def engine(*args) -> None:
    """The recognition process."""
    from speechpad.engine.worker import main

    main(*args)


def listener(*args) -> None:
    """The process that waits for the wake phrase."""
    from speechpad.engine.listener import main

    main(*args)
