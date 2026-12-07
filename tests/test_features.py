"""Library sorting and filters, and the reader's newer settings: wheel, brightness, warmth, page grid."""
import re
import time

import page_files
from kanzen import library


def test_new_reader_settings_are_kept_within_bounds(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "READER_FILE", tmp_path / "reader.json")
    d = library.reader_prefs("A")
    assert d["wheel_turns"] is False and d["brightness"] == 100 and d["warmth"] == 0   # pages as they are, wheel scrolls
    v = library.set_reader_prefs("A", {"wheel_turns": "true", "brightness": 9999, "warmth": -5})
    assert v["wheel_turns"] is True and v["brightness"] == 150 and v["warmth"] == 0
    v = library.set_reader_prefs("A", {"wheel_turns": "false", "brightness": "dim", "warmth": 40})
    assert v["wheel_turns"] is False and v["brightness"] == 100 and v["warmth"] == 40
    assert library.set_reader_prefs("A", {"brightness": 10})["brightness"] == 50


def test_each_series_says_when_it_was_added(tmp_path):
    lib = tmp_path / "lib"
    (lib / "Older" / "Chapter 1").mkdir(parents=True)
    before = int(time.time()) - 5
    (lib / "Newer" / "Chapter 1").mkdir(parents=True)
    rows = {r["folder"]: r for r in library.library_overview({**library.default_settings(), "library": str(lib)})}
    assert all(isinstance(r["added"], int) and r["added"] >= before for r in rows.values())


def test_the_page_knows_every_reader_setting_the_server_keeps():
    js = page_files.read("js/reader.js")
    for key in library.READER_DEFAULTS:
        assert re.search(rf"\bv\.{key}\b|\b{key}:", js), f"the reader page never uses {key}"


def test_library_sorts_and_filters_in_the_page_match_the_menus():
    html, js = page_files.read("index.html"), page_files.read("js/library.js")
    sorts = re.findall(r'<option value="(\w+)">Sort:', html)
    assert "added" in sorts and all(re.search(rf"\b{s}: \(a, b\)", js) for s in sorts)
    show = re.search(r'<select id="libShow".*?</select>', html, re.S).group(0)
    for v in re.findall(r'<option value="(\w+)"', show):
        assert v in ("attention", "complete") or re.search(rf"\b{v}: ", js), f"the status {v} isn't filtered"


def test_the_new_reader_keys_are_listed_and_handled():
    js = page_files.read("js/reader.js")
    for key, action in (("G", "toggleGrid()"), ("D", "flipDirection()")):
        assert f'["{key}", ' in js and f'k === "{key}") {action}' in js.replace('k === "' + key.lower() + '" || ', "")
