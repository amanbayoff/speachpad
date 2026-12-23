"""Entry script of the packaged program."""

import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from speechpad.__main__ import main

    raise SystemExit(main())
