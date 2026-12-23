"""Where the app keeps its files."""

import os
from pathlib import Path

from speechpad import APP_NAME


def data_dir() -> Path:
    """Folder for settings, history and the log. `SPEECHPAD_DATA` overrides it for tests."""
    base = os.environ.get("SPEECHPAD_DATA")
    folder = Path(base) if base else Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / APP_NAME
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def models_folder() -> Path:
    """Folder of the downloaded model. It is outside the program, so updates never touch it."""
    override = os.environ.get("SPEECHPAD_MODELS")
    return Path(override) if override else data_dir() / "models"


def cuda_folder() -> Path:
    """Folder with the downloaded CUDA libraries."""
    return models_folder() / "cuda"


def assets() -> Path:
    """Folder with the small files that ship with the program."""
    return Path(__file__).parent / "assets"
