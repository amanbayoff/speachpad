"""Hostile input: every case here once broke the program or could have."""

import errno
import hashlib
import http.server
import json
import lzma
import threading
import time
import urllib.error

import pytest

from speechpad import net, updater
from speechpad.config import DEFAULTS, Settings
from speechpad.text.commands import DEFAULT_COMMANDS, apply_commands
from speechpad.text.snippets import find

LANGUAGES = ["uz", "ru", "kk"]


@pytest.fixture
def web(tmp_path, monkeypatch):
    """A server under the control of the attacker."""
    monkeypatch.setenv("SPEECHPAD_DATA", str(tmp_path / "data"))
    routes, seen = {}, []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            seen.append(self.path)
            code, headers, body = routes.get(self.path, (404, {}, b""))
            self.send_response(code)
            for item in headers.items():
                self.send_header(*item)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield routes, seen, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.mark.parametrize(
    "content",
    [
        b"\xff\xfe\x00",
        b"[" * 200_000,
        b"null",
        b'{"app":"SpeechPad","settings":7}',
        b" " * (6 << 20),
    ],
)
def test_hostile_settings_file(tmp_path, content):
    path = tmp_path / "settings.json"
    path.write_bytes(content)
    assert dict(Settings(path)) == DEFAULTS
    path.write_bytes(content)
    with pytest.raises(ValueError):
        Settings(tmp_path / "other.json").import_from(str(path))


@pytest.mark.parametrize(
    "bad",
    [
        {"languages": [{}]},
        {"languages": [[]]},
        {"languages": ["uz"] * 50},
        {"device": [1]},
        {"dictionary": [{}] * 3000},
        {"snippets": [{"phrase": "a"}]},
        {"snippets": [{"phrase": "a", "text": 1}]},
        {"snippets": [{"phrase": "a", "text": "b" * 5001}]},
        {"snippets": [{"phrase": "a" * 101, "text": "b"}]},
        {"snippets": [{"phrase": "a", "text": "b"}] * 201},
    ],
)
def test_hostile_settings_values(tmp_path, bad):
    path = tmp_path / "x.json"
    path.write_text(json.dumps({"app": "SpeechPad", "settings": bad}))
    settings = Settings(tmp_path / "settings.json")
    settings.import_from(str(path))
    assert dict(settings) == DEFAULTS


def test_damaged_settings_are_kept_aside(tmp_path):
    (tmp_path / "settings.json").write_text("{my dictionary")
    Settings(tmp_path / "settings.json")
    assert (tmp_path / "settings.damaged.json").read_text() == "{my dictionary"


@pytest.mark.parametrize("text", ["nuqta , . " * 20_000, "a" + " ," * 30_000 + "b", " " * 60_000 + "x"])
def test_long_text_is_not_slow(text):
    began = time.monotonic()
    apply_commands(text, DEFAULT_COMMANDS, LANGUAGES, True)
    assert time.monotonic() - began < 3


def test_control_characters_of_an_imported_snippet_are_dropped():
    # A zero cut the text in the Windows clipboard, and then the clipboard of the person was not given back.
    rows = [{"phrase": "a", "text": "one\0two\x1b[2J\x08\r\nthree\tfour\ud800"}]
    assert find("A.", rows) == "onetwo[2J\nthree\tfour"
    assert find("a", [{"phrase": "a", "text": "\0"}]) is None


def test_full_list_of_snippets_fits_into_the_settings_file(tmp_path):
    settings = Settings(tmp_path / "settings.json")
    settings.change(snippets=[{"phrase": f"{i}" + "ғ" * 90, "text": "ғ" * 5000} for i in range(200)])
    assert len(Settings(settings.path)["snippets"]) == 200


def test_snippets_are_not_slow():
    rows = [{"phrase": f"{i} " + "a'" * 48, "text": "b"} for i in range(200)]
    began = time.monotonic()
    find("манзил " * 20_000, rows)
    find("манзил'" * 28, rows)
    assert time.monotonic() - began < 1


def _entry(data, url, **changes):
    packed = lzma.compress(data)
    info = {
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        "packed": len(packed),
        "packed_sha256": hashlib.sha256(packed).hexdigest(),
        "url": url,
    }
    return packed, {**info, **changes}


