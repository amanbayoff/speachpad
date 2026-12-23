import http.server
import json
import threading

import pytest

from speechpad import net, packs, updater

DATA = bytes(range(256)) * 4000


class Handler(http.server.SimpleHTTPRequestHandler):
    """Serves a folder with ranges and can drop the first connections."""

    drops = 0
    requests: list = []

    def do_GET(self):  # noqa: N802
        body = open(self.translate_path(self.path), "rb").read()
        start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
        type(self).requests.append((self.path, start))
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(body) - start))
        self.end_headers()
        if type(self).drops:
            type(self).drops -= 1
            self.wfile.write(body[start : start + 300_000])
            self.connection.close()
            return
        self.wfile.write(body[start:])

    def log_message(self, *_):
        pass


@pytest.fixture
def server(tmp_path):
    Handler.drops, Handler.requests = 0, []
    folder = tmp_path / "web"
    folder.mkdir()
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lambda *a: Handler(*a, directory=str(folder)))
    threading.Thread(target=web.serve_forever, daemon=True).start()
    yield folder, f"http://127.0.0.1:{web.server_port}"
    web.shutdown()


def _sum(path):
    return net.sha256(path)


def test_download_continues_after_a_drop(server, tmp_path):
    folder, url = server
    (folder / "a.bin").write_bytes(DATA)
    Handler.drops = 2
    net.fetch([f"{url}/a.bin"], tmp_path / "a.bin", _sum(folder / "a.bin"), len(DATA))
    assert (tmp_path / "a.bin").read_bytes() == DATA
    assert [start > 0 for _, start in Handler.requests] == [False, True, True]


def test_second_address_and_damaged_file(server, tmp_path):
    folder, url = server
    (folder / "bad").write_bytes(b"x" * len(DATA))
    (folder / "good").write_bytes(DATA)
    net.fetch([f"{url}/bad", f"{url}/good"], tmp_path / "f", _sum(folder / "good"), len(DATA))
    assert (tmp_path / "f").read_bytes() == DATA
    with pytest.raises(net.DownloadError):
        net.fetch([f"{url}/bad"], tmp_path / "g", _sum(folder / "good"), len(DATA), attempts=2)
    assert not (tmp_path / "g").exists()


def test_cancel_keeps_the_part(server, tmp_path):
    folder, url = server
    (folder / "a").write_bytes(DATA)
    stop = threading.Event()
    with pytest.raises(net.Cancelled):
        net.fetch([f"{url}/a"], tmp_path / "a", _sum(folder / "a"), len(DATA), lambda _: stop.set(), stop)
    assert 0 < (tmp_path / "a.part").stat().st_size < len(DATA)


def test_pack_with_archive(server, tmp_path, monkeypatch):
    import zipfile

    folder, url = server
    monkeypatch.setenv("SPEECHPAD_MODELS", str(tmp_path / "models"))
    with zipfile.ZipFile(folder / "w.whl", "w") as wheel:
        wheel.writestr("a/bin/x.dll", b"dll")
        wheel.writestr("a/bin/unused.dll", b"no")
    (folder / "m.onnx").write_bytes(DATA)
    items = tuple(
        packs.Item(n, (folder / n).stat().st_size, _sum(folder / n), (f"{url}/{n}",), m)
        for n, m in (("w.whl", ("a/bin/x.dll",)), ("m.onnx", ()))
    )
    pack = packs.Pack("test", "1", "Test", items)
    seen = []
    packs.install(pack, lambda done, total: seen.append(done / total))
    assert packs.installed(pack)
    assert not packs.installed(packs.Pack("test", "2", "Test", items))
    assert sorted(p.name for p in (tmp_path / "models").rglob("*") if p.is_file()) == ["m.onnx", "test.ok", "x.dll"]
    assert seen == sorted(seen)
    assert seen[-1] == 1
    packs.remove(pack)
    assert not packs.installed(pack)


@pytest.fixture
def release(server, tmp_path, monkeypatch):
    """Two program versions: one file changed, one added, one removed, one the same."""
    import sys

    sys.path.insert(0, "scripts")
    import make_manifest

    folder, url = server
    monkeypatch.setenv("SPEECHPAD_DATA", str(tmp_path / "data"))
    old, new = tmp_path / "old", tmp_path / "new"
    for program, files in (
        (old, {"app.exe": b"1" * 900, "lib/same.dll": DATA, "lib/gone.dll": b"g"}),
        (new, {"app.exe": b"2" * 900, "lib/same.dll": DATA, "lib/more/added.dll": b"a"}),
    ):
        for name, data in files.items():
            (program / name).parent.mkdir(parents=True, exist_ok=True)
            (program / name).write_bytes(data)
    make_manifest.main(old, tmp_path / "r1", f"{url}/r1", None)
    make_manifest.main(new, folder / "r2", f"{url}/r2", tmp_path / "r1/manifest.json")
    (old / "user-extra.dll").write_bytes(b"keep")
    return old, new, folder / "r2", f"{url}/r2/manifest.json"


def test_update_downloads_only_the_difference(release):
    old, new, web, url = release
    update = updater.check(old, url, current="0.9.0")
    assert set(update.changed) == {"app.exe", "lib/more/added.dll", "files.json"}
    assert update.removed == ["lib/gone.dll"]
    assert all(updater.version_key(v) > (0, 9, 0) for v in update.notes)
    assert updater.changes_since({"1.1": ["b"], "1.0": ["a"]}, "1.0") == {"1.1": ["b"]}
    same = json.loads((web / "manifest.json").read_text())["files"]["lib/same.dll"]
    assert "/r1/" in same["url"]
    staging = updater.download(update)
    updater.apply(old, staging, update)
    updater.clean_up(old)
    after = {p.relative_to(old).as_posix(): p.read_bytes() for p in old.rglob("*") if p.is_file()}
    expected = {p.relative_to(new).as_posix(): p.read_bytes() for p in new.rglob("*") if p.is_file()}
    assert after == {**expected, "user-extra.dll": b"keep"}
    assert updater.check(old, url, current=updater.VERSION) is None


def test_power_failure_is_undone_at_the_next_start(release, monkeypatch):
    from speechpad import recovery

    old, _, _, url = release
    before = {p: p.read_bytes() for p in old.rglob("*") if p.is_file()}
    update = updater.check(old, url, current="0.9.0")
    staging = updater.download(update)
    real, calls = updater.os.replace, []

    def replace(*names):
        calls.append(names)
        if len(calls) == 4:
            raise SystemExit("power off")
        real(*names)

    with monkeypatch.context() as patch:
        patch.setattr(updater.os, "replace", replace)
        with pytest.raises(SystemExit):
            updater.apply(old, staging, update)
    assert recovery.recover(old)
    updater.clean_up(old)
    after = {p: p.read_bytes() for p in old.rglob("*") if p.is_file()}
    assert {p: after.get(p) for p in before} == before
    assert not recovery.recover(old)


def test_failed_update_is_undone(release, monkeypatch):
    old, _, _, url = release
    before = {p: p.read_bytes() for p in old.rglob("*") if p.is_file()}
    update = updater.check(old, url, current="0.9.0")
    staging = updater.download(update)
    (staging / "lib/more/added.dll").unlink()
    with pytest.raises(OSError):
        updater.apply(old, staging, update)
    assert {p: p.read_bytes() for p in old.rglob("*") if p.is_file()} == before


@pytest.mark.parametrize("name", ["../x", "/x", "C:/x", "a\\..\\x", "a:stream", "NUL", "x/con.dll", "a. ", "a//b", ""])
def test_unsafe_names(name):
    assert not updater._safe(name)
