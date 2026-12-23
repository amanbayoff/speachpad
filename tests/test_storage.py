import json
import zipfile
from datetime import date, datetime, timedelta

import pytest

from speechpad import export
from speechpad.config import DEFAULTS, Settings
from speechpad.history import History


def test_settings_survive_damage(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{broken")
    settings = Settings(path)
    assert dict(settings) == DEFAULTS
    settings.change(theme="dark")
    assert Settings(path)["theme"] == "dark"


def test_settings_export_import(tmp_path):
    settings = Settings(tmp_path / "a.json")
    settings.change(dictionary=[{"heard": "a", "write": "b"}], languages=["en"], language="en")
    settings.export_to(str(tmp_path / "copy.json"))
    other = Settings(tmp_path / "b.json")
    other.import_from(str(tmp_path / "copy.json"))
    assert dict(other) == dict(settings)
    (tmp_path / "x.json").write_text(json.dumps({"app": "other"}))
    with pytest.raises(ValueError, match="Неверный"):
        other.import_from(str(tmp_path / "x.json"))


def test_history(tmp_path):
    history = History(tmp_path)
    audio = history.new_audio_path()
    audio.write_bytes(b"x")
    first = history.add("Салом ДУНЁ 100%", "uz", 3, audio)
    history.add("second", "en", 1, None)
    assert [r["id"] for r in history.search("дунё")] == [first]
    assert len(history.search("0%")) == 1
    assert len(history.search("0_")) == 0
    history._db.execute(
        "UPDATE history SET at = ? WHERE id = ?", ((datetime.now() - timedelta(days=8)).isoformat(), first)
    )
    assert len(history.search(since=date.today())) == 1
    history.clean_up(7, 30)
    assert not audio.exists()
    assert len(history.search()) == 2
    history.clean_up(0, 7)
    assert len(history.search()) == 1
    assert history.total_words() == 4
    assert history.words_by_day(7)[-1] == (date.today(), 4)


def test_export(tmp_path):
    words = [("Birinchi", 0.0, 0.5), ("gap.", 0.6, 1.0), ("Keyin", 3.0, 3.4), ("yana", 3.5, 4.0)]
    cues = export.make_cues(words)
    assert [c[2] for c in cues] == ["Birinchi gap.", "Keyin yana"]
    assert export.to_srt(cues).startswith("1\n00:00:00,000 --> 00:00:01,000\nBirinchi gap.\n")
    long = [("so'z", i * 0.4, i * 0.4 + 0.3) for i in range(100)]
    assert all(
        e - s <= export.MAX_CUE_SECONDS and len(t) <= export.MAX_CUE_LETTERS for s, e, t in export.make_cues(long)
    )
    for name in ("a.docx", "a.srt", "a.txt"):
        export.save(str(tmp_path / name), "Ў <b> & \x01\nikki", cues)
    document = zipfile.ZipFile(tmp_path / "a.docx").read("word/document.xml").decode()
    assert "Ў &lt;b&gt; &amp; <" in document
    assert document.count("<w:p>") == 2