def test_decompression_bomb(web, tmp_path):
    routes, _, url = web
    packed, info = _entry(bytes(50 << 20), f"{url}/z", size=10)
    routes["/z"] = 200, {}, packed
    routes["/m"] = 200, {}, json.dumps({"version": "9.0", "notes": {}, "files": {"a": info}}).encode()
    update = updater.check(tmp_path, f"{url}/m", "1.0.0")
    with pytest.raises(net.DownloadError):
        updater.download(update)
    assert len(updater._unpack(lzma.compress(b"good"), 4)) == 4


@pytest.mark.parametrize(
    "change",
    [
        {"packed_sha256": "../../evil"},
        {"sha256": "x"},
        {"size": -1},
        {"size": 1 << 40},
        {"packed": "1"},
    ],
)
def test_hostile_manifest_entry(web, tmp_path, change):
    routes, _, url = web
    _, info = _entry(b"x", f"{url}/z", **change)
    routes["/m"] = 200, {}, json.dumps({"version": "9.0", "notes": {}, "files": {"a": info}}).encode()
    with pytest.raises(ValueError):
        updater.check(tmp_path, f"{url}/m", "1.0.0")


@pytest.mark.parametrize("version", ["../../x", "9", 9, "9.0\n", ""])
def test_hostile_version(web, tmp_path, version):
    routes, _, url = web
    routes["/m"] = 200, {}, json.dumps({"version": version, "notes": {}, "files": {}}).encode()
    with pytest.raises(ValueError):
        updater.check(tmp_path, f"{url}/m", "1.0.0")


def test_older_version_is_refused(web, tmp_path):
    routes, _, url = web
    routes["/m"] = 200, {}, json.dumps({"version": "1.0.0", "notes": {}, "files": {}}).encode()
    assert updater.check(tmp_path, f"{url}/m", "1.0.1") is None


def test_insecure_addresses(web):
    routes, seen, url = web
    routes["/r"] = 302, {"Location": "http://example.com/x"}, b""
    for address in ("http://example.com/x", "file:///etc/passwd", "ftp://example.com/x", f"{url}/r"):
        with pytest.raises(urllib.error.URLError, match="nsecure"):
            net.open_url(address)
    assert seen == ["/r"]


def test_test_address_cannot_point_outside(monkeypatch):
    asked = []
    monkeypatch.setenv("SPEECHPAD_UPDATE_URL", "https://evil.example/manifest.json")
    monkeypatch.setattr(net, "open_url", lambda url: asked.append(url) or (_ for _ in ()).throw(OSError()))
    with pytest.raises(OSError):
        updater.check(None)
    assert asked == [updater.MANIFEST_URL]


def test_full_disk_is_reported_at_once(monkeypatch, tmp_path):
    def full(*_):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(net, "_receive", full)
    with pytest.raises(net.DownloadError, match="место"):
        net.fetch(["https://x"], tmp_path / "f", "0" * 64, 5)


def test_playlist_cannot_reach_the_network(web, tmp_path):
    from speechpad.engine import media

    _, seen, url = web
    playlist = tmp_path / "list.m3u8"
    playlist.write_text(f"#EXTM3U\n#EXT-X-TARGETDURATION:9\n#EXTINF:9,\n{url}/x.ts\n#EXT-X-ENDLIST\n")
    for call in (media.duration, lambda path: list(media.decode(path))):
        try:
            call(str(playlist))
        except Exception:  # Any error is fine, a request is not.
            pass
    assert seen == []


def test_damaged_history_starts_anew(tmp_path):
    from speechpad.history import History

    (tmp_path / "history.db").write_bytes(b"garbage" * 1000)
    history = History(tmp_path)
    history.add("text", "en", 1, None)
    assert len(history.search()) == 1
    assert (tmp_path / "history.damaged.db").read_bytes() == b"garbage" * 1000


def test_deleted_text_leaves_the_disk(tmp_path):
    from speechpad.history import History

    history = History(tmp_path)
    history.delete(history.add("SECRET-PHRASE " * 50, "en", 1, None))
    history.close()
    assert not any(b"SECRET-PHRASE" in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
