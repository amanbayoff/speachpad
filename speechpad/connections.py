"""The services and models that the person has connected. The keys lie in the Windows Credential Manager, one for each."""

import logging
import secrets
from urllib.parse import urlsplit

from speechpad import ai
from speechpad.i18n import tr
from speechpad.win import secret

log = logging.getLogger(__name__)
MOST = 20
FIRST = "c1"  # What versions before 1.6.0 had as the only one.
DEFAULT_URL = "http://127.0.0.1:11434/v1"
# The name, the address and an example of a model. The last one is any service that speaks like OpenAI.
TEMPLATES = [
    ("OpenAI", "https://api.openai.com/v1", "gpt-4o-mini"),
    ("Ollama", DEFAULT_URL, "gemma3"),
    ("", "https://", ""),
]


def from_old(url: str, model: str, prompt: str) -> dict:
    """Return the connection of a version before 1.6.0."""
    known = {address: name for name, address, _ in TEMPLATES if name}
    try:
        name = known.get(url) or urlsplit(url).hostname or url
    except ValueError:
        name = url
    return {"id": FIRST, "name": (name or "AI")[:80], "url": url, "model": model, "prompt": prompt}


def new_id(settings: dict) -> str:
    """Return a name that was never used: a key of a deleted connection must not come back."""
    while (name := "c" + secrets.token_hex(4)) in {c["id"] for c in settings["ai_connections"]}:
        pass
    return name


def find(settings: dict, name: str) -> dict | None:
    """Return a connection by its id."""
    return next((c for c in settings["ai_connections"] if c["id"] == name), None)


def main(settings: dict) -> dict | None:
    """Return the connection that is used when an action has no other one."""
    return find(settings, settings["ai_main"])


def chosen_for(settings: dict, action: str) -> str:
    """Return the id of the connection that the person has chosen for one action, or nothing."""
    return next((row["connection"] for row in settings["ai_links"] if row["action"] == action), "")


def for_action(settings: dict, action: str) -> dict | None:
    """Return the connection of an action. When its own one was deleted there is none: a person has to choose again."""
    own = chosen_for(settings, action)
    return find(settings, own) if own else main(settings)


def link(app, action: str, name: str) -> None:
    """Give an action a connection of its own. Without a name it uses the main one."""
    rows = [row for row in app.settings["ai_links"] if row["action"] != action]
    app.change(ai_links=[*rows, *([{"action": action, "connection": name}] if name else [])])


def usable(connection: dict | None) -> bool:
    """Whether a request can be sent."""
    if not connection or not connection["model"].strip():
        return False
    try:
        ai.address(connection["url"])
    except ai.AiError:
        return False
    return True


def place(connection: dict) -> str:
    """Say where the texts go."""
    if ai.is_local(connection["url"]):
        return tr("на этом компьютере")
    try:
        return urlsplit(ai.address(connection["url"])).hostname or ""
    except ai.AiError:
        return ""


# Keys ------------------------------------------------------------------------------------------------


def key_of(connection: dict) -> str:
    """Return the key, but only for the address it was saved for."""
    value, owner = secret.load(connection["id"])
    try:
        return value if value and owner == ai.origin(connection["url"]) else ""
    except ai.AiError:
        return ""


def save_key(connection: dict, value: str) -> bool:
    """Store a key for the address of the connection. An empty one deletes it."""
    try:
        return secret.save(value, connection["id"], ai.origin(connection["url"]) if value else "")
    except ai.AiError:
        return False


def drop_key(name: str) -> None:
    """Delete the key of a connection."""
    secret.save("", name)
    if name == FIRST:  # In case that it could not be moved.
        secret.save("")


def move_old_key(settings: dict) -> None:
    """Give the only key of older versions to the first connection.

    The old place is emptied only after the new one was read back, so an interruption at any moment loses nothing.
    """
    first = find(settings, FIRST)
    if first is None:
        return
    old, _ = secret.load()
    if not old:
        return
    there, _ = secret.load(FIRST)
    if not there and not save_key(first, old):
        return
    if secret.load(FIRST)[0]:
        secret.save("")
        log.info("The key was moved to the first connection")
