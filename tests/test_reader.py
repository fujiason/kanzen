"""The reader's server side, the first-run setup, and a check that the page's scripts and markup agree."""
import re
import urllib.parse
from pathlib import Path

import pytest

from kanzen import library, server
import page_files
from test_server import call, status_of

STATIC = Path(server.__file__).parent / "static"


# ---------------------------------------------------------------- page sizes
@pytest.mark.parametrize("fmt, kw", [
    ("JPEG", {}), ("JPEG", {"progressive": True}), ("PNG", {}), ("GIF", {}),
    ("WEBP", {}), ("WEBP", {"lossless": True}),
])
def test_image_size_is_read_from_the_header(tmp_path, fmt, kw):
    Image = pytest.importorskip("PIL.Image")
    f = tmp_path / f"p.{fmt.lower()}"
    Image.new("RGB", (321, 123), "white").save(f, fmt, **kw)
    assert library.image_size(f) == (321, 123)


def test_image_size_of_a_jpeg_with_extra_data_before_the_frame(tmp_path):
    Image = pytest.importorskip("PIL.Image")
    f = tmp_path / "p.jpg"
    Image.new("RGB", (640, 960)).save(f, "JPEG", comment=b"x" * 5000)     # a long segment to skip over
    assert library.image_size(f) == (640, 960)


def test_image_size_of_something_else_is_none(tmp_path):
    for name, data in (("a.jpg", b"not a picture"), ("b.png", b""), ("c.jpg", b"\xff\xd8\xff"), ("d.webp", b"RIFF1234WEBPJUNK" + b"\0" * 20)):
        (tmp_path / name).write_bytes(data)
        assert library.image_size(tmp_path / name) is None
    assert library.image_size(tmp_path / "missing.jpg") is None


def test_pages_come_with_sizes_when_asked(app):
    Image = pytest.importorskip("PIL.Image")
    url, lib = app
    d = lib / "Sized Series" / "Chapter 1"
    d.mkdir(parents=True)
    Image.new("RGB", (80, 120)).save(d / "1.jpg")
    Image.new("RGB", (160, 120)).save(d / "2.png")          # a double page
    (d / "3.jpg").write_bytes(b"broken")
    q = urllib.parse.urlencode({"path": str(d), "sizes": 1})
    r = call(url, "pages?" + q)
    assert r["sizes"] == [[80, 120], [160, 120], None] and len(r["pages"]) == 3
    assert "sizes" not in call(url, "pages?" + urllib.parse.urlencode({"path": str(d)}))


# ---------------------------------------------------------------- reader settings
def test_each_layout_keeps_its_own_fit(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "READER_FILE", tmp_path / "reader.json")
    assert library.READER_DEFAULTS["fit"] == "width" and library.READER_DEFAULTS["fit_paged"] == "height"
    v = library.set_reader_prefs("A", {"fit_paged": "original", "fit": "height"})
    assert v["fit_paged"] == "original" and v["fit"] == "height"
    assert library.set_reader_prefs("A", {"fit_paged": "nonsense"})["fit_paged"] == "original"


def test_fullscreen_without_an_app_window_says_so(app):
    url, _ = app
    assert call(url, "fullscreen", {"on": True}) == {"ok": False}       # a browser tab uses its own fullscreen


def test_app_window_fullscreen_keeps_track_of_its_state():
    from kanzen.desktop import Desktop

    class Window:
        toggled = 0

        def toggle_fullscreen(self):
            self.toggled += 1
    d = Desktop()
    d.window = Window()
    assert d.fullscreen(True) is True and d.fullscreen(True) is True and d.window.toggled == 1
    assert d.fullscreen() is False and d.fullscreen(False) is False and d.window.toggled == 2


# ---------------------------------------------------------------- the page
def test_scripts_only_use_elements_that_exist():
    """A renamed id in the markup would only show up as a dead button; catch it here."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'\bid="([\w-]+)"', html))
    ids |= set(re.findall(r'\bid="([\w-]+)"', page_files.app_js() + page_files.read("js/reader.js")))   # and the ones a script makes
    for name in page_files.scripts():
        js = (STATIC / name).read_text(encoding="utf-8")
        used = set(re.findall(r'\$\("#([\w-]+)"\)', js))
        assert used <= ids, f"{name} uses ids missing from index.html: {sorted(used - ids)}"
    symbols = set(re.findall(r'<symbol id="i-([\w-]+)"', html))
    for name in page_files.scripts():
        js = (STATIC / name).read_text(encoding="utf-8")
        assert set(re.findall(r'\bicon\("([\w-]+)"\)', js)) <= symbols


def test_the_page_and_its_scripts_are_served(app):
    url, _ = app
    for path in [""] + page_files.scripts() + page_files.styles():
        assert status_of(url, path, token=False) == 200
