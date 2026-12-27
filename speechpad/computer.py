"""How strong this computer is. Only new settings and the engine ask; a choice of the person is never changed."""

import os

import psutil

LITTLE_MEMORY = 4.5 * 2**30  # A computer sold with 4 GB is below this.
SPARE_MEMORY = 2 * 2**30  # Free memory that allows the light model to work twice as fast with 0.5 GB more.


def total_memory() -> int:
    """Bytes of memory in this computer."""
    return psutil.virtual_memory().total


def little_memory() -> bool:
    """Whether the model would push other programs out of the memory."""
    return total_memory() < LITTLE_MEMORY


def cores() -> int:
    """Physical cores."""
    return psutil.cpu_count(logical=False) or psutil.cpu_count() or 2


def spare_memory() -> bool:
    """Whether half a gigabyte more is not missed by anybody. The variable is for the tests of the other case."""
    if os.environ.get("SPEECHPAD_LITTLE_MEMORY"):
        return False
    return not little_memory() and psutil.virtual_memory().available > SPARE_MEMORY


def weak_defaults() -> dict:
    """Settings that a new installation on a weak computer starts with."""
    result = {}
    if little_memory():
        result["unload_minutes"] = 5
    if little_memory() or cores() <= 2:
        result["preview"] = False  # It recognises the same speech again and again while the person speaks.
    return result
