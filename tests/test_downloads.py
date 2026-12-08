"""A whole Get run against a fake site: flaky pages are retried, and a chapter that never arrives
keeps its volume from being converted, while the other volumes still get their books."""
import io
import types

import pytest
from PIL import Image

from kanzen import library, server, sources


def jpg(n):
    b = io.BytesIO()
    Image.new("RGB", (600, 900), (255, 255 - n * 20 % 255, 255)).save(b, "JPEG")
    return b.getvalue()


@pytest.fixture
def site(monkeypatch, tmp_path):
    fake = types.SimpleNamespace(KEY="fake", NAME="Fake site", HOME="https://example.invalid", PAGE_HEADERS={},
                                 chapter_pages=lambda cid: [f"https://example.invalid/{cid}/{i}.jpg" for i in range(3)])
    monkeypatch.setitem(sources.SOURCES, "fake", fake)
    monkeypatch.setattr(server.Job, "sleep", lambda self, s: not self.cancelled)   # no real waiting between retries
    monkeypatch.setattr(server, "submit", lambda title, fn: server.Job(title, fn))   # run here, not in the worker
    state = {"bad": {}, "fetched": []}

    def fetch(url, **kw):
        state["fetched"].append(url)
        left = state["bad"].get(url, 0)
        if left:                                     # this page fails `left` more times
            state["bad"][url] = left - 1
            raise OSError("connection reset (test)")
        return jpg(len(state["fetched"]))

    monkeypatch.setattr(library, "fetch", fetch)
    settings = {**library.default_settings(), "library": str(tmp_path), "request_delay": 0, "download_threads": 2,
                "sites": ["fake"]}
    st = {"source": "fake", "id": "S1", "title": "Fake Series", "authors": "A",
          "chapters": [{"id": f"c{n}", "name": f"Chapter {n}", "number": float(n)} for n in range(1, 5)],
          "mapping": [{"volume": 1, "start": 1, "end": 2}, {"volume": 2, "start": 3, "end": 4}]}
    return settings, st, state


def run(settings, st, actions=("download", "organize", "convert")):
    j = server.run_pipeline(settings, st, list(actions), [1, 2], [])
    server.run_job(j)                    # what the worker does
    return j


def test_flaky_pages_are_retried_until_they_arrive(site):
    settings, st, state = site
    state["bad"]["https://example.invalid/c2/1.jpg"] = 4      # fails the first 3 tries and the first retry pass
    j = run(settings, st, ["download"])
    assert j.status == "done", "\n".join(j.lines)
    assert any("trying 1 failed chapter once more" in ln for ln in j.lines)
    sdir = library.series_dir(settings, "Fake Series")
    assert sorted(library.scan_series(sdir)) == [f"Chapter {n}" for n in range(1, 5)]
    assert len(list((sdir / "Chapter 2").iterdir())) == 3


def test_a_chapter_that_never_arrives_blocks_only_its_volume(site):
    settings, st, state = site
    state["bad"]["https://example.invalid/c3/0.jpg"] = 99      # never works
    j = run(settings, st)
    assert j.status == "error" and "Chapter 3" in j.lines[-1] and "Try again later" in j.lines[-1]
    assert any("skip v02: Chapter 3 didn't download" in ln for ln in j.lines)
    sdir = library.series_dir(settings, "Fake Series")
    books = library.list_books(sdir)
    assert books == ["Fake Series v01 - A.cbz"]                # volume 1 made, volume 2 held back
    assert (sdir / "Chapter 3.part").is_dir()                  # its good pages are kept for next time

    state["bad"].clear()                                        # the site works again: a rerun finishes the job
    j = run(settings, st)
    assert j.status == "done", "\n".join(j.lines)
    assert library.list_books(sdir) == ["Fake Series v01 - A.cbz", "Fake Series v02 - A.cbz"]
    assert not (sdir / "Chapter 3.part").exists()
