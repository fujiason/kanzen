"""Failed downloads are caught and retried, incomplete volumes say so, and the Library shows what's missing."""
import io

import pytest
from PIL import Image

from kanzen import library, server


def jpg():
    b = io.BytesIO()
    Image.new("RGB", (20, 30), "white").save(b, "JPEG")
    return b.getvalue()


class FakeSite:
    NAME, KEY, PAGE_HEADERS = "Fake", "fake", {}

    def __init__(self, pages=3):
        self.pages = pages

    def chapter_pages(self, cid):
        return [f"https://example.invalid/{cid}/{i}.jpg" for i in range(self.pages)]


def test_an_error_page_is_not_saved_as_a_page(tmp_path, monkeypatch):
    seen = set()

    def fetch(url, **kw):            # page 2 comes back as an error page the first time only
        first = url not in seen
        seen.add(url)
        return b"<html>503 Service Unavailable</html>" if url.endswith("/1.jpg") and first else jpg()

    monkeypatch.setattr(library, "fetch", fetch)
    with pytest.raises(RuntimeError, match="isn't an image"):
        library.download_chapter(tmp_path, {"id": "c1", "name": "Chapter 1"}, FakeSite(), threads=1)
    assert not (tmp_path / "Chapter 1").exists()                     # not marked as done
    assert len(list((tmp_path / "Chapter 1.part").iterdir())) == 2     # the good pages are kept
    assert library.download_chapter(tmp_path, {"id": "c1", "name": "Chapter 1"}, FakeSite(), threads=1) == "3 pages"
    assert len(list((tmp_path / "Chapter 1").iterdir())) == 3


def test_partly_downloaded_volume_is_named_and_marked_incomplete(tmp_path):
    s = {**library.default_settings(), "library": str(tmp_path)}
    sdir = tmp_path / "Demo"
    for n in (1, 2, 3, 4):
        (sdir / f"Chapter {n}").mkdir(parents=True)
    chapters = [{"id": str(n), "name": f"Chapter {n}", "number": float(n)} for n in range(1, 7)]
    st = {"title": "Demo", "authors": "A B", "chapters": chapters,
          "mapping": [{"volume": 1, "start": 1, "end": 3}, {"volume": 2, "start": 4, "end": 6}]}
    p = server.plan(s, st)
    v1, v2 = p["volumes"]
    assert v1["suffix"] == "" and v2["suffix"] == " (incomplete)"
    assert v2["base"].endswith("(incomplete)")
    assert server.incomplete_note(v2, p["local"]) == "not downloaded: Chapter 5, Chapter 6"
    assert server.incomplete_note(v1, p["local"]) == ""


def test_library_status_from_disk_only(tmp_path):
    s = {**library.default_settings(), "library": str(tmp_path)}
    d = tmp_path / "Local Series"
    for n in (1, 2, 4, 5):
        (d / f"Volume {n}" / f"Chapter {n}").mkdir(parents=True)
    for n in (1, 2):
        (d / f"Local Series v{n:02d} - A.cbz").write_bytes(b"x" * 10)
    (d / "Local Series v05 - A (incomplete).cbz").write_bytes(b"x")
    row = next(r for r in server.library_rows(s) if r["folder"] == "Local Series")
    st = row["status"]
    assert st["state"] == "attention" and st["missing"] == [3]
    assert st["not_converted"] == [4] and st["incomplete"] == [5]
    texts = [c["text"] for c in st["chips"]]
    assert "1 volume missing" in texts and "1 not converted" in texts and "1 incomplete" in texts


def test_library_status_against_the_site(tmp_path):
    s = {**library.default_settings(), "library": str(tmp_path)}
    d = tmp_path / "Linked"
    chapters = [{"id": str(n), "name": f"Chapter {n}", "number": float(n)} for n in range(1, 10)]
    for n in (1, 2, 3, 4):
        (d / f"Chapter {n}").mkdir(parents=True)
    library.save_series_state(d, {"source": "weebcentral", "id": "X", "title": "Linked", "authors": "A",
                                  "chapters": chapters, "latest": {"new": 5, "newest": "Chapter 9"},
                                  "mapping": [{"volume": v, "start": 3 * v - 2, "end": 3 * v} for v in (1, 2, 3)]})
    (d / "Linked v01 - A.cbz").write_bytes(b"x")
    st = next(r for r in server.library_rows(s) if r["folder"] == "Linked")["status"]
    assert st["known"] and st["total"] == 3
    assert st["missing"] == [3] and st["partial"] == [2]
    assert {c["kind"] for c in st["chips"]} >= {"warn", "new"}


def test_complete_series(tmp_path):
    s = {**library.default_settings(), "library": str(tmp_path)}
    d = tmp_path / "Done"
    for n in (1, 2):
        (d / f"Volume {n}" / f"Chapter {n}").mkdir(parents=True)
        (d / f"Done v{n:02d} - A.cbz").write_bytes(b"x")
    st = next(r for r in server.library_rows(s) if r["folder"] == "Done")["status"]
    assert st["state"] == "complete" and st["chips"][0]["kind"] == "ok"
