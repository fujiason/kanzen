"""Fixes from the first outside review of the branch: one test per behaviour."""
import json
import os
import tempfile
import threading
import urllib.error
import urllib.parse
import uuid
import zipfile
from pathlib import Path

import pytest

from kanzen import kcc, library, net, paths, server, sources, volumes
from test_server import call, page, status_of, wait_job
import page_files
from page_files import app_css, app_js


def chapter_folder(d, pages=2):
    d.mkdir(parents=True)
    for n in range(1, pages + 1):
        page(d / f"{n:02d}.jpg", n)
    return d


# ---------------------------------------------------------------- A1: conversions don't share temp folders
def test_a_conversion_leaves_other_kcc_temp_folders_alone(tmp_path, monkeypatch):
    """KCC deletes every KCC-* folder in the temp folder when it starts. Each run now has a temp folder of its
    own, so a conversion running somewhere else (its KCC-* work folder) survives."""
    sentinel = Path(tempfile.gettempdir()) / f"KCC-sentinel-{uuid.uuid4().hex}"
    sentinel.mkdir()
    (sentinel / "page.jpg").write_bytes(b"someone else's work")
    made = []
    real = tempfile.mkdtemp

    def mkdtemp(*a, **k):
        made.append(real(*a, **k))
        return made[-1]
    monkeypatch.setattr(kcc.tempfile, "mkdtemp", mkdtemp)
    try:
        chapter_folder(tmp_path / "Volume 1" / "Chapter 1")
        files = kcc.convert(kcc.command({}), tmp_path / "Volume 1", tmp_path / "Book", {"profile": "KPW6", "format": "CBZ"},
                            log=lambda m: None)
        assert [f.name for f in files] == ["Book.cbz"]
        assert (sentinel / "page.jpg").read_bytes() == b"someone else's work"
        assert made and not any(os.path.exists(d) for d in made)        # its own temp folder is gone afterwards
    finally:
        import shutil
        shutil.rmtree(sentinel, ignore_errors=True)


# ---------------------------------------------------------------- A2: nothing from a library file runs in the page
HOSTILE = '<img src=x onerror="fetch(\'/api/settings\')">'


def test_a_hostile_series_file_reaches_the_page_as_plain_numbers(app):
    url, lib = app
    d = lib / "Hostile Series"
    (d / "Chapter 1").mkdir(parents=True)
    (d / library.SERIES_FILE).write_text(json.dumps({
        "source": "weebcentral", "id": "x", "title": "Hostile Series",
        "latest": {"new": HOSTILE, "online": HOSTILE, "checked": HOSTILE, "newest": 7}}), encoding="utf-8")
    row = next(r for r in call(url, "library") if r["folder"] == d.name)
    assert row["latest"] == {"new": 0, "online": 0, "checked": 0, "newest": "7"}
    assert library.clean_latest({"new": "3", "extra": HOSTILE}) == {"new": 3}
    assert library.clean_latest(HOSTILE) == {} and library.clean_latest(None) == {}
    (d / library.SERIES_FILE).write_text(json.dumps([HOSTILE]), encoding="utf-8")       # not even an object
    assert library.load_series_state(d) is None
    assert any(r["folder"] == d.name for r in call(url, "library"))


def test_the_page_only_runs_its_own_script_files(app):
    import re
    import urllib.request
    url, lib = app
    with urllib.request.urlopen(url) as r:
        csp, html = r.headers["Content-Security-Policy"], r.read().decode("utf-8")
    rules = {p.split()[0]: p.split()[1:] for p in csp.split(";") if p.strip()}
    assert rules["script-src"] == ["'self'"] and rules["object-src"] == ["'none'"] and rules["connect-src"] == ["'self'"]
    assert rules["frame-ancestors"] == ["'none'"] and rules["base-uri"] == ["'none'"]
    # so the page itself must not depend on anything the policy forbids
    assert not re.search(r"<script(?![^>]*\bsrc=)", html) and not re.search(r"\son[a-z]+\s*=", html)
    assert not re.search(r"""(src|href)=["'](https?:)?//""", html)
    for name in page_files.scripts():
        js = (paths.STATIC / name).read_text(encoding="utf-8")
        assert not re.search(r"\beval\(|new Function\(|\son[a-z]+=\\?[\"'$]", js), name


def test_the_converter_program_cannot_be_pointed_at_just_anything(app, tmp_path, monkeypatch):
    url, lib = app
    notepad = tmp_path / "notepad.exe"
    notepad.write_bytes(b"MZ")
    kcc_exe = tmp_path / "kcc-c2e.exe"
    kcc_exe.write_bytes(b"MZ")
    assert status_of(url, "api/settings", body={"kcc_path": str(notepad)}) == 400            # not a kcc program
    assert status_of(url, "api/settings", body={"kcc_path": str(tmp_path / "kcc-gone.exe")}) == 400   # not there
    assert call(url, "settings")["kcc_path"] == ""
    try:
        # in a browser tab there is no file picker: the name rule alone decides
        assert call(url, "settings", {"kcc_path": f'"{kcc_exe}"'})["kcc_path"] == str(kcc_exe)
        assert call(url, "settings", {"kcc_path": str(kcc_exe), "theme": "dark"})["theme"] == "dark"   # unchanged: fine
        assert call(url, "settings", {"kcc_path": ""})["kcc_path"] == ""

        class Window:                       # in the app window, it must also come from the file picker
            def dialog(self, kind, multiple, types, start):
                return [str(kcc_exe)]
        monkeypatch.setattr(server, "DESKTOP", Window())
        monkeypatch.setattr(server, "PICKED", set())
        assert status_of(url, "api/settings", body={"kcc_path": str(kcc_exe)}) == 400
        assert call(url, "dialog", {"kind": "folder"})["paths"] == [str(kcc_exe)]            # a folder pick doesn't count
        assert status_of(url, "api/settings", body={"kcc_path": str(kcc_exe)}) == 400
        assert call(url, "dialog", {"kind": "file"})["paths"] == [str(kcc_exe)]
        assert call(url, "settings", {"kcc_path": str(kcc_exe)})["kcc_path"] == str(kcc_exe)
    finally:
        call(url, "settings", {"kcc_path": "", "theme": "auto"})


# ---------------------------------------------------------------- A3: saving and reading at the same time
@pytest.fixture
def own_data(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(library, "LEGACY_SETTINGS", tmp_path / "legacy-settings.json")
    monkeypatch.setattr(library, "PROGRESS_FILE", tmp_path / "reading.json")
    monkeypatch.setattr(library, "READER_FILE", tmp_path / "reader.json")
    monkeypatch.setattr(library, "hakuneko_dir", lambda: None)
    return tmp_path


def test_reads_and_saves_at_once_never_fail_or_fall_back_to_defaults(own_data):
    """On Windows a save failed with 'access denied' while another thread was reading the file, and a read
    during a save came back with the default settings (the wrong library)."""
    library.save_settings({**library.default_settings(), "library": str(own_data / "My Library")})
    errors, wrong, stop = [], [], threading.Event()

    def read():
        while not stop.is_set():
            try:
                if library.load_settings()["library"] != str(own_data / "My Library"):
                    wrong.append(1)
                library.get_progress("S")
            except Exception as e:  # noqa: BLE001
                errors.append(e)

    def write(i):
        try:
            for n in range(25):
                library.update_settings({"kcc_opts": {f"o{i}": n}})
                library.set_progress(f"S{i}", f"Chapter {n}", n, 100)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    readers = [threading.Thread(target=read) for _ in range(4)]
    writers = [threading.Thread(target=write, args=(i,)) for i in range(6)]
    [t.start() for t in readers + writers]
    [t.join() for t in writers]
    stop.set()
    [t.join() for t in readers]
    assert not errors and not wrong
    assert all(library.load_settings()["kcc_opts"][f"o{i}"] == 24 for i in range(6))
    assert all(library.get_progress(f"S{i}")["chapter"] == "Chapter 24" for i in range(6))
    assert sorted(f.name for f in own_data.iterdir()) == ["reading.json", "settings.json"]   # no .tmp, no .unreadable


def test_a_file_that_is_briefly_locked_is_tried_again(own_data, monkeypatch):
    library.save_settings({**library.default_settings(), "library": "D:/Manga"})
    real_replace, real_read, fails = library.os.replace, library.Path.read_text, {"replace": 3, "read": 3}

    def replace(a, b):
        if fails["replace"]:
            fails["replace"] -= 1
            raise PermissionError(13, "Access is denied")
        return real_replace(a, b)

    def read_text(self, *a, **k):
        if self.name == "settings.json" and fails["read"]:
            fails["read"] -= 1
            raise PermissionError(13, "Permission denied")
        return real_read(self, *a, **k)
    monkeypatch.setattr(library.os, "replace", replace)
    monkeypatch.setattr(library.Path, "read_text", read_text)
    monkeypatch.setattr(library.time, "sleep", lambda s: None)
    assert library.update_settings({"theme": "dark"})["library"] == "D:/Manga"
    assert fails == {"replace": 0, "read": 0}
    # locked for good: an error, never the defaults, and nothing is saved over the real file
    fails["read"] = 10 ** 6
    with pytest.raises(PermissionError):
        library.load_settings()
    with pytest.raises(PermissionError):
        library.update_settings({"theme": "light"})
    fails["read"] = 0
    assert library.load_settings()["theme"] == "dark" and not list(own_data.glob("*.tmp"))
    assert not (own_data / "settings.unreadable.json").exists()


def test_a_damaged_reading_file_is_kept_not_written_over(own_data):
    """One unreadable reading.json used to be replaced by a file holding only the page being saved."""
    for f, save in ((library.PROGRESS_FILE, lambda: library.set_progress("S", "Chapter 2", 1, 9)),
                    (library.READER_FILE, lambda: library.set_reader_prefs("S", {"mode": "single"}))):
        f.write_text('{"Blue Box": {"chapter": "Chapter 100", "page": 3', encoding="utf-8")   # cut short
        save()
        bad = f.with_name(f.stem + ".bad.json")
        assert bad.read_text(encoding="utf-8").startswith('{"Blue Box"') and json.loads(f.read_text(encoding="utf-8"))
        f.write_text("[]", encoding="utf-8")                       # damaged a second time: the first copy stays
        save()
        assert bad.read_text(encoding="utf-8").startswith('{"Blue Box"')
        assert f.with_name(f.stem + ".bad2.json").read_text(encoding="utf-8") == "[]"


def test_a_damaged_series_file_is_kept_when_the_series_is_saved_again(tmp_path):
    f = tmp_path / library.SERIES_FILE
    f.write_text('{"title": "Blue Box", "chapters": [', encoding="utf-8")
    assert library.load_series_state(tmp_path) is None and f.exists()      # just looking never moves it
    library.save_series_state(tmp_path, {"title": "Blue Box", "source": "local"})
    assert (tmp_path / "series.bad.json").read_text(encoding="utf-8").startswith('{"title": "Blue Box", "chapters": [')
    assert library.load_series_state(tmp_path)["title"] == "Blue Box"


# ---------------------------------------------------------------- A4 / A5: licences and version
def test_the_gpl_texts_ship_and_the_notices_name_the_gpl_parts():
    root = paths.APP_DIR
    assert "GNU GENERAL PUBLIC LICENSE" in (root / "LICENSES" / "GPL-3.0.txt").read_text(encoding="utf-8")[:200]
    assert "GNU AFFERO GENERAL PUBLIC LICENSE" in (root / "LICENSES" / "AGPL-3.0.txt").read_text(encoding="utf-8")[:200]
    notices = (root / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "image.py" in notices and "dualmetafix.py" in notices and "GPL-3.0-or-later" in notices
    assert "as a whole, under the GNU General Public License version 3" in " ".join(notices.split())
    for f in ("image.py", "dualmetafix.py"):                   # the reason: these two vendored files say so themselves
        head = (paths.KCC_DIR / "kindlecomicconverter" / f).read_text(encoding="utf-8")[:1500]
        assert "GNU General Public License" in head and "version 3" in head
    assert '"LICENSES"' in (root / "packaging" / "Kanzen.spec").read_text(encoding="utf-8")


def test_kanzen_starts_at_version_one():
    assert paths.VERSION.split(".")[0] == "1"
    readme = (paths.APP_DIR / "README.md").read_text(encoding="utf-8")
    assert "v2." not in readme and "version 2.3" not in readme


# ---------------------------------------------------------------- B1-B5: converting, organising, volume maps
from test_downloads import jpg, run, site  # noqa: E402,F401  (a fake site and a run that happens right here)


def local_series(settings, title="Local", chapters=(1, 2, 3, 4)):
    sdir = library.series_dir(settings, title)
    for n in chapters:
        d = sdir / f"Chapter {n}"
        d.mkdir(parents=True)
        for p in (1, 2):
            (d / f"{p:02d}.jpg").write_bytes(jpg(n * 10 + p))
    st = {"source": "local", "id": None, "title": title, "authors": "A",
          "chapters": [{"id": None, "name": f"Chapter {n}", "number": float(n)} for n in range(1, 5)],
          "mapping": [{"volume": 1, "start": 1, "end": 2}, {"volume": 2, "start": 3, "end": 4}]}
    return sdir, st


def pipeline(settings, st, actions, vols, overwrite=False):
    j = server.run_pipeline(settings, st, list(actions), vols, [], overwrite)
    server.run_job(j)
    return j


def test_the_old_book_is_only_replaced_once_the_new_one_exists(site, monkeypatch):
    settings, _, _ = site
    sdir, st = local_series(settings)
    assert pipeline(settings, st, ["organize", "convert"], [1]).status == "done"
    book = sdir / "Local v01 - A.cbz"
    first = book.read_bytes()
    older = sdir / "Local v01 - A (incomplete).cbz"
    older.write_bytes(b"an earlier, incomplete build")

    def broken(*a, **k):
        raise RuntimeError("KCC exited with code 1")
    real = kcc.run
    monkeypatch.setattr(kcc, "run", broken)
    j = pipeline(settings, st, ["convert"], [1], overwrite=True)
    assert j.status == "error"
    assert book.read_bytes() == first and older.exists()            # the conversion failed: both books are still here
    monkeypatch.setattr(kcc, "run", real)
    j = pipeline(settings, st, ["convert"], [1], overwrite=True)
    assert j.status == "done", "\n".join(j.lines)
    assert library.list_books(sdir) == ["Local v01 - A.cbz"] and any("removed the older book" in ln for ln in j.lines)


def test_a_partly_downloaded_volume_is_organised_where_convert_looks_for_it(site):
    settings, _, _ = site
    sdir, st = local_series(settings, chapters=(1, 2, 3))            # chapter 4 of volume 2 isn't here
    j = pipeline(settings, st, ["organize", "convert"], [2])
    assert j.status == "done", "\n".join(j.lines)
    assert (sdir / "Volume 2 (incomplete)" / "Chapter 3").is_dir()
    assert library.list_books(sdir) == ["Local v02 - A (incomplete).cbz"]


def test_a_volume_that_was_asked_for_and_not_made_is_not_reported_as_done(site):
    settings, _, _ = site
    sdir, st = local_series(settings, chapters=(1, 2))
    j = pipeline(settings, st, ["convert"], [1])                     # never organised: no 'Volume 1' folder
    assert j.status == "error" and "wasn't made into a book" in j.lines[-1] and "Organize" in j.lines[-1]
    j = pipeline(settings, st, ["organize", "convert"], [1, 2])      # volume 2 has nothing on this computer
    assert j.status == "error" and "v02: none of its chapters" in j.lines[-1]
    assert library.list_books(sdir) == ["Local v01 - A.cbz"]         # what could be made, was
    j = pipeline(settings, st, ["organize", "convert"], [1])         # already there: that is not a problem
    assert j.status == "done" and any("book already made" in ln for ln in j.lines) and j.skipped == [1]


def test_converting_into_a_folder_never_replaces_a_book_that_is_there(app, tmp_path):
    url, lib = app
    from test_fixes import cbz_with_pages
    (tmp_path / "in").mkdir()
    (tmp_path / "out").mkdir()
    cbz_with_pages(tmp_path / "in" / "Book.cbz")
    mine = tmp_path / "out" / "Book.cbz"
    mine.write_bytes(b"my own book with the same name")
    j = wait_job(url, call(url, "convert_files", {"paths": [str(tmp_path / "in" / "Book.cbz")], "out_dir": str(tmp_path / "out"),
                                                  "opts": {"format": "CBZ"}})["job"])
    assert j["status"] == "done", "\n".join(j["lines"])
    assert mine.read_bytes() == b"my own book with the same name"
    assert sorted(f.name for f in (tmp_path / "out").iterdir()) == ["Book (converted).cbz", "Book.cbz"]


def test_every_numbered_chapter_gets_a_volume():
    names = ["Chapter 0", "Chapter 0.5"] + [f"Chapter {n}" for n in range(1, 9)]
    chapters = [{"name": n, "number": sources.parse_chapter_number(n)} for n in names]
    mapping = [{"volume": 2, "start": 5, "end": 6}, {"volume": 1, "start": 1, "end": 3}]     # rows out of order, a gap at 4
    a, v = volumes.assign(chapters, mapping)
    assert all(a[n] is not None for n in names)
    assert a["Chapter 0"] == 1 and a["Chapter 0.5"] == 1             # before the first volume: the first volume
    assert a["Chapter 4"] == 1                                       # in the gap: the volume before it
    assert a["Chapter 5"] == 2 and a["Chapter 7"] == 3 and v[3]["trailing"]
    assert v[1]["missing"] == [] and v[1]["complete"] and list(v) == [1, 2, 3]
    a, _ = volumes.assign(chapters, mapping, trailing=False)
    assert a["Chapter 0"] == 1 and a["Chapter 7"] is None            # past the end stays out when that is switched off
    a, v = volumes.assign(chapters, [])
    assert set(a.values()) == {1} and v[1]["trailing"]               # no map at all: one open volume


def test_a_chapter_title_with_no_usable_characters_gets_a_name(tmp_path, monkeypatch):
    got = sources.usable_names([{"id": "a", "name": "...", "number": None}, {"id": "b", "name": "?", "number": 12.0},
                                {"id": "c", "name": "Extra?", "number": None}, {"id": "d", "name": "Extra", "number": None},
                                {"id": "e", "name": "Chapter 1", "number": 1.0}])
    assert [c["name"] for c in got] == ["Untitled 1", "Chapter 12", "Extra?", "Extra (2)", "Chapter 1"]
    assert got[0]["id"] == "a" and got[4] == {"id": "e", "name": "Chapter 1", "number": 1.0}

    class Site:
        NAME, KEY, PAGE_HEADERS = "Fake", "fake", {}
        chapter_pages = staticmethod(lambda cid: ["https://example.invalid/1.jpg"])
    monkeypatch.setattr(library, "fetch", lambda url, **kw: b"\xff\xd8\xff rest of a jpeg")
    (tmp_path / "Chapter 1").mkdir()
    (tmp_path / "Chapter 1" / "01.jpg").write_bytes(b"x")
    # the name used to become the series folder itself, which "exists" for ever
    assert library.download_chapter(tmp_path, {"id": "c9", "name": "..."}, Site) == "1 pages"
    assert (tmp_path / "Chapter c9" / "1.jpg").is_file() or (tmp_path / "Chapter c9" / "01.jpg").is_file()


# ---------------------------------------------------------------- B6: long names
def old_safe(s):
    """safe_name as every version before the name caps had it."""
    import re
    s = str(s).replace(":", " -").replace("?", "").replace("*", "").replace('"', "'")
    s = re.sub("[<>|/]", "-", s).replace(chr(92), "-")
    s = re.sub(r"[\x00-\x1f\x7f]", " ", s)
    return re.sub(r"\s+", " ", s).strip().rstrip(". ")


def as_if_short(monkeypatch, lib, length=90):
    """Names are shortened by how long the library's own path is, and the temp folder's path is as long as
    the machine makes it. The limit is moved by the difference, so these tests see a library whose path is
    `length` characters wherever they run. -> how far the limit moved."""
    delta = len(str(lib)) - length
    monkeypatch.setattr(library, "PATH_MAX", library.PATH_MAX + delta)
    return delta


def old_library(settings, title, authors, chapter):
    """One series as an earlier version left it: whole names, however long."""
    sdir = Path(settings["library"]) / old_safe(title)
    chapter_folder(sdir / "Volume 1" / old_safe(chapter))
    (sdir / (old_safe(f"{title} v01 - {authors}") + ".cbz")).write_bytes(b"PK")
    st = {"source": "fake", "id": "S1", "title": title, "authors": authors,
          "chapters": [{"id": "c1", "name": chapter, "number": 1.0}], "mapping": [{"volume": 1, "start": 1, "end": 1}]}
    return sdir, st


@pytest.mark.parametrize("title, authors, chapter", [
    ("The Ossan Newbie Adventurer, Trained to Death by the Most Powerful Party, Became Invincible", "Mine Yuuki", "Chapter 1"),
    ("Didn't I Say to Make My Abilities Average in the Next Life?! Everyday", "FUNA", "Chapter 1"),
    ("Mushoku Tensei", "Rifujin na Magonote, Yuka Fujikawa, Shirotaka", "Chapter 1"),
    ("Short", "A", "Chapter 1: The Day the Hero Who Was Summoned to Another World Finally Went Back Home Again"),
])
def test_a_library_made_by_an_earlier_version_is_found_whole(site, title, authors, chapter, monkeypatch):
    settings, _, state = site
    as_if_short(monkeypatch, settings["library"])
    sdir, st = old_library(settings, title, authors, chapter)
    p = server.plan(settings, st)
    v = p["volumes"][0]
    assert p["series_dir"] == str(sdir) and v["downloaded"] == 1 and v["cbz_exists"]
    assert v["base"] == old_safe(f"{title} v01 - {authors}") and chapter in p["local"]
    before = sorted(f.name for f in sdir.rglob("*"))
    j = run(settings, st)                                          # nothing is fetched or made a second time
    assert j.status == "done" and state["fetched"] == [], "\n".join(j.lines)
    assert sorted(f.name for f in sdir.rglob("*") if f.name != library.SERIES_FILE) == before
    assert [r["name"] for r in library.reading_list(sdir)] == [chapter]
    assert len(list(Path(settings["library"]).iterdir())) == 1     # no second folder for the same series


def test_names_are_only_shortened_when_the_path_would_not_fit(tmp_path, monkeypatch):
    s = library.default_settings()
    long_title = "The Extraordinarily Long Title Of A Series That Just Keeps Going " * 5      # 325 characters
    assert library.safe_name("x" * 100) == "x" * 100 and library.safe_name("Short") == "Short"   # no cap by default
    assert library.safe_name("a" * 98 + ". ") == "a" * 98
    assert library.out_base(s, "Blue Box", "Kouji Miura", 3) == "Blue Box v03 - Kouji Miura"
    lib = tmp_path / "Mangas"
    lib.mkdir()
    settings = {**s, "library": str(lib)}
    more = as_if_short(monkeypatch, lib)                    # the same result whatever the temp folder's path is
    sdir = library.series_dir(settings, long_title)
    assert len(str(sdir)) <= library.PATH_MAX - 100 and sdir.name.startswith("The Extraordinarily Long Title")
    assert library.series_dir(settings, long_title + " Two") != sdir          # two long titles stay two folders
    assert library.series_dir(settings, "A Normal Title").name == "A Normal Title"
    base = library.out_base(s, long_title, "An Author With A Very Long Name And Many Co-Authors " * 4, 3, " (incomplete)", sdir=sdir)
    assert " v03 - " in base and base.endswith("(incomplete)")
    assert len(str(sdir / (base + " 12.kepub.epub"))) < 260 + more
    ch = "Chapter 7: " + "a very long chapter title " * 12
    folder = library.chapter_folder(sdir, ch)
    assert len(str(sdir / "Volume 123 (incomplete)" / folder / "0001.jpeg.tmp")) < 260 + more
    assert folder != library.chapter_folder(sdir, ch + "b") and folder == library.chapter_folder(sdir, ch)
    assert library.chapter_folder(lib / "Short", "Chapter 7: A Title") == "Chapter 7 - A Title"
    # a folder that already has the whole name wins over the shortened one
    (lib / library.safe_name("x" * 200)).mkdir()
    assert library.series_dir(settings, "x" * 200).name == "x" * 200


def test_two_chapter_titles_that_start_the_same_get_two_names_and_it_ends():
    done = {}
    long = "A" * 300
    chs = [{"name": long + " part one", "number": 1, "id": "1"}, {"name": long + " part two", "number": 2, "id": "2"},
           {"name": long + " part three", "number": 3, "id": "3"}]
    t = threading.Thread(target=lambda: done.setdefault("r", sources.usable_names(chs)), daemon=True)
    t.start()
    t.join(5)
    assert not t.is_alive(), "usable_names never came back"
    names = [library.safe_name(c["name"]).lower() for c in done["r"]]
    assert len(set(names)) == 3 and done["r"][0]["name"] == chs[0]["name"]
    short = sources.usable_names([{"name": "A" * 90 + " one", "number": 1}, {"name": "A" * 90 + " two", "number": 2}])
    assert [c["name"] for c in short] == ["A" * 90 + " one", "A" * 90 + " two"]      # different names are left alone


# ---------------------------------------------------------------- B7: books whose folders were deleted, and "false"
def test_chapters_deleted_after_converting_are_not_new_and_not_downloaded_again(site):
    settings, st, state = site
    settings["delete_volume_folder_after_convert"] = True
    j = run(settings, st)
    assert j.status == "done", "\n".join(j.lines)
    sdir = library.series_dir(settings, "Fake Series")
    assert library.scan_series(sdir) == {} and len(library.list_books(sdir)) == 2     # only the books are left
    assert library.books_holding(sdir) == {"Chapter 1": "Fake Series v01 - A.cbz", "Chapter 2": "Fake Series v01 - A.cbz",
                                           "Chapter 3": "Fake Series v02 - A.cbz", "Chapter 4": "Fake Series v02 - A.cbz"}
    p = server.plan(settings, st)
    assert [v["in_book"] for v in p["volumes"]] == [2, 2] and p["in_books"]["Chapter 3"] == "Fake Series v02 - A.cbz"

    sources.SOURCES["fake"].chapters = lambda sid: st["chapters"] + [{"id": "c5", "name": "Chapter 5", "number": 5.0}]
    j = server.check_updates(settings)
    server.run_job(j)
    assert library.load_series_state(sdir)["latest"]["new"] == 1                      # only chapter 5 is new

    fetched = len(state["fetched"])
    j = run(settings, st)                                                             # Get again: nothing to fetch
    assert j.status == "done" and len(state["fetched"]) == fetched
    assert any("already in a book" in ln for ln in j.lines)
    (sdir / "Fake Series v02 - A.cbz").unlink()                                       # that book is gone: its chapters too
    assert set(library.books_holding(sdir)) == {"Chapter 1", "Chapter 2"}
    assert library.load_series_state(sdir)["in_books"]                                # and saving the series keeps the record
    library.save_series_state(sdir, st)
    assert set(library.books_holding(sdir)) == {"Chapter 1", "Chapter 2"}


def test_the_word_false_is_not_true():
    d = library.default_settings()
    s = library.clean_settings({**d, "delete_volume_folder_after_convert": "false", "write_comicinfo": "0",
                                "swap_name_order": "no", "advanced": "true", "include_trailing": "maybe", "onboarded": None})
    assert s["delete_volume_folder_after_convert"] is False and s["write_comicinfo"] is False and s["swap_name_order"] is False
    assert s["advanced"] is True and s["include_trailing"] is True and s["onboarded"] is True    # unclear: the default
    assert library.clean_settings({**d, "advanced": 1})["advanced"] is True
    assert library._clean_reader({"cover_offset": "false"}) == {"cover_offset": False}


# ---------------------------------------------------------------- B8: offline is not "no volume list"
def test_lookups_that_cannot_be_reached_are_reported_not_hidden(app, monkeypatch, tmp_path):
    import urllib.error
    url, lib = app

    def down(*a, **k):
        raise urllib.error.URLError("no route (test)")
    monkeypatch.setattr(volumes, "fetch_json", down)
    with pytest.raises(OSError):
        volumes.from_wikipedia("Blue Box")                                   # it used to answer "nothing found"
    monkeypatch.setattr(server.metadata, "mangadex_volumes", down)
    s = library.default_settings()
    seen = []
    m, label = server.auto_mapping(s, ["Blue Box"], "md-1", 12, "auto", unreachable=seen)
    assert seen == ["Wikipedia", "MangaDex"] and label.startswith("Fixed") and len(m) == 3
    with pytest.raises(server.Refused) as e:
        server.auto_mapping(s, ["Blue Box"], "md-1", 12, "wikipedia")
    assert e.value.code == 502 and "Wikipedia couldn't be reached" in e.value.error
    r = call(url, "mapping", {"titles": ["Blue Box"], "md_id": "md-1", "max_chapter": 12, "source": "auto"})
    assert r["provisional"] is True and r["unreachable"] == ["Wikipedia", "MangaDex"]
    assert status_of(url, "api/mapping", body={"titles": ["Blue Box"], "source": "mangadex", "md_id": "md-1"}) == 502
    r = call(url, "mapping", {"titles": ["Blue Box"], "max_chapter": 12, "source": "fixed"})
    assert r["provisional"] is False and r["unreachable"] == []              # asked for by name: that's a real choice
    # a stand-in list is used for this run but not saved, so the series is looked up again next time
    real = [{"volume": 1, "start": 1.0, "end": 7.0}]
    library.save_series_state(tmp_path, {"title": "Blue Box", "mapping": real, "mapping_source": "Wikipedia"})
    library.save_series_state(tmp_path, {"title": "Blue Box", "mapping": m, "mapping_source": label, "mapping_provisional": True})
    assert library.load_series_state(tmp_path)["mapping"] == real
    library.save_series_state(tmp_path / "new", {"title": "New", "mapping": m, "mapping_source": label, "mapping_provisional": True})
    assert not library.load_series_state(tmp_path / "new").get("mapping")


# ---------------------------------------------------------------- B9: tar archives
def test_tar_archives_with_any_name_unpack_with_windows_own_tar(tmp_path):
    import shutil
    import sys
    import tarfile
    if sys.platform == "win32":
        assert kcc.system_tar().lower().endswith("\\system32\\tar.exe")      # not whichever 'tar' is first on the PATH
    elif not shutil.which("tar"):
        pytest.skip("no tar here")
    (tmp_path / "01.jpg").write_bytes(b"\xff\xd8\xff page one")
    work = tmp_path / "work"
    work.mkdir()
    for name in ("Plain Book.cbt", "日本語の本.cbt"):
        with tarfile.open(tmp_path / name, "w") as t:
            t.add(tmp_path / "01.jpg", "01.jpg")
        dest = kcc.prepare_input(tmp_path / name, work, log=lambda m: None)
        assert dest.name == name[:-4] and (dest / "01.jpg").read_bytes() == b"\xff\xd8\xff page one"
        assert sorted(x.name for x in dest.parent.iterdir()) == [dest.name]   # no copy or work folder left beside it


# ---------------------------------------------------------------- B10: what the app is willing to fetch
class Stream:
    """An answer of `size` bytes that is never held in memory whole."""
    def __init__(self, size, url="https://example.invalid/x"):
        self.left, self.url, self.read_calls = size, url, 0

    def read(self, n=-1):
        self.read_calls += 1
        n = self.left if n < 0 else min(n, self.left)
        self.left -= n
        return b"x" * n

    def geturl(self):
        return self.url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_only_web_addresses_are_fetched_and_never_more_than_the_cap(monkeypatch):
    opened = []

    class Opener:
        def __init__(self, stream):
            self.stream = stream

        def open(self, req, timeout=None):
            opened.append(req.full_url)
            return self.stream
    monkeypatch.setattr(net, "_opener", Opener(Stream(10)))
    for bad in ("file:///C:/Windows/win.ini", "ftp://example.invalid/x", "javascript:alert(1)", "C:\\x.jpg", ""):
        with pytest.raises(net.Refused):
            net.fetch(bad)
    assert opened == []                                                      # refused before anything is opened
    assert net.fetch("https://example.invalid/ok") == b"x" * 10
    big = Stream(10 ** 12)                                                   # a terabyte, if anyone read it all
    monkeypatch.setattr(net, "_opener", Opener(big))
    with pytest.raises(net.Refused) as e:
        net.fetch("https://example.invalid/huge", limit=1024 * 1024)
    assert "too large" in str(e.value) and big.read_calls < 40
    with pytest.raises(net.Refused):
        net.fetch_json("https://example.invalid/huge.json")                  # text has a smaller cap of its own
    assert 10 ** 12 - big.left <= net.MAX_TEXT + net.MAX_FILE
    monkeypatch.setattr(net, "_opener", Opener(Stream(10, url="file:///C:/secret.txt")))   # a redirect out of the web
    with pytest.raises(net.Refused):
        net.fetch("https://example.invalid/redirects")


def test_a_page_cut_short_by_a_crash_is_fetched_again(tmp_path, monkeypatch):
    class Site:
        NAME, KEY, PAGE_HEADERS = "Fake", "fake", {}
        chapter_pages = staticmethod(lambda cid: ["https://example.invalid/1.jpg", "https://example.invalid/2.jpg"])
    whole = b"\xff\xd8\xff a whole page"
    fetched = []

    def fetch(url, **kw):
        fetched.append(url)
        return whole
    monkeypatch.setattr(library, "fetch", fetch)
    part = tmp_path / "Chapter 1.part"
    part.mkdir()
    (part / "01.jpg.tmp").write_bytes(b"\xff\xd8\xff half a pa")              # the app was killed while writing page 1
    (part / "02.jpg").write_bytes(whole)                                      # page 2 had finished
    assert library.download_chapter(tmp_path, {"id": "c1", "name": "Chapter 1"}, Site) == "2 pages"
    assert fetched == ["https://example.invalid/1.jpg"]
    assert sorted(f.name for f in (tmp_path / "Chapter 1").iterdir()) == ["01.jpg", "02.jpg"]
    assert (tmp_path / "Chapter 1" / "01.jpg").read_bytes() == whole


# ---------------------------------------------------------------- B11: an update that fails leaves the app installed
def fake_install(tmp_path, monkeypatch, where="Kanzen"):
    from kanzen import updater
    inst, src = tmp_path / "Programs" / where, tmp_path / "dist" / paths.APP_NAME
    for d, build in ((inst, "20260101-000000"), (src, "20260202-000000")):
        d.mkdir(parents=True)
        (d / "build.json").write_text(json.dumps({"version": "1.0.0", "build": build, "dist": str(tmp_path / "dist")}), encoding="utf-8")
        (d / updater.EXE_NAME).write_bytes(build.encode())
    monkeypatch.setattr(updater, "EXE_DIR", inst)
    monkeypatch.setattr(updater, "FAILED", tmp_path / "last-update.failed")
    monkeypatch.setattr(updater, "LOG", tmp_path / "last-update.log")
    monkeypatch.setattr(updater, "_failure", None)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(updater.paths, "SYSTEM", "Windows")       # updating from a build folder is the Windows app's
    return updater, inst, src


@pytest.mark.skipif(os.name != "nt", reason="the update helper is a Windows script")
def test_the_updater_starts_its_helper_with_the_right_folders(tmp_path, monkeypatch):
    updater, inst, src = fake_install(tmp_path, monkeypatch)
    started = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    assert updater.apply()["build"] == "20260202-000000"
    (cmd, kw), = started
    args = dict(zip(cmd[cmd.index("-AppPid")::2], cmd[cmd.index("-AppPid") + 1::2]))
    assert args == {"-AppPid": str(os.getpid()), "-Source": str(src), "-Target": str(inst), "-Log": str(updater.LOG),
                    "-Exe": updater.EXE_NAME, "-Failed": str(updater.FAILED)}
    assert "-NoStart" not in cmd and Path(cmd[cmd.index("-File") + 1]).read_text(encoding="utf-8") == updater._SCRIPT


def test_the_updater_only_replaces_a_folder_that_is_the_apps_own(tmp_path, monkeypatch):
    updater, inst, src = fake_install(tmp_path, monkeypatch, where="Downloads")      # unpacked somewhere shared
    started = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    assert updater.check()["available"] and not updater.may_replace(inst)
    with pytest.raises(RuntimeError, match="can't update itself"):
        updater.apply()
    assert started == []
    assert updater.may_replace(tmp_path / "anywhere" / "kanzen")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert updater.may_replace(tmp_path / "Local" / "Programs" / "Some Name")
    assert not updater.may_replace(tmp_path / "Local" / "Programs" / "Some Name" / "deeper")
    assert not updater.may_replace(tmp_path / "Local")


def run_helper(updater, tmp_path, src, inst):
    import subprocess
    script = tmp_path / "update.ps1"
    script.write_text(updater._SCRIPT, encoding="utf-8")
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), "-AppPid", "0",
                           "-Source", str(src), "-Target", str(inst), "-Log", str(updater.LOG), "-Exe", "KanzenTestOnly.exe",
                           "-Failed", str(updater.FAILED), "-NoStart"], capture_output=True, text=True, timeout=120)


@pytest.mark.skipif(os.name != "nt", reason="the update helper is a Windows script")
def test_a_failed_update_keeps_the_installed_version_and_says_so(tmp_path, monkeypatch):
    updater, inst, src = fake_install(tmp_path, monkeypatch)
    (inst / "KanzenTestOnly.exe").write_bytes(b"old")
    (inst / "only-in-old.txt").write_text("old")
    (src / "_internal").mkdir()
    (src / "_internal" / "new.txt").write_text("new")
    r = run_helper(updater, tmp_path, src, inst)                 # the new build has no program in it: an incomplete copy
    assert r.returncode == 1, r.stdout + r.stderr
    assert (inst / "KanzenTestOnly.exe").read_bytes() == b"old" and (inst / "only-in-old.txt").exists()
    assert not (inst / "_internal").exists()                     # nothing of the new build was mixed in
    assert sorted(d.name for d in inst.parent.iterdir()) == ["Kanzen"]
    info = updater.check()
    assert "still installed" in info["failed"] and info["log"] == str(updater.LOG) and updater.LOG.is_file()
    assert not updater.FAILED.exists() and updater.check()["failed"] == info["failed"]     # told once per run
    monkeypatch.setattr(updater, "_failure", None)
    assert updater.check()["failed"] == ""                       # and not again after the next start

    (src / "KanzenTestOnly.exe").write_bytes(b"new")
    updater.FAILED.write_text("an older failure", encoding="utf-8")
    r = run_helper(updater, tmp_path, src, inst)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (inst / "KanzenTestOnly.exe").read_bytes() == b"new" and (inst / "_internal" / "new.txt").exists()
    assert not (inst / "only-in-old.txt").exists()               # a clean swap, not a merge
    assert sorted(d.name for d in inst.parent.iterdir()) == ["Kanzen"] and not updater.FAILED.exists()


# ---------------------------------------------------------------- B12: endpoints keep to the library
def cbz(path, info=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("01.jpg", b"\xff\xd8\xff page")
        if info:
            z.writestr("ComicInfo.xml", info)
    return path


def test_book_info_is_only_read_and_written_for_your_own_books(app, tmp_path):
    url, lib = app
    other = cbz(tmp_path / "elsewhere" / "Private.cbz", "<ComicInfo><Title>Secret</Title></ComicInfo>")
    before = other.read_bytes()
    assert status_of(url, "api/meta?" + urllib.parse.urlencode({"path": str(other)})) == 403
    assert status_of(url, "api/meta", body={"path": str(other), "title": "Changed"}) == 403
    assert other.read_bytes() == before
    assert status_of(url, "api/meta", body={}) == 400
    mine = cbz(lib / "Mine" / "Mine v01.cbz")
    assert status_of(url, "api/meta?" + urllib.parse.urlencode({"path": str(mine)})) == 200
    assert status_of(url, "api/meta", body={"path": str(mine), "title": "Mine", "series": "Mine"}) == 200
    server.PICKED.add(str(other))                                # chosen in the system's file picker: that's a yes
    try:
        assert status_of(url, "api/meta?" + urllib.parse.urlencode({"path": str(other)})) == 200
    finally:
        server.PICKED.discard(str(other))
        import shutil
        shutil.rmtree(lib / "Mine")


def test_converting_a_file_does_not_open_up_the_folder_it_was_in(app, tmp_path):
    url, lib = app
    from test_fixes import cbz_with_pages
    (tmp_path / "drive").mkdir()
    src = tmp_path / "drive" / "My Book.cbz"
    cbz_with_pages(src)
    (tmp_path / "drive" / "private.txt").write_text("not yours")
    (tmp_path / "drive" / "deeper").mkdir()
    s = library.load_settings()
    roots = set(server.OPEN_ROOTS)
    j = wait_job(url, call(url, "convert_files", {"paths": [str(src)], "opts": {"format": "CBZ"}})["job"])
    assert j["status"] == "done", "\n".join(j["lines"])
    assert server.OPEN_ROOTS == roots                            # the parent folder is not an open root
    made = tmp_path / "drive" / "My Book (converted).cbz"
    assert server.can_open(s, tmp_path / "drive") and server.can_open(s, made)        # Show in folder, Open the book
    assert not server.can_open(s, tmp_path / "drive" / "private.txt") and not server.can_open(s, tmp_path / "drive" / "deeper")
    assert status_of(url, "api/meta?" + urllib.parse.urlencode({"path": str(made)})) == 200
    out = tmp_path / "out"
    out.mkdir()
    j = wait_job(url, call(url, "convert_files", {"paths": [str(src)], "out_dir": str(out), "opts": {"format": "CBZ"}})["job"])
    assert j["status"] == "done" and str(out.resolve()) in server.OPEN_ROOTS          # a chosen folder is opened up
    server.OPEN_ROOTS.discard(str(out.resolve()))


# ---------------------------------------------------------------- B13: first run
def test_the_suggested_folder_is_not_read_until_it_is_chosen(own_data, tmp_path, monkeypatch):
    haku = tmp_path / "HakuNeko"
    (haku / "Someone's Series" / "Chapter 1").mkdir(parents=True)
    monkeypatch.setattr(library, "hakuneko_dir", lambda: str(haku))
    scanned = []
    monkeypatch.setattr(server, "library_rows", lambda s: scanned.append(s["library"]) or [])
    monkeypatch.setattr(server, "worker", lambda: None)          # a second server for this test, not a second job runner
    shared = server.SERVER
    status, url = server.start(0)
    assert status == "started"
    try:
        assert call(url, "settings")["first_run"] and call(url, "library") == [] and scanned == []
        call(url, "settings", {"onboarded": False})              # the setup was opened (and maybe closed half way)
        assert call(url, "library") == [] and scanned == [] and not library.library_confirmed()
        assert call(url, "setup?" + urllib.parse.urlencode({"check": str(haku)}))["found"] == {str(haku): 1}
        assert call(url, "setup?" + urllib.parse.urlencode({"check": str(tmp_path / "nope")}))["found"] == {str(tmp_path / "nope"): None}
        call(url, "settings", {"library": str(haku), "library_set": False})
        assert library.library_confirmed() and call(url, "library") == [] and scanned == [str(haku)]
    finally:
        server.forget_running()
        server.SERVER.shutdown()
        server.SERVER.server_close()
        server.SERVER = shared


def test_people_who_used_the_app_before_keep_their_library(own_data):
    assert not library.library_confirmed()
    library.SETTINGS_FILE.write_text(json.dumps({"library": "D:/Manga"}), encoding="utf-8")
    assert library.library_confirmed()
    library.update_settings({"onboarded": False})
    assert not library.library_confirmed()
    library.update_settings({"onboarded": True})                 # skipped the setup: the suggestion is accepted
    assert library.library_confirmed()


# ---------------------------------------------------------------- C10: words on the page that come from the server
def test_library_notes_count_one_and_many_correctly(app):
    url, lib = app
    for title, n in (("One Loose", 1), ("Two Loose", 2)):
        for c in range(1, n + 1):
            chapter_folder(lib / title / f"Chapter {c}", pages=1)
    (lib / "Two Loose" / library.SERIES_FILE).write_text(json.dumps({"source": "weebcentral", "id": "x", "title": "Two Loose"}), encoding="utf-8")
    try:
        rows = {r["title"]: [c["text"] for c in r["status"]["chips"]] for r in call(url, "library")}
        assert "1 chapter not in a volume yet" in rows["One Loose"] and "2 chapters not in a volume yet" in rows["Two Loose"]
        assert "Not checked yet" in rows["Two Loose"] and "Not checked yet" not in rows["One Loose"]
    finally:
        import shutil
        shutil.rmtree(lib / "One Loose")
        shutil.rmtree(lib / "Two Loose")


def test_converter_options_use_the_same_names_as_the_setup():
    assert kcc.LABELS["righttoleft"] == "Manga reads right to left" and kcc.LABELS["format"] == "Book format"
    page_html = (Path(server.__file__).parent / "static" / "index.html").read_text(encoding="utf-8")
    assert "Manga reads right to left" in page_html and "Book format" in page_html


def test_the_page_scripts_parse_together(tmp_path):
    """The page's scripts share one scope: a name declared twice stops the second file from running at all."""
    import re
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node isn't installed")
    static = Path(server.__file__).parent / "static"
    names = page_files.scripts()
    assert names[:3] == ["js/theme.js", "js/core.js", "js/reader.js"]   # theme.js first: it runs before anything is drawn
    assert names[-1] == "js/start.js" and len(names) == len(set(names))  # start.js last: it calls into every screen
    joined = tmp_path / "page.js"
    joined.write_text("\n".join((static / n).read_text(encoding="utf-8") for n in names), encoding="utf-8")
    r = subprocess.run([node, "--check", str(joined)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# ---------------------------------------------------------------- D5: things that had no test
ROOT = Path(__file__).resolve().parent.parent


def stamp(tmp_path, monkeypatch, **env):
    import subprocess
    import sys
    for k in ("KANZEN_RELEASE", "GITHUB_ACTIONS"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    out = tmp_path / paths.APP_NAME
    out.mkdir(exist_ok=True)
    r = subprocess.run([sys.executable, str(ROOT / "packaging" / "stamp_build.py"), str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads((out / "build.json").read_text(encoding="utf-8")), out


def test_a_build_for_other_people_does_not_carry_the_builders_folder(tmp_path, monkeypatch):
    info, out = stamp(tmp_path, monkeypatch)
    assert info["dist"] == str(tmp_path.resolve()) and info["version"] == paths.VERSION      # a build of your own
    for env in ({"KANZEN_RELEASE": "1"}, {"GITHUB_ACTIONS": "1"}):
        info, out = stamp(tmp_path, monkeypatch, **env)
        assert "dist" not in info and set(info) == {"version", "build", "commit"}
        assert str(tmp_path) not in (out / "build.json").read_text(encoding="utf-8")
    assert (out / "LICENSE.txt").is_file() and (out / "LICENSES" / "GPL-3.0.txt").is_file()
    pillow = [d for d in (out / "LICENSES" / "packages").iterdir() if d.name.lower().startswith("pillow-")]
    assert pillow and any(pillow[0].iterdir())                    # each library's own licence file comes along


def test_a_mac_build_carries_its_build_stamp_and_licences_inside_the_app(tmp_path, monkeypatch):
    res = tmp_path / (paths.APP_NAME + ".app") / "Contents" / "Resources"
    res.mkdir(parents=True)
    (tmp_path / paths.APP_NAME).mkdir()                           # PyInstaller leaves this folder next to the .app too
    import subprocess
    import sys
    monkeypatch.setenv("KANZEN_RELEASE", "1")
    r = subprocess.run([sys.executable, str(ROOT / "packaging" / "stamp_build.py"), str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads((res / "build.json").read_text(encoding="utf-8"))["version"] == paths.VERSION
    assert (res / "LICENSE.txt").is_file() and (res / "LICENSES" / "packages").is_dir()
    assert not (tmp_path / paths.APP_NAME / "build.json").exists()   # what ships is the .app, not that folder


def test_the_lock_file_pins_everything_the_app_needs():
    import re
    pins = dict(re.findall(r"^([A-Za-z0-9_.-]+)==(\S+)$", (ROOT / "requirements-lock.txt").read_text(encoding="utf-8"), re.M))
    pins = {k.lower().replace("_", "-"): v for k, v in pins.items()}
    wanted = re.findall(r"^([A-Za-z][A-Za-z0-9_.-]*)", (ROOT / "requirements.txt").read_text(encoding="utf-8"), re.M)
    assert wanted and all(w.lower().replace("_", "-") in pins for w in wanted + ["pyinstaller"])
    assert pins["pymupdf"].startswith("1.") and "onnxruntime" not in pins
    assert "-c requirements-lock.txt" in (ROOT / "build_windows.bat").read_text(encoding="utf-8")
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8").lower()
    import sys
    sys.path.insert(0, str(ROOT / "packaging"))
    try:
        import stamp_build
    finally:
        sys.path.pop(0)
    for name in stamp_build.locked_packages():                    # everything that ships is named in the notices
        assert name.lower() in notices or name.lower().replace("-", "_") in notices or name.lower().replace("_", "-") in notices, name


def test_no_update_while_something_is_running(app, monkeypatch):
    url, lib = app
    from kanzen import updater
    called = []
    monkeypatch.setattr(updater, "apply", lambda: called.append(1) or {"build": "x"})
    busy = server.Job("a download", lambda job: None)
    busy.status = "running"
    server.JOBS.append(busy)
    try:
        assert status_of(url, "api/update", body={}) == 409 and called == []
        busy.status = "queued"
        assert status_of(url, "api/update", body={}) == 409 and called == []
    finally:
        server.JOBS.remove(busy)


def all_files(root):
    return sorted((p.name, p.read_bytes()) for p in Path(root).rglob("*") if p.is_file() and p.name != library.SERIES_FILE)


def test_organising_never_loses_a_page(tmp_path):
    s = library.default_settings()
    sdir = tmp_path / "Series"
    for n in range(1, 6):
        chapter_folder(sdir / f"Chapter {n}", pages=3)
    (sdir / "Chapter 2" / "note.txt").write_text("kept too")
    before = all_files(sdir)
    chapters = library.local_chapters(sdir)
    m1 = [{"volume": 1, "start": 1, "end": 2}, {"volume": 2, "start": 3, "end": 5}]
    a, v = volumes.assign(chapters, m1)
    library.organise(s, sdir, a, v, log=lambda m: None)
    assert (sdir / "Volume 1" / "Chapter 2" / "note.txt").is_file() and all_files(sdir) == before
    m2 = [{"volume": 1, "start": 1, "end": 3}, {"volume": 2, "start": 4, "end": 5}]            # the volume list changed
    a, v = volumes.assign(library.local_chapters(sdir), m2)
    library.organise(s, sdir, a, v, log=lambda m: None)
    assert (sdir / "Volume 1" / "Chapter 3").is_dir() and all_files(sdir) == before
    a = {**a, "Chapter 5": None}                                  # taken out of its volume: back to the series folder
    v[2]["chapters"] = [c for c in v[2]["chapters"] if c != "Chapter 5"]
    library.organise(s, sdir, a, v, log=lambda m: None)
    assert (sdir / "Chapter 5" / "01.jpg").is_file() and not (sdir / "Volume 2" / "Chapter 5").exists()
    assert all_files(sdir) == before
    chapter_folder(sdir / "Volume 2" / "Chapter 5", pages=1)      # and when both places have one, neither is replaced
    both = all_files(sdir)
    library.organise(s, sdir, a, v, log=lambda m: None)
    assert all_files(sdir) == both


def test_reading_positions_survive_organising(app):
    url, lib = app
    sdir = lib / "Reading Along"
    for n in (1, 2, 3):
        chapter_folder(sdir / f"Chapter {n}", pages=4)
    try:
        call(url, "progress", {"folder": "Reading Along", "chapter": "Chapter 2", "page": 2, "pages": 4, "read": {"Chapter 1": True}})
        s = library.load_settings()
        a, v = volumes.assign(library.local_chapters(sdir), [{"volume": 1, "start": 1, "end": 3}])
        assert library.organise(s, sdir, a, v, log=lambda m: None) == 3
        r = call(url, "readlist?" + urllib.parse.urlencode({"folder": "Reading Along"}))
        assert [c["name"] for c in r["chapters"]] == ["Chapter 1", "Chapter 2", "Chapter 3"]
        assert r["progress"]["chapter"] == "Chapter 2" and r["progress"]["page"] == 2 and r["progress"]["read"] == ["Chapter 1"]
        where = next(c["path"] for c in r["chapters"] if c["name"] == "Chapter 2")
        assert Path(where).parent.name.startswith("Volume 1")
        assert len(call(url, "pages?" + urllib.parse.urlencode({"path": where}))["pages"]) == 4
    finally:
        import shutil
        shutil.rmtree(sdir)


def test_chapters_already_in_volume_folders_are_not_downloaded_again(site):
    settings, st, state = site
    j = run(settings, st, actions=("download", "organize"))
    assert j.status == "done", "\n".join(j.lines)
    sdir = library.series_dir(settings, "Fake Series")
    assert (sdir / "Volume 1" / "Chapter 1").is_dir() and not (sdir / "Chapter 1").exists()
    fetched = len(state["fetched"])
    assert fetched == 12
    j = run(settings, st, actions=("download", "organize"))
    assert j.status == "done" and len(state["fetched"]) == fetched


def test_the_page_server_only_hands_out_its_own_files(app):
    import http.client
    url, lib = app
    host = urllib.parse.urlparse(url).netloc
    for path in ("/..%5c..%5cserver.py", "/..%5cserver.py", "/../server.py", "/%2e%2e/server.py", "/..%2fserver.py",
                 "/vendor/..%5c..%5c..%5cserver.py", "//etc/passwd", "/C:%5cWindows%5cwin.ini"):
        c = http.client.HTTPConnection(host, timeout=10)
        c.request("GET", path, headers={server.TOKEN_HEADER: server.TOKEN})      # sent as written, nothing tidied up
        r = c.getresponse()
        body = r.read()
        c.close()
        assert r.status == 404 and b"def " not in body and b"[fonts]" not in body, path
    c = http.client.HTTPConnection(host, timeout=10)
    c.request("GET", "/js/core.js", headers={server.TOKEN_HEADER: server.TOKEN})
    assert c.getresponse().status == 200
    c.close()


def test_only_web_links_are_opened_in_the_browser(app, monkeypatch):
    import webbrowser
    url, lib = app
    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda u, *a, **k: opened.append(u))
    for bad in ("file:///C:/Windows/System32/calc.exe", "javascript:alert(1)", "C:\\Windows\\System32\\calc.exe",
                " https://example.invalid", "ms-settings:", "", None, 7):
        call(url, "openurl", {"url": bad})
    assert opened == []
    call(url, "openurl", {"url": "https://example.invalid/series"})
    assert opened == ["https://example.invalid/series"]


@pytest.mark.skipif(os.name != "nt", reason="folder junctions are a Windows thing")
def test_a_link_out_of_the_library_is_not_followed(app, tmp_path):
    import subprocess
    url, lib = app
    outside = chapter_folder(tmp_path / "private" / "Chapter 1")
    link = lib / "Linked Series"
    if subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(tmp_path / "private")], capture_output=True).returncode:
        pytest.skip("couldn't make a junction here")
    try:
        assert (link / "Chapter 1" / "01.jpg").is_file()         # the link works for the file system
        assert status_of(url, "api/file?" + urllib.parse.urlencode({"path": str(link / "Chapter 1" / "01.jpg")})) == 404
        assert status_of(url, "api/pages?" + urllib.parse.urlencode({"path": str(link / "Chapter 1")})) == 404
        assert status_of(url, "api/file?" + urllib.parse.urlencode({"path": str(outside / "01.jpg")})) == 404
    finally:
        os.rmdir(link)                                           # removes the link, not what it points to
    assert (outside / "01.jpg").is_file()


def test_a_library_that_is_not_there_is_an_error_not_a_new_folder(site, tmp_path):
    settings, st, state = site
    gone = tmp_path / "unplugged drive" / "Manga"
    settings["library"] = str(gone)
    j = run(settings, st)
    assert j.status == "error" and state["fetched"] == []
    assert any("can't be found" in ln and "Settings" in ln for ln in j.lines), "\n".join(j.lines)
    assert not gone.exists() and not gone.parent.exists()         # nothing was made in its place
    with pytest.raises(RuntimeError):
        library.library_folder({"library": ""})
    fresh = tmp_path / "New Library"                              # only the last part missing: that's just a new folder
    assert library.library_folder({"library": str(fresh)}) == fresh and fresh.is_dir()


# ---------------------------------------------------------------- round 2: B1-B4, B12
def test_chapters_with_colons_in_a_book_are_not_downloaded_again(site):
    settings, st, state = site
    settings["delete_volume_folder_after_convert"] = True
    for c in st["chapters"]:
        c["name"] = f"Chapter {int(c['number'])}: Title?"
    j = run(settings, st)
    assert j.status == "done", "\n".join(j.lines)
    sdir = library.series_dir(settings, "Fake Series")
    assert set(library.books_holding(sdir)) == {c["name"] for c in st["chapters"]}
    fetched = len(state["fetched"])
    j = run(settings, st)
    assert j.status == "done" and len(state["fetched"]) == fetched and j.skipped == [1, 2]


def book_pages(path):
    with zipfile.ZipFile(path) as z:
        return len([n for n in z.namelist() if n.lower().endswith((".jpg", ".jpeg", ".png"))])


def test_a_book_made_incomplete_is_remade_when_its_last_chapter_arrives(site):
    settings, st, state = site
    settings["delete_volume_folder_after_convert"] = True
    every = list(st["chapters"])
    st["chapters"] = every[:3]                                    # chapter 4 isn't out yet
    j = run(settings, st)
    assert j.status == "done", "\n".join(j.lines)
    sdir = library.series_dir(settings, "Fake Series")
    assert library.list_books(sdir) == ["Fake Series v01 - A.cbz", "Fake Series v02 - A (incomplete).cbz"]
    half = book_pages(sdir / "Fake Series v02 - A (incomplete).cbz")
    st["chapters"] = every                                        # chapter 4 is out
    j = run(settings, st)
    assert j.status == "done", "\n".join(j.lines)
    assert library.list_books(sdir) == ["Fake Series v01 - A.cbz", "Fake Series v02 - A.cbz"]
    assert book_pages(sdir / "Fake Series v02 - A.cbz") >= 2 * half
    assert library.books_holding(sdir)["Chapter 4"] == "Fake Series v02 - A.cbz"
    assert not any("/c1/" in u or "/c2/" in u for u in state["fetched"][6 + 3:])     # volume 1 was left alone
    # converting alone, with a new chapter on disk beside an older book, is said out loud
    st["chapters"] = every + [{"id": "c5", "name": "Chapter 5", "number": 5.0}]
    st["mapping"] = [{"volume": 1, "start": 1, "end": 2}, {"volume": 2, "start": 3, "end": 5}]
    j = server.run_pipeline(settings, st, ["download", "organize"], [2], [])
    server.run_job(j)
    j = server.run_pipeline(settings, st, ["convert"], [2], [])
    server.run_job(j)
    assert j.status == "error" and "missing chapters that came later" in j.lines[-1]


def test_cancelling_a_conversion_leaves_no_work_folder(tmp_path, monkeypatch):
    made = []
    real = tempfile.mkdtemp

    def mkdtemp(*a, **k):
        made.append(real(*a, **k))
        return made[-1]
    monkeypatch.setattr(kcc.tempfile, "mkdtemp", mkdtemp)
    for n in range(1, 4):
        chapter_folder(tmp_path / "Volume 1" / f"Chapter {n}", pages=40)
    seen = []

    def cancel():
        return any("Processing" in ln or "Preparing" in ln or "Checking" in ln for ln in seen)
    with pytest.raises(RuntimeError, match="cancelled"):
        kcc.convert(kcc.command({}), tmp_path / "Volume 1", tmp_path / "Book", {"profile": "KPW6", "format": "CBZ"},
                    log=seen.append, cancel=cancel)
    assert made and not any(os.path.exists(d) for d in made)      # gone, although the converter had files open
    assert not kcc.ACTIVE


def test_work_folders_left_by_a_crash_are_swept_after_an_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(kcc.tempfile, "gettempdir", lambda: str(tmp_path))
    old, young, other = tmp_path / "kanzen-kcc-old", tmp_path / "kanzen-kcc-young", tmp_path / "someone-elses"
    for d in (old, young, other, tmp_path / "kanzen-in-old"):
        (d / "KCC-x").mkdir(parents=True)
        (d / "KCC-x" / "page.jpg").write_bytes(b"x")
    long_ago = os.path.getmtime(old) - 7200
    for d in (old, other, tmp_path / "kanzen-in-old"):
        os.utime(d, (long_ago, long_ago))
    assert kcc.sweep_temp() == 2
    assert sorted(d.name for d in tmp_path.iterdir()) == ["kanzen-kcc-young", "someone-elses"]


def test_chapters_long_before_the_volume_list_starts_are_left_out_of_it():
    chs = [{"name": f"c{n}", "number": float(n)} for n in range(1, 101)]
    a, v = volumes.assign(chs, [{"volume": 10, "start": 91, "end": 100}])
    assert len(v[10]["chapters"]) == 20 and v[10]["complete"]     # 81-90 are within one volume of it; fine as extras
    assert a["c1"] is None and a["c80"] is None and a["c81"] == 10 and list(v) == [10]      # and no made-up volume 11
    chs = [{"name": "Prologue", "number": 0.0}, {"name": "c0.5", "number": 0.5}] + [{"name": f"c{n}", "number": float(n)} for n in range(1, 7)]
    a, v = volumes.assign(chs, [{"volume": 1, "start": 1, "end": 3}, {"volume": 2, "start": 4, "end": 6}])
    assert a["Prologue"] == 1 and a["c0.5"] == 1 and v[1]["complete"]


def test_a_series_with_no_site_ends_its_last_volume_at_its_last_chapter(site):
    settings, _, _ = site
    sdir, st = local_series(settings, chapters=range(1, 13))       # 12 chapters, 5 to a volume
    st["chapters"] = [{"id": None, "name": f"Chapter {n}", "number": float(n)} for n in range(1, 13)]
    st["mapping"] = volumes.fixed(5, 12)
    st["mapping_source"] = "Fixed 5 chapters per volume"
    p = server.plan(settings, st)
    last = p["volumes"][-1]
    assert [len(v["chapters"]) for v in p["volumes"]] == [5, 5, 2]
    assert last["end"] == 12 and last["missing"] == [] and last["complete"] and last["suffix"] == ""
    assert "(incomplete)" not in last["base"] and "(incomplete)" not in last["folder"]
    st2 = {**st, "source": "fake", "id": "S1"}                     # on a site, volume 3 really is waiting for 13-15
    assert server.plan(settings, st2)["volumes"][-1]["missing"] == [13, 14, 15]
    assert volumes.clip([{"volume": 1, "start": 1, "end": 5}, {"volume": 2, "start": 6, "end": 10}], 3) == [{"volume": 1, "start": 1, "end": 3.0}]


def test_a_page_that_is_refused_is_not_asked_for_again(site, monkeypatch):
    settings, st, state = site
    calls = []

    def fetch(url, **kw):
        calls.append(url)
        if "/c2/" in url:
            raise net.Refused("That file is too large (test).")
        return jpg(len(calls))
    monkeypatch.setattr(library, "fetch", fetch)
    slept = []
    monkeypatch.setattr(server.Job, "sleep", lambda self, s: slept.append(s) or True)
    j = run(settings, st, actions=("download",))
    assert j.status == "error" and "Chapter 2" in j.lines[-1]
    assert sum("/c2/" in u for u in calls) <= 3 and 30 not in slept      # one go at its pages, no second pass
    assert any("Not tried again" in ln for ln in j.lines)


def test_an_archive_named_x_unpacks(tmp_path):
    import shutil
    import sys
    import tarfile
    if sys.platform != "win32" and not shutil.which("tar"):
        pytest.skip("no tar here")
    (tmp_path / "01.jpg").write_bytes(b"\xff\xd8\xff page one")
    for name in ("x.cbt", "unpack-1.cbt"):
        with tarfile.open(tmp_path / name, "w") as t:
            t.add(tmp_path / "01.jpg", "01.jpg")
        work = tmp_path / ("work " + name)
        work.mkdir()
        dest = kcc.prepare_input(tmp_path / name, work, log=lambda m: None)
        assert dest.name == name[:-4] and (dest / "01.jpg").is_file()
        assert sorted(x.name for x in dest.parent.iterdir()) == [dest.name]


# ---------------------------------------------------------------- round 2: updates
def run_helper_in(updater, tmp_path, script, args, cwd, env=None):
    import subprocess
    path = tmp_path / "helper.ps1"
    path.write_text(script, encoding="utf-8")
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path), "-AppPid", "0",
                           *args, "-Log", str(updater.LOG), "-Exe", "KanzenTestOnly.exe", "-Failed", str(updater.FAILED),
                           "-NoStart"], capture_output=True, text=True, timeout=180, cwd=str(cwd), env=env)


@pytest.mark.skipif(os.name != "nt", reason="the update helper is a Windows script")
def test_the_update_works_when_the_app_was_started_in_its_own_folder(tmp_path, monkeypatch):
    """The Start menu shortcut starts the app in its install folder, and the helper inherits that."""
    updater, inst, src = fake_install(tmp_path, monkeypatch)
    (inst / "KanzenTestOnly.exe").write_bytes(b"old")
    (src / "KanzenTestOnly.exe").write_bytes(b"new")
    started = []
    with monkeypatch.context() as m:
        m.setattr(updater.subprocess, "Popen", lambda cmd, **kw: started.append(kw))
        updater.apply()
    assert Path(started[0]["cwd"]).resolve() == Path(tempfile.gettempdir()).resolve()      # it isn't started there
    assert "-WorkingDirectory $Target" in updater._SCRIPT
    # and if it is (an older copy starting this helper), it steps out of the folder before swapping it
    r = run_helper_in(updater, tmp_path, updater._SCRIPT, ["-Source", str(src), "-Target", str(inst)], cwd=inst)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (inst / "KanzenTestOnly.exe").read_bytes() == b"new" and not updater.FAILED.exists()


class FakeGitHub:
    """A stand-in for api.github.com and its downloads, on this computer only."""
    def __init__(self):
        import hashlib
        import http.server
        self.installer = b"MZ fake installer " + os.urandom(2048)
        self.sha = hashlib.sha256(self.installer).hexdigest()
        self.name = "Kanzen-Setup-9.9.9.exe"
        self.releases, self.sums, self.status, self.hits, self.agents = {}, None, 200, [], []
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                outer.hits.append(self.path)
                outer.agents.append(self.headers.get("User-Agent", ""))
                assert "Authorization" not in self.headers
                body, code = None, outer.status
                if code == 200 and self.path.startswith("/api/releases/"):
                    rel = outer.releases.get(self.path[len("/api/releases/"):])
                    body, code = (json.dumps(rel).encode(), 200) if rel else (b'{"message": "Not Found"}', 404)
                elif code == 200 and self.path == "/dl/SHA256SUMS":
                    body = (outer.sums if outer.sums is not None else f"{outer.sha}  {outer.name}\n").encode()
                elif code == 200 and self.path.startswith("/dl/"):
                    body = outer.installer
                elif code == 200:
                    code = 404
                self.send_response(code)
                self.end_headers()
                self.wfile.write(body or b'{"message": "API rate limit exceeded"}')
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def release(self, key, tag, commit="f" * 40, published="2030-01-01T04:30:00Z", assets=None, **more):
        names = assets if assets is not None else [self.name, "SHA256SUMS"]
        self.releases[key] = {"tag_name": tag, "target_commitish": commit, "published_at": published, "draft": False,
                              "prerelease": key != "latest", "html_url": self.base + "/page",
                              "assets": [{"name": n, "size": len(self.installer), "browser_download_url": f"{self.base}/dl/{n}"}
                                         for n in names], **more}

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def github(tmp_path, monkeypatch):
    """A release build of version 1.0.0 (no build folder in build.json) that talks to a fake GitHub."""
    from kanzen import updater
    inst = tmp_path / "Programs" / "Kanzen"
    inst.mkdir(parents=True)
    (inst / "build.json").write_text(json.dumps({"version": "1.0.0", "build": "20261204081500", "commit": "abc1234"}), encoding="utf-8")
    (inst / updater.EXE_NAME).write_bytes(b"installed")
    gh = FakeGitHub()
    monkeypatch.setattr(updater, "EXE_DIR", inst)
    monkeypatch.setattr(updater, "REPO_API", gh.base + "/api")
    monkeypatch.setattr(updater, "FAILED", tmp_path / "last-update.failed")
    monkeypatch.setattr(updater, "LOG", tmp_path / "last-update.log")
    monkeypatch.setattr(updater, "_failure", None)
    monkeypatch.setattr(updater, "_rel", {"at": 0.0, "channel": None, "found": None, "error": "", "busy": False})
    monkeypatch.setattr(updater.paths, "SYSTEM", "Windows")
    monkeypatch.setattr(net, "configure", lambda *a, **k: None)
    monkeypatch.setattr(net, "_opener", net.urllib.request.build_opener(net.urllib.request.ProxyHandler({})))
    monkeypatch.setattr(net, "_handlers", [net.urllib.request.ProxyHandler({})])
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    # the stand-in is this computer over plain http: for these tests that is where release files may come from
    monkeypatch.setattr(updater, "DOWNLOAD_PREFIX", gh.base + "/dl/")
    monkeypatch.setattr(updater, "DOWNLOAD_SCHEME", "http")
    monkeypatch.setattr(updater, "DOWNLOAD_HOSTS", frozenset({"127.0.0.1"}))
    yield updater, gh, inst
    gh.close()


def test_a_release_build_finds_a_newer_stable_release(github):
    updater, gh, inst = github
    stable = {"updates": "stable"}
    assert updater.check(stable, wait=True)["available"] is None and updater.check(stable)["kind"] == "release"   # no release at all yet
    updater._rel["at"] = 0
    gh.release("latest", "v1.0.0")
    assert updater.check(stable, wait=True)["available"] is None                # the same version isn't newer
    updater._rel["at"] = 0
    gh.release("latest", "v1.0.1")
    info = updater.check(stable, wait=True)
    a = info["available"]
    assert info["enabled"] and a["kind"] == "stable" and a["version"] == "1.0.1" and a["build"] == "20300101043000"
    assert a["installer"]["name"] == gh.name and a["sums"].endswith("/dl/SHA256SUMS")
    assert all(u.startswith(paths.APP_NAME + "/") for u in gh.agents)           # says who is asking; no token is sent
    hits = len(gh.hits)
    assert updater.check(stable)["available"] == a and len(gh.hits) == hits     # remembered: GitHub isn't asked each time
    updater._rel["at"] -= updater.CHECK_EVERY + 1                               # six hours on, it looks again
    updater.check(stable, wait=True)
    assert len(gh.hits) == hits + 1
    assert updater.version_tuple("v1.10.0") > updater.version_tuple("1.9.9") and updater.version_tuple("nightly") is None
    for odd in ({"tag_name": "v2.0.0-beta"}, {"draft": True}, {"prerelease": True}):
        gh.release("latest", "v2.0.0")
        gh.releases["latest"].update(odd)
        updater._rel["at"] = 0
        assert updater.check(stable, wait=True)["available"] is None, odd
    for assets in ([gh.name], ["SHA256SUMS"], [gh.name, "Kanzen-Setup-9.9.8.exe", "SHA256SUMS"], []):
        gh.release("latest", "v2.0.0", assets=assets)                           # not the agreed shape: nothing to offer
        updater._rel["at"] = 0
        assert updater.check(stable, wait=True)["available"] is None, assets


def test_nightly_off_and_trouble_reaching_github(github):
    updater, gh, inst = github
    nightly = {"updates": "nightly"}
    gh.release("latest", "v1.0.1")
    gh.release("tags/nightly", "nightly", commit="abc1234" + "0" * 33)          # built from the commit this copy is
    assert updater.check(nightly, wait=True)["available"] is None
    updater._rel["at"] = 0
    gh.release("tags/nightly", "nightly", commit="d" * 40, published="2026-12-04T08:00:00Z")    # older than this build
    assert updater.check(nightly, wait=True)["available"] is None
    updater._rel["at"] = 0
    gh.release("tags/nightly", "nightly", commit="d" * 40, published="2026-12-05T04:30:00Z")
    a = updater.check(nightly, wait=True)["available"]
    assert a["kind"] == "nightly" and a["version"] == "nightly ddddddd" and a["build"] == "20261205043000"
    assert updater.check({"updates": "stable"}, wait=True)["available"]["version"] == "1.0.1"   # changing the choice asks afresh
    hits = len(gh.hits)
    off = updater.check({"updates": "off"}, wait=True)
    assert off["available"] is None and not off["enabled"] and off["kind"] == "release" and len(gh.hits) == hits
    assert updater.channel_of({"updates": "weekly"}) == "stable" and library.clean_settings({**library.default_settings(), "updates": "x"})["updates"] == "stable"
    assert library.default_settings()["updates"] == "stable"
    # rate-limited, or no connection: quiet, and what was found before is still offered
    updater.check(nightly, wait=True)
    for trouble in (403, 500):
        gh.status = trouble
        updater._rel["at"] = 0
        info = updater.check(nightly, wait=True)
        assert info["available"]["kind"] == "nightly" and updater._rel["error"]
    gh.close()
    updater._rel.update(at=0, channel=None, found=None)
    assert updater.check(nightly, wait=True)["available"] is None and updater._rel["error"]     # nothing raised
    gh.server = type("S", (), {"shutdown": lambda s: None, "server_close": lambda s: None})()


DMG = "Kanzen-9.9.9-mac.dmg"


def test_windows_updates_ignore_the_mac_dmg_in_a_release(github):
    updater, gh, inst = github                  # the fixture is a Windows copy
    gh.release("latest", "v9.9.9", assets=[gh.name, DMG, "SHA256SUMS"])
    a = updater.check({"updates": "stable"}, wait=True)["available"]
    assert a["installer"]["name"] == gh.name and not a.get("notify_only")
    assert not updater.INSTALLER_RE.match(DMG) and not updater.INSTALLER_RE.match("Kanzen-nightly-20261205-abcdef1-mac.dmg")
    sums = f"{'b' * 64}  {DMG}\n{gh.sha}  {gh.name}\n"                       # SHA256SUMS lists both files
    assert updater.checksum_for(sums, gh.name) == gh.sha and updater.checksum_for(sums, DMG) == "b" * 64
    gh.release("latest", "v9.9.9", assets=[DMG, "SHA256SUMS"])                # a release with only a Mac build
    updater._rel["at"] = 0
    assert updater.check({"updates": "stable"}, wait=True)["available"] is None


def mac_copy(updater, tmp_path, monkeypatch, info):
    """A Kanzen.app whose build.json is in Contents/Resources, as build_mac.sh makes it."""
    contents = tmp_path / "Applications" / "Kanzen.app" / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    (contents / "Resources" / "build.json").write_text(json.dumps(info), encoding="utf-8")
    monkeypatch.setattr(updater, "EXE_DIR", contents / "MacOS")
    monkeypatch.setattr(updater.paths, "SYSTEM", "Darwin")


def test_a_mac_copy_is_told_about_a_new_release_and_downloads_nothing(github, tmp_path, monkeypatch):
    updater, gh, inst = github
    mac_copy(updater, tmp_path, monkeypatch, {"version": "1.0.0", "build": "20261204081500", "commit": "abc1234"})
    stable = {"updates": "stable"}
    gh.release("latest", "v9.9.9", assets=[gh.name, "SHA256SUMS"])            # no Mac build in it: nothing to say
    assert updater.check(stable, wait=True)["available"] is None
    gh.release("latest", "v9.9.9", assets=[gh.name, DMG, "SHA256SUMS"])
    updater._rel["at"] = 0
    info = updater.check(stable, wait=True)
    a = info["available"]
    assert info["kind"] == "release" and info["enabled"] and info["notify_only"] and info["current"]["version"] == "1.0.0"
    assert a == {"kind": "stable", "version": "9.9.9", "build": "20300101043000", "notify_only": True,
                 "page": updater.RELEASES_PAGE}         # GitHub's page link wasn't the project's: the Releases page instead
    gh.release("latest", "v9.9.9", assets=[gh.name, DMG, "SHA256SUMS"],
               html_url=updater.RELEASES_PAGE + "/tag/v9.9.9")
    updater._rel["at"] = 0
    assert updater.check(stable, wait=True)["available"]["page"] == updater.RELEASES_PAGE + "/tag/v9.9.9"
    gh.release("tags/nightly", "nightly", commit="d" * 40, published="2026-12-05T04:30:00Z",
               assets=["Kanzen-nightly-20261205-ddddddd-mac.dmg", "SHA256SUMS"])
    n = updater.check({"updates": "nightly"}, wait=True)["available"]
    assert n["kind"] == "nightly" and n["notify_only"] and "installer" not in n
    off = updater.check({"updates": "off"}, wait=True)
    assert off["available"] is None and not off["enabled"]
    started = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda *a, **k: started.append(a))
    monkeypatch.setattr(updater.net, "download", lambda *a, **k: started.append(a))
    with pytest.raises(RuntimeError, match="Releases page"):
        updater.apply(stable)
    assert not started and not any(h.startswith("/dl/") for h in gh.hits)    # nothing fetched but GitHub's answer


def test_on_a_mac_the_update_bar_opens_the_release_page_instead_of_installing():
    js = app_js()
    assert 'a.notify_only ? "Download" : "Restart and update"' in js
    assert "if (UPD?.available?.notify_only) return openUrl(UPD.available.page);" in js


def test_a_mac_build_of_your_own_does_not_try_to_update_itself(github, tmp_path, monkeypatch):
    updater, gh, inst = github
    dist = tmp_path / "dist"
    (dist / paths.APP_NAME).mkdir(parents=True)
    mac_copy(updater, tmp_path, monkeypatch, {"version": "1.0.0", "build": "20261204081500", "dist": str(dist)})
    info = updater.check({"updates": "stable"}, wait=True)
    assert info["kind"] == "local" and not info["enabled"] and info["available"] is None and not gh.hits


@pytest.mark.skipif(os.name != "nt", reason="the update helper is a Windows script")
def test_the_installer_is_checked_before_it_is_run(github, monkeypatch, tmp_path):
    updater, gh, inst = github
    work = tmp_path / "temp"
    work.mkdir()
    monkeypatch.setattr(updater.tempfile, "gettempdir", lambda: str(work))
    real = tempfile.mkdtemp
    monkeypatch.setattr(updater.tempfile, "mkdtemp", lambda prefix="": real(prefix=prefix, dir=str(work)))
    started = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    gh.release("latest", "v1.0.1")
    s = {"updates": "stable"}
    left = lambda: sorted(p.name for p in work.iterdir() if p.is_dir())        # noqa: E731
    gh.sums = "0" * 64 + "  " + gh.name + "\n"                                  # the wrong checksum
    with pytest.raises(RuntimeError, match="doesn't match"):
        updater.apply(s)
    gh.sums = gh.sha + "  Kanzen-Setup-other.exe\n"                             # no line for this file
    with pytest.raises(RuntimeError, match="doesn't list"):
        updater.apply(s)
    gh.sums = None
    monkeypatch.setattr(updater, "MAX_INSTALLER", 1000)                         # far too large
    with pytest.raises(RuntimeError, match="larger"):
        updater.apply(s)
    gh.releases["latest"]["assets"][0]["size"] = 10                             # ... and a release that lies about it
    updater._rel["at"] = 0
    with pytest.raises(RuntimeError, match="couldn't be downloaded"):
        updater.apply(s)
    assert started == [] and left() == []                                       # nothing run, nothing left behind
    monkeypatch.setattr(updater, "MAX_INSTALLER", 400 * 1024 * 1024)
    gh.release("latest", "v1.0.1")
    updater._rel["at"] = 0
    assert updater.apply(s)["version"] == "1.0.1"
    (cmd, kw), = started
    args = dict(zip(cmd[cmd.index("-AppPid")::2], cmd[cmd.index("-AppPid") + 1::2]))
    got = Path(args["-Installer"])
    assert got.name == gh.name and got.read_bytes() == gh.installer and got.parent.parent == work
    assert args["-Target"] == str(inst) and args["-Failed"] == str(updater.FAILED) and Path(kw["cwd"]) == work
    script = Path(cmd[cmd.index("-File") + 1]).read_text(encoding="utf-8")
    assert all(f"'{a}'" in script for a in ("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"))


@pytest.mark.skipif(os.name != "nt", reason="the update helper is a Windows script")
def test_the_install_helper_runs_the_installer_and_reports_a_failure(github, tmp_path):
    updater, gh, inst = github
    out = tmp_path / "installer-was-run.txt"
    for code, ok in ((0, True), (3, False)):
        dl = tmp_path / f"kanzen-update-{code}"
        dl.mkdir()
        fake = dl / "Kanzen-Setup-9.9.9.cmd"                                   # stands in for the real installer
        fake.write_text(f'@echo off\r\necho %* > "%KZ_OUT%"\r\nexit /b {code}\r\n', encoding="ascii")
        out.unlink(missing_ok=True)
        r = run_helper_in(updater, tmp_path, updater._INSTALL_SCRIPT, ["-Installer", str(fake), "-Target", str(inst)],
                          cwd=inst, env={**os.environ, "KZ_OUT": str(out)})
        assert r.returncode == (0 if ok else 1), r.stdout + r.stderr
        assert out.read_text().split() == ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS",
                                           f'/DIR="{inst}"']          # into the copy that is running
        assert not dl.exists()                                                 # the download is cleaned up either way
        assert updater.FAILED.exists() != ok
        if not ok:
            assert "code 3" in updater.FAILED.read_text(encoding="utf-8-sig") and "still installed" in updater.check({"updates": "off"})["failed"]
    assert (inst / updater.EXE_NAME).read_bytes() == b"installed"


def test_updating_from_github_goes_through_the_same_door(app, github, monkeypatch):
    url, lib = app
    updater, gh, inst = github
    gh.release("latest", "v1.0.1")
    monkeypatch.setattr(updater, "download_installer", lambda found: Path("C:/nowhere/Kanzen-Setup-9.9.9.exe"))
    started = []
    monkeypatch.setattr(updater, "_start_helper", lambda script, args: started.append(args))
    monkeypatch.setattr(server, "stop", lambda: None)             # the real thing closes the app here
    call(url, "settings", {"updates": "stable"})
    updater.check(library.load_settings(), wait=True)
    assert call(url, "update")["available"]["version"] == "1.0.1"
    busy = server.Job("a download", lambda job: None)
    busy.status = "running"
    server.JOBS.append(busy)
    try:
        assert status_of(url, "api/update", body={}) == 409 and started == []
    finally:
        server.JOBS.remove(busy)
    assert call(url, "update", {})["updating_to"]["version"] == "1.0.1" and started[0][0] == "-Installer"
    call(url, "settings", {"updates": "off"})
    assert call(url, "update")["available"] is None and status_of(url, "api/update", body={}) == 400


def test_the_installer_leaves_settings_and_the_library_alone():
    iss = (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
    sections = set(__import__("re").findall(r"^\[(\w+)\]", iss, __import__("re").M))
    assert sections == {"Setup", "Tasks", "Files", "Icons", "Run"}             # nothing that deletes: no [InstallDelete], [UninstallDelete], [Code]
    assert "{userappdata}" not in iss.lower() and "appdata}\\kanzen" not in iss.lower()
    assert 'DestDir: "{app}"' in iss and "AppId={{105A40F7-82E9-49AA-88E6-504D4E90F924}" in iss     # one install, updated in place


# ---------------------------------------------------------------- round 2, B6 to B10: the page
def test_a_series_without_a_cover_of_its_own_is_not_an_error(app):
    url, lib = app
    import urllib.request
    req = urllib.request.Request(url + "api/cover?title=No%20Such%20Series&volume=1", headers={server.TOKEN_HEADER: server.TOKEN})
    with urllib.request.urlopen(req, timeout=10) as r:                       # it used to be a 404 on every page
        assert r.status == 204 and r.read() == b""


def test_the_page_says_what_it_does_for_people_who_cannot_see_it():
    from pathlib import Path
    static = Path(server.__file__).parent / "static"
    js, html = app_js(), (static / "index.html").read_text("utf-8")
    reader = (static / "js" / "reader.js").read_text("utf-8")
    card = js[js.index('class="lcard"'):].split(">", 1)[0]
    assert 'role="button"' not in card and 'tabindex="0"' in card and "aria-label" in card   # it holds a real button
    pick = js[js.index('class="vc-pick"'):].split("</button>", 1)[0]
    assert 'role="checkbox"' in pick and "warn" in pick                      # the warning is part of what is read out
    vcard = js[js.index('<div class="vcard'):].split(">", 1)[0]
    assert "role=" not in vcard                                             # the buttons are beside the checkbox, not in it
    assert 'aria-label="Refresh library"' in html and 'id="outDir" placeholder="Next to the originals" aria-label="Save to"' in html
    assert 'aria-expanded="false"' in html[html.index('id="activityToggle"') - 80:html.index('id="activityToggle"') + 200]
    assert 'aria-label="Read ${esc(c.name)}"' in js and "Skipped: book already made" in js and '"Already made"' in js
    assert "Select not made" in html and "Select missing" not in html
    assert "const flip = rtl() && paged()" in reader and "Not in a volume yet" not in reader


# ---------------------------------------------------------------- round 2, B13 and B14: what people are told
def test_the_installer_shows_the_licence_of_the_whole_build_not_only_mit():
    iss = (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
    assert "LicenseFile=licence-notice.txt" in iss
    notice = (ROOT / "packaging" / "licence-notice.txt").read_text(encoding="utf-8")
    assert "MIT" in notice and "GNU General Public License version 3 or later" in notice and "Affero" in notice
    assert "GPL-3.0.txt" in notice and "AGPL-3.0.txt" in notice and "https://github.com/fujiason/kanzen" in notice
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "AGPL-3.0-or-later" not in notices and "Copyright (c) 2026 Affaan Mustafa" in notices.split("## Licence texts")[1]


def test_every_guide_gives_the_same_python_and_the_same_install_line():
    line = "python -m pip install -r requirements.txt -r requirements-dev.txt -c requirements-lock.txt"
    for name in ("README.md", "CONTRIBUTING.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert line in text and "Python 3.13" in text and "3.10" not in text and "Activate.ps1" in text, name
    assert "3.10" not in (ROOT / "build_windows.bat").read_text(encoding="utf-8")
    assert "-c requirements-lock.txt" in (ROOT / "Start Kanzen.bat").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert readme.index("## Download and install") < readme.index("## Using it") < readme.index("## Building")
    assert "SHA256SUMS" in readme and "SmartScreen" in readme and "WebView2" in readme


# ================================================================ audit round 3
# ---------------------------------------------------------------- C1: books under another name are this volume's books
def zip_names(book):
    with zipfile.ZipFile(book) as z:
        return z.namelist()


@pytest.mark.parametrize("shape", ["no authors", "authors and a note"])
def test_a_book_under_another_name_is_not_made_twice(site, shape):
    settings, _, _ = site
    sdir, st = local_series(settings, title="Old Books")
    st["authors"] = "" if shape == "authors and a note" else "Some Author"        # what series.json would give today
    names = {"no authors": ["Old Books v01.cbz", "Old Books v02.cbz"],
             "authors and a note": ["Old Books v01 - Kanata Hoshi & Chika Mizube (cover missing).cbz",
                                    "Old Books v02 - Kanata Hoshi & Chika Mizube (incomplete).cbz"]}[shape]
    for n in names:
        (sdir / n).write_bytes(b"an older book, " + n.encode())
    p = server.plan(settings, st)
    assert [v["outputs"] for v in p["volumes"]] == [[names[0]], [names[1]]]      # recognised by their vNN
    assert all(v["cbz_exists"] and not v["stale"] for v in p["volumes"])
    j = pipeline(settings, st, ["organize", "convert"], [])
    assert j.status == "done" and j.skipped == [1, 2], "\n".join(j.lines)
    assert library.list_books(sdir) == names                                    # no duplicate beside them
    assert (sdir / names[0]).read_bytes().startswith(b"an older book")          # and they weren't touched
    # Replace existing books: now, and only now, the differently named book makes way for the new one
    j = pipeline(settings, st, ["organize", "convert"], [1], overwrite=True)
    assert j.status == "done", "\n".join(j.lines)
    new = library.out_base(settings, "Old Books", st["authors"], 1) + ".cbz"
    assert library.list_books(sdir) == sorted([new, names[1]])
    assert any("Chapter 1" in n for n in zip_names(sdir / new))


def test_the_apps_own_incomplete_book_still_makes_way_for_the_whole_one(site):
    settings, st, _ = site
    sdir = library.series_dir(settings, "Fake Series")
    every = list(st["chapters"])
    st["chapters"] = every[:3]                                                  # volume 2 has one of its two chapters
    assert run(settings, st).status == "done"
    assert library.list_books(sdir) == ["Fake Series v01 - A.cbz", "Fake Series v02 - A (incomplete).cbz"]
    st["chapters"] = every
    assert run(settings, st).status == "done"
    assert library.list_books(sdir) == ["Fake Series v01 - A.cbz", "Fake Series v02 - A.cbz"]


# ---------------------------------------------------------------- F1: an "(incomplete)" book that gets a chapter is rebuilt
def test_an_incomplete_book_whose_name_stays_the_same_is_still_rebuilt(site):
    settings, st, state = site
    settings["delete_volume_folder_after_convert"] = True
    every = list(st["chapters"]) + [{"id": "c5", "name": "Chapter 5", "number": 5.0}]
    st["mapping"] = [{"volume": 1, "start": 1, "end": 2}]                        # 3 and later: one trailing volume
    st["chapters"] = every[:3]
    assert run(settings, st).status == "done"
    sdir = library.series_dir(settings, "Fake Series")
    book = sdir / "Fake Series v02 - A (incomplete).cbz"
    assert book.is_file() and not any("Chapter 4" in n for n in zip_names(book))
    st["chapters"] = every[:4]                                                  # chapter 4 arrives: still "(incomplete)"
    j = run(settings, st)
    assert j.status == "done" and 2 not in j.skipped, "\n".join(j.lines)
    inside = zip_names(book)
    assert any("Chapter 3" in n for n in inside) and any("Chapter 4" in n for n in inside)
    assert library.list_books(sdir) == ["Fake Series v01 - A.cbz", "Fake Series v02 - A (incomplete).cbz"]
    fetched = len(state["fetched"])
    j = run(settings, st)                                                       # and then it is finished: nothing again
    assert j.status == "done" and j.skipped == [1, 2] and len(state["fetched"]) == fetched


# ---------------------------------------------------------------- F2: a series on this computer that grows
def test_a_local_series_that_gets_more_chapters_gets_them_into_its_book(site):
    settings, _, _ = site
    sdir, st = local_series(settings, title="Grows", chapters=range(1, 4))

    def chapters(n):
        return [{"id": None, "name": f"Chapter {k}", "number": float(k)} for k in range(1, n + 1)]
    st.update(chapters=chapters(3), mapping=volumes.fixed(5, 3), mapping_source="Fixed 5 chapters per volume")
    assert pipeline(settings, st, ["organize", "convert"], []).status == "done"
    book = sdir / "Grows v01 - A.cbz"
    assert book.is_file() and library.made_from(sdir)[book.name] == {"Chapter 1", "Chapter 2", "Chapter 3"}
    library.save_series_state(sdir, st)
    assert library.made_from(sdir)                                              # saving the series keeps the record
    for n in (4, 5):
        d = sdir / f"Chapter {n}"
        d.mkdir()
        (d / "01.jpg").write_bytes(jpg(n))
    st.update(chapters=chapters(5), mapping=volumes.fixed(5, 5))
    v = server.plan(settings, st)["volumes"][0]
    assert v["cbz_exists"] and v["stale"]
    row = next(r for r in server.library_rows(settings) if r["folder"] == sdir.name)
    assert row["status"]["state"] != "attention"            # loose chapters of a local series aren't a problem
    j = pipeline(settings, st, ["organize", "convert"], [])
    assert j.status == "done" and j.skipped == [], "\n".join(j.lines)
    assert any("Chapter 5" in n for n in zip_names(book)) and library.list_books(sdir) == [book.name]
    assert not server.plan(settings, st)["volumes"][0]["stale"]
    # a chapter dropped into the Volume folder by hand: the card says its book is behind
    d = sdir / "Volume 1" / "Chapter 6"
    d.mkdir()
    (d / "01.jpg").write_bytes(jpg(6))
    row = next(r for r in server.library_rows(settings) if r["folder"] == sdir.name)
    assert row["status"]["outdated"] == [1] and row["status"]["state"] == "attention"
    assert any("missing newer chapters" in c["text"] for c in row["status"]["chips"])


def test_a_local_series_is_never_told_to_download(site):
    settings, _, _ = site
    settings["delete_volume_folder_after_convert"] = True
    sdir, st = local_series(settings, title="Kept", chapters=(1,))
    assert pipeline(settings, st, ["organize", "convert"], [1]).status == "done"        # chapter 1 is now only in the book
    d = sdir / "Chapter 2"
    d.mkdir()
    (d / "01.jpg").write_bytes(jpg(2))
    j = pipeline(settings, st, ["organize", "convert"], [1])
    assert j.status == "error" and "Download" not in j.lines[-1] and "another volume" in j.lines[-1]
    assert len(library.list_books(sdir)) == 1


# ---------------------------------------------------------------- F3: chapters before the first known volume
def test_chapters_before_the_volume_list_are_named_for_what_they_are(site):
    settings, st, _ = site
    st["chapters"] = [{"id": f"c{n}", "name": f"Chapter {n}", "number": float(n)} for n in range(1, 31)]
    st["mapping"] = [{"volume": 3, "start": 21, "end": 30}]
    p = server.plan(settings, st)
    assert len(p["uncovered"]) == 10 and p["uncovered"][0] == "Chapter 1"        # 11 to 20 join volume 3 (one volume's length)
    sdir = library.series_dir(settings, "Fake Series")
    library.save_series_state(sdir, st)
    row = next(r for r in server.library_rows(settings) if r["folder"] == sdir.name)
    chip = next(c for c in row["status"]["chips"] if "not covered by the volume list" in c["text"])
    assert chip["text"].startswith("10 chapters") and "Volume map" in chip["title"]


# ---------------------------------------------------------------- U4: names that could point somewhere else
def test_a_site_name_that_is_a_path_is_never_looked_up_as_one(tmp_path):
    sdir = tmp_path / "lib" / "Series"
    sdir.mkdir(parents=True)
    (tmp_path / "lib" / "Other").mkdir()
    (tmp_path / "lib" / "Other" / "page.jpg").write_bytes(b"x")
    for bad in ("..\\Other", "../Other", "..", ".", str(tmp_path / "lib" / "Other"), "C:Other", "a/b", "x\\y"):
        names = library.chapter_names(sdir, bad)
        assert bad not in names and all("/" not in n and "\\" not in n and ":" not in n and n not in ("..", ".") for n in names), bad
    assert library.chapter_names(sdir, "Chapter 1")[0] == "Chapter 1"
    assert library.chapter_names(sdir, "Chapter 1. ")[0] == "Chapter 1. "       # an older folder name is still found

    class Site:
        NAME, KEY, PAGE_HEADERS = "Fake", "fake", {}
        chapter_pages = staticmethod(lambda cid: [])
    with pytest.raises(RuntimeError):                                            # "no pages", not "exists"
        library.download_chapter(sdir, {"id": "c1", "name": "..\\Other"}, Site)


def test_a_cover_is_never_read_or_written_in_the_library_itself(app):
    url, lib = app
    for title in ("", "...", "?", ".."):
        q = urllib.parse.urlencode({"title": title, "volume": 1})
        assert status_of(url, "api/cover?" + q) == 400, title
        assert status_of(url, "api/cover/upload?" + q, body=jpg(1)) == 400, title
        assert status_of(url, "api/cover/remove", body={"title": title, "volume": 1}) == 400, title
        assert status_of(url, "api/cover/mangadex", body={"title": title, "md_id": "x"}) == 400, title
    assert not (Path(lib) / "covers").exists()


# ---------------------------------------------------------------- UI 2 and 4: trouble is called trouble
def test_a_check_that_reached_no_site_fails_and_says_so(site, monkeypatch):
    settings, st, _ = site
    for title in ("One", "Two"):
        library.save_series_state(library.series_dir(settings, title), {**st, "title": title})

    def down(sid):
        raise OSError("no route (test)")
    monkeypatch.setattr(sources.SOURCES["fake"], "chapters", down, raising=False)
    j = server.check_updates(settings)
    server.run_job(j)
    assert j.status == "error" and "None of the series could be checked" in j.lines[-1] and "One, Two" in j.lines[-1]
    calls = []

    def half(sid):
        calls.append(sid)
        if len(calls) == 1:
            raise OSError("no route (test)")
        return st["chapters"]
    monkeypatch.setattr(sources.SOURCES["fake"], "chapters", half, raising=False)
    j = server.check_updates(settings)
    server.run_job(j)
    assert j.status == "error" and "1 of 2 series couldn't be checked" in j.lines[-1]
    monkeypatch.setattr(sources.SOURCES["fake"], "chapters", lambda sid: st["chapters"], raising=False)
    j = server.check_updates(settings)
    server.run_job(j)
    assert j.status == "done"


def test_a_site_that_cannot_be_searched_is_a_502_with_its_reason(app, monkeypatch):
    url, lib = app
    import types

    def down(q):
        raise OSError("no route (test)")
    monkeypatch.setitem(sources.SOURCES, "fake", types.SimpleNamespace(KEY="fake", NAME="Fake site", search=down))
    call(url, "settings", {"sites": list(sources.SOURCES)})
    with pytest.raises(urllib.error.HTTPError) as e:
        call(url, "search?q=x&source=fake")
    assert e.value.code == 502 and "Fake site" in json.loads(e.value.read())["error"]
    with pytest.raises(server.Refused):
        server.search_sources("x", "fake")


# ---------------------------------------------------------------- U1 to U3: the updater takes nothing on trust
def test_release_files_only_come_from_this_projects_releases():
    from kanzen import updater
    ok = "https://github.com/fujiason/kanzen/releases/download/v1.0.1/Kanzen-Setup-1.0.1.exe"
    assert updater.asset_url_ok(ok)
    for bad in ("http://github.com/fujiason/kanzen/releases/download/v1.0.1/Kanzen-Setup-1.0.1.exe",
                "https://github.com/someone/else/releases/download/v1/Kanzen-Setup-1.0.1.exe",
                "https://github.com.evil.example/fujiason/kanzen/releases/download/v1/x.exe",
                "https://evil.example/https://github.com/fujiason/kanzen/releases/download/v1/x.exe",
                "file:///C:/Kanzen-Setup-1.0.1.exe", "", None):
        assert not updater.asset_url_ok(bad), bad
    for host in ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"):
        assert updater.download_host_ok(f"https://{host}/x")
    for bad in ("http://github.com/x", "https://raw.githubusercontent.com/x", "https://evil.example/x",
                "https://user@github.com/x", "https://github.com.evil.example/x", "ftp://github.com/x"):
        assert not updater.download_host_ok(bad), bad
    names = ["Kanzen-Setup-1.0.1.exe", "Kanzen-Setup-nightly-20261204-0a1b2c3.exe"]
    assert all(updater.INSTALLER_RE.match(n) for n in names)
    for bad in ("Kanzen-Setup-1.0.exe", "Kanzen-Setup-1.0.1.exe.cmd", "Kanzen-Setup-..exe", "Kanzen-Setup-1.0.1 .exe",
                "x/Kanzen-Setup-1.0.1.exe", "Kanzen-Setup-nightly.exe", "Kanzen-Setup-nightly-20261204-XYZ1234.exe"):
        assert not updater.INSTALLER_RE.match(bad), bad


def test_a_release_whose_files_are_somewhere_else_is_not_offered(github):
    updater, gh, inst = github
    gh.release("latest", "v1.0.1")
    gh.releases["latest"]["assets"][0]["browser_download_url"] = "http://127.0.0.1:1/elsewhere/" + gh.name
    assert updater.check({"updates": "stable"}, wait=True)["available"] is None
    updater._rel["at"] = 0
    gh.release("latest", "v1.0.1", assets=["Kanzen-Setup-evil.exe", "SHA256SUMS"])
    assert updater.check({"updates": "stable"}, wait=True)["available"] is None


def test_a_download_that_is_sent_somewhere_else_is_refused(github, tmp_path, monkeypatch):
    import http.server
    updater, gh, inst = github
    hits = []

    class Away(http.server.BaseHTTPRequestHandler):       # another server: what a redirect must never reach
        def log_message(self, *a):
            pass

        def do_GET(self):
            hits.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(gh.installer)
    away = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Away)
    threading.Thread(target=away.serve_forever, daemon=True).start()
    try:
        elsewhere = f"http://localhost:{away.server_address[1]}/x"              # same computer, another host name
        assert not updater.download_host_ok(elsewhere)
        with pytest.raises(net.Refused):
            net.download(elsewhere, tmp_path / "a.exe", 10 ** 6, allow=updater.download_host_ok)
        with pytest.raises(net.Refused):
            net.fetch(elsewhere, allow=updater.download_host_ok, retries=1)
        assert hits == [] and not (tmp_path / "a.exe").exists()                 # refused before anything was asked

        class Redirects(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", elsewhere)
                self.end_headers()
        hop = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Redirects)
        threading.Thread(target=hop.serve_forever, daemon=True).start()
        try:
            start = f"http://127.0.0.1:{hop.server_address[1]}/dl/{gh.name}"
            with pytest.raises(net.Refused):
                net.download(start, tmp_path / "b.exe", 10 ** 6, allow=updater.download_host_ok)
            with pytest.raises(net.Refused):
                net.fetch(start, allow=updater.download_host_ok, retries=1)
            assert hits == [] and not (tmp_path / "b.exe").exists()
            net.download(start, tmp_path / "c.exe", 10 ** 6)                    # without the rule it would have followed
            assert hits == ["/x"]
        finally:
            hop.shutdown()
            hop.server_close()
    finally:
        away.shutdown()
        away.server_close()


def test_a_download_has_a_deadline_for_the_whole_of_it(monkeypatch, tmp_path):
    clock = [0.0]

    class Slow(Stream):
        def read(self, n=-1):
            clock[0] += 30                                                      # every read takes half a minute
            return super().read(min(n, 10) if n > 0 else 10)

    class Opener:
        def open(self, req, timeout=None):
            return Slow(10 ** 9)
    monkeypatch.setattr(net, "_opener", Opener())
    monkeypatch.setattr(net.time, "monotonic", lambda: clock[0])
    with pytest.raises(TimeoutError):
        net.download("https://example.invalid/slow", tmp_path / "slow.exe", 10 ** 10, deadline=600)
    assert clock[0] <= 700 and not (tmp_path / "slow.exe").exists()


def test_checksums_and_versions_are_read_strictly():
    from kanzen import updater
    h = "a" * 64
    assert updater.checksum_for(f"\ufeff{h}  Kanzen-Setup-1.0.1.exe\n", "Kanzen-Setup-1.0.1.exe") == h    # a BOM is not part of it
    assert updater.checksum_for(f"{h} *Kanzen-Setup-1.0.1.exe", "Kanzen-Setup-1.0.1.exe") == h
    assert updater.checksum_for(f"{h}  sub/Kanzen-Setup-1.0.1.exe\n", "Kanzen-Setup-1.0.1.exe") is None    # another file
    assert updater.checksum_for(f"{h}  ..\\Kanzen-Setup-1.0.1.exe\n", "Kanzen-Setup-1.0.1.exe") is None
    assert updater.version_tuple("v1.2.0") == updater.version_tuple("1.2") == updater.version_tuple("1.2.0.0")
    assert updater.version_tuple("1.0.0") < updater.version_tuple("1.0.1") < updater.version_tuple("1.1") < updater.version_tuple("2")
    assert updater.version_tuple("0.0") == (0,) and updater.version_tuple("1.2-beta") is None


def test_only_one_update_at_a_time_and_nothing_starts_meanwhile(github, monkeypatch):
    updater, gh, inst = github
    gh.release("latest", "v1.0.1")
    s = {"updates": "stable"}
    started, inside, go = [], threading.Event(), threading.Event()
    real = updater.download_installer

    def slow(found):
        inside.set()
        assert go.wait(20)
        return real(found)
    monkeypatch.setattr(updater, "download_installer", slow)
    monkeypatch.setattr(updater, "_start_helper", lambda script, args: started.append(args))
    result = []
    t = threading.Thread(target=lambda: result.append(updater.apply(s)))
    t.start()
    assert inside.wait(20) and updater.updating()
    with pytest.raises(RuntimeError, match="already"):                          # a second click, or a second window
        updater.apply(s)
    with pytest.raises(server.Refused) as e:                                    # and no job starts under it
        server.submit("anything", lambda job: None)
    assert e.value.code == 409
    go.set()
    t.join(20)
    assert result and result[0]["version"] == "1.0.1" and len(started) == 1
    assert updater.updating()                                                   # handed over: the app is about to close
    with pytest.raises(RuntimeError, match="already"):
        updater.apply(s)
    # a job that began while the installer was downloading stops the update, and the download is removed
    updater._handed_over = 0.0
    monkeypatch.setattr(updater, "download_installer", real)
    seen = []
    monkeypatch.setattr(updater, "_start_helper", lambda script, args: seen.append(args))
    before = set(Path(tempfile.gettempdir()).glob("kanzen-update-*"))
    with pytest.raises(RuntimeError, match="started meanwhile"):
        updater.apply(s, busy=lambda: True)
    assert seen == [] and not updater.updating()
    assert set(Path(tempfile.gettempdir()).glob("kanzen-update-*")) == before


def test_an_update_waits_for_a_look_at_github_that_is_under_way(github, monkeypatch):
    updater, gh, inst = github
    gh.release("latest", "v1.0.1")
    s = {"updates": "stable"}
    inside, go = threading.Event(), threading.Event()
    real = updater.find_release

    def slow(channel, cur):
        inside.set()
        assert go.wait(20)
        return real(channel, cur)
    monkeypatch.setattr(updater, "find_release", slow)
    assert updater.check(s)["available"] is None and inside.wait(20)            # the background look has begun
    threading.Timer(0.3, go.set).start()
    assert updater.check(s, wait=True)["available"]["version"] == "1.0.1"       # not "no update": it waited


@pytest.mark.skipif(os.name != "nt", reason="the update helper is a Windows script")
def test_the_helper_script_is_written_where_nobody_else_can_have_put_one(github, monkeypatch):
    updater, gh, inst = github
    calls = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **kw: calls.append(cmd))
    updater._start_helper("# nothing", ["-Source", "x"])
    updater._start_helper("# nothing", ["-Source", "x"])
    a, b = (Path(c[c.index("-File") + 1]) for c in calls)
    assert a != b and a.parent != b.parent and a.parent.name.startswith("kanzen-helper-")
    assert a.parent.parent == Path(tempfile.gettempdir()) and [f.name for f in a.parent.iterdir()] == ["update.ps1"]
    assert not (Path(tempfile.gettempdir()) / "Kanzen-update.ps1").exists()


def test_the_test_run_has_a_temp_folder_of_its_own():
    import conftest
    assert Path(tempfile.gettempdir()) == Path(conftest.TMP) and os.environ["TEMP"] == conftest.TMP
    assert Path(conftest.TMP).name.startswith("kanzen-test-tmp-")


# ---------------------------------------------------------------- round 3: the page
def test_the_theme_is_set_before_the_page_is_drawn(app):
    url, lib = app
    with urllib.request.urlopen(url, timeout=10) as r:
        html = r.read().decode("utf-8")
    head = html[:html.index("</head>")]
    assert '<script src="js/theme.js"></script>' in head                        # in the head, and not deferred
    with urllib.request.urlopen(url + "js/theme.js", timeout=10) as r:
        js = r.read().decode("utf-8")
    assert "kanzen-theme" in js and "prefers-color-scheme" in js
    app_js = page_files.app_js()
    assert 'store.set("theme", t)' in app_js


def test_searching_every_site_can_leave_out_the_one_that_just_failed(monkeypatch):
    import types
    asked = []

    def make(key):
        def search(q):
            asked.append(key)
            return [{"id": key, "title": q}]
        return types.SimpleNamespace(KEY=key, NAME=key.title(), search=search)
    monkeypatch.setattr(sources, "SOURCES", {k: make(k) for k in ("one", "two", "three")})
    r = server.search_sources("x", "all", skip="two")
    assert sorted(asked) == ["one", "three"] and len(r["results"]) == 2 and r["errors"] == []
    assert server.search_sources("x", "all")["results"] and sorted(asked[2:]) == ["one", "three", "two"]


def test_the_page_round_3_wording_and_roles():
    static = Path(server.__file__).parent / "static"
    js, html = app_js(), (static / "index.html").read_text("utf-8")
    reader, css = (static / "js" / "reader.js").read_text("utf-8"), app_css()
    assert "const openActivity = () => {};" in js                                # work never opens the drawer by itself
    assert js.index('$("#setupDlg").showModal();') < js.index("setupStep(0);              //")   # focus lands in the folder box
    assert 'id="setupLib" autocomplete="off" aria-label="Manga folder"' in html
    assert 'aria-expanded="false"' in html[html.index('id="rdList"'):html.index('id="rdList"') + 200]
    assert '$("#rdHelpClose").focus()' in reader and '"On this computer, ready to convert"' in js
    assert '"Skip setup" : "Close"' in js and "not covered by the volume list" in js
    assert ".rd-ch.cur .nm,.rd-ch.cur .st{color:var(--gray-c8)}" in css and "--gray-c8:#c8c8c8" in css and "--pico-primary-hover-background:#0a57d6" in css
    assert ".pill:hover{background:var(--soft2);color:var(--text)}" in css


def test_the_registry_tests_can_be_left_out():
    text = (ROOT / "tests" / "test_rename.py").read_text(encoding="utf-8")
    assert text.count("@pytest.mark.registry") == 3 and text.count("(machine):") == 3
    assert '-m "not registry"' in (ROOT / "README.md").read_text(encoding="utf-8")
    for name in ("Start Kanzen.bat", "build_windows.bat"):
        assert "py -3.13 -m venv" in (ROOT / name).read_text(encoding="utf-8"), name


# ================================================================ audit round 4
# ---------------------------------------------------------------- S1: only folders nobody else can write to are searched for tools
@pytest.mark.skipif(os.name != "nt", reason="Windows folders")
def test_tool_folders_exist_and_are_never_at_the_top_of_the_drive(tmp_path, monkeypatch):
    la, up, pf = tmp_path / "Local", tmp_path / "Profile", tmp_path / "Program Files"
    kindle = la / "Amazon" / "Kindle Previewer 3" / "lib" / "fc" / "bin"
    seven = pf / "7-Zip"
    kindle.mkdir(parents=True)
    seven.mkdir(parents=True)
    up.mkdir()
    for k, v in (("LOCALAPPDATA", la), ("USERPROFILE", up), ("ProgramFiles", pf), ("ProgramFiles(x86)", pf),
                 ("ProgramW6432", pf)):
        monkeypatch.setenv(k, str(v))
    monkeypatch.setattr(paths, "SYSTEM", "Windows")
    assert paths.tool_paths() == [str(kindle), str(seven)]                      # what is there, once each
    monkeypatch.setenv("PATH", "X")
    paths.extend_path()
    assert os.environ["PATH"].split(os.pathsep) == ["X", str(kindle), str(seven)]
    # with nothing set, nothing is added: not "\Amazon\KC2" on whatever drive the app was started from
    for k in ("LOCALAPPDATA", "USERPROFILE", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
        monkeypatch.delenv(k)
    assert paths.tool_paths() == []
    import inspect
    assert "C:\\Apps" not in inspect.getsource(paths) and "Apps\\" not in inspect.getsource(paths)


# ---------------------------------------------------------------- S2: the page never contains the token
def test_the_served_page_does_not_hold_the_token(app):
    import urllib.request
    url, lib = app
    for path in ["", "index.html"] + page_files.scripts() + page_files.styles():
        try:
            body = urllib.request.urlopen(url + path).read().decode("utf-8")
        except urllib.error.HTTPError:
            continue                                                            # not a page of its own: fine
        assert server.TOKEN not in body and "%APP_TOKEN%" not in body and 'name="app-token"' not in body, path
    assert status_of(url, "api/settings", token=False) == 403                   # and without it nothing answers
    # the app opens its own window with the token in the fragment, which is not sent to any server
    mine = server.page_url(url)
    assert mine == url + "#tk=" + urllib.parse.quote(server.TOKEN, safe="")
    assert urllib.parse.urlparse(mine).query == "" and urllib.parse.urlparse(mine).path == "/"
    # a second launch finds the running copy's token in this user's settings folder
    assert server.page_url(url, ours=False) == mine
    assert server.page_url("http://127.0.0.1:9/", ours=False) == "http://127.0.0.1:9/"    # no such copy: no token made up
    core = (Path(server.__file__).parent / "static" / "js" / "core.js").read_text("utf-8")
    assert 'history.replaceState(null, "", location.pathname + location.search)' in core
    assert 'sessionStorage.getItem("kanzen-token")' in core and "location.reload" not in core


def test_every_way_the_app_opens_its_page_carries_the_token():
    text = (ROOT / "kanzen" / "desktop.py").read_text(encoding="utf-8")
    assert "webbrowser.open(url)" not in text and "create_window(paths.APP_NAME, url" not in text
    assert text.count("server.page_url(url, ours=False)") == 2 and "create_window(paths.APP_NAME, server.page_url(url)" in text


# ---------------------------------------------------------------- S3: small hardening
def test_page_and_cover_addresses_must_be_https_on_a_public_host():
    for ok in ("https://cdn.example.com/a/1.jpg", "https://uploads.mangadex.org/covers/x/y.jpg", "https://8.8.8.8/x.png",
               "https://[2606:4700:4700::1111]/x", "HTTPS://Cdn.Example.com:8443/x"):
        assert net.public_https(ok), ok
    for bad in ("http://cdn.example.com/1.jpg", "https://localhost/x", "https://127.0.0.1:8765/api/file", "https://[::1]/x",
                "https://192.168.1.1/x", "https://10.0.0.5/x", "https://169.254.169.254/latest", "https://nas/x",
                "https://printer.local/x", "https://127.1/x", "https://0x7f.0.0.1/x", "https://2130706433/x",
                "https://user:pw@cdn.example.com/x", "https://app.localhost/x", "https://router.lan/x",
                "https://localhost./x", "file:///C:/x.jpg", "ftp://cdn.example.com/x", "https:///x", "", None,
                "https://cdn.example.com:port/x", "https://[fe80::1]/x", "https://0.0.0.0/x"):
        assert not net.public_https(bad), bad


def test_a_page_on_the_home_network_is_not_fetched(site, monkeypatch):
    settings, st, state = site
    asked = []

    class Opener:
        def open(self, req, timeout=None):
            asked.append(req.full_url)
            raise OSError("nothing here (test)")
    monkeypatch.setattr(net, "_opener", Opener())
    monkeypatch.setattr(net.urllib.request, "build_opener", lambda *a: Opener())
    monkeypatch.setattr(net.time, "sleep", lambda s: None)
    monkeypatch.setattr(library, "fetch", net.fetch)                             # the real one, with the fake network
    fake = sources.SOURCES["fake"]
    fake.chapter_pages = lambda cid: ["http://192.168.1.1/admin.jpg", "https://127.0.0.1:8765/x.jpg", "http://cdn.example.com/1.jpg"]
    j = run(settings, {**st, "chapters": st["chapters"][:1]}, ["download"])
    assert j.status == "error" and asked == []                                  # refused before anything was asked
    fake.chapter_pages = lambda cid: ["https://cdn.example.com/1.jpg"]
    run(settings, {**st, "chapters": st["chapters"][:1]}, ["download"])
    assert asked and set(asked) == {"https://cdn.example.com/1.jpg"}


def test_cover_addresses_from_a_site_are_checked(app):
    url, lib = app
    for bad in ("http://insecure.example/x.jpg", "https://127.0.0.1:1/x.jpg", "https://192.168.0.1/x.jpg", "https://localhost/x.jpg"):
        assert status_of(url, "api/img?" + urllib.parse.urlencode({"source": "mangadex", "url": bad})) == 400, bad


def test_links_inside_an_unpacked_archive_are_removed(tmp_path):
    import subprocess
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.jpg").write_bytes(b"mine")
    work = tmp_path / "work" / "book"
    (work / "ch").mkdir(parents=True)
    (work / "ch" / "001.jpg").write_bytes(b"page")
    link = work / "ch" / "lnk"
    if os.name == "nt":                                                         # a junction needs no special rights
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
        if r.returncode != 0:
            pytest.skip("couldn't make a junction here")
    else:
        os.symlink(outside, link)
    assert (link / "private.jpg").is_file()                                     # the way out is open
    assert kcc.drop_links(work) == 1
    assert not link.exists() and not os.path.lexists(link)
    assert (outside / "private.jpg").read_bytes() == b"mine"                     # what it pointed at is untouched
    assert sorted(p.name for p in work.rglob("*")) == ["001.jpg", "ch"] and kcc.drop_links(work) == 0


def test_a_title_that_starts_with_a_dash_is_still_a_title():
    a = kcc.build_args({"profile": "KPW6", "format": "CBZ"}, title="-o C:/elsewhere", author="--help")
    assert a[-2:] == ["--title=-o C:/elsewhere", "--author=--help"] and "-t" not in a and "-a" not in a
    kcc.paths.use_kcc()
    c2e = kcc._import()[0]
    opts = c2e.makeParser().parse_args(a + ["in"])
    assert opts.title == "-o C:/elsewhere" and opts.author == "--help" and opts.output is None


# ---------------------------------------------------------------- D1: a book made again under a new name replaces the old one
def test_a_stale_book_made_again_under_a_new_name_leaves_no_second_copy(site):
    settings, _, _ = site
    sdir, st = local_series(settings, chapters=(1, 2))
    assert pipeline(settings, st, ["organize", "convert"], [1]).status == "done"
    assert library.list_books(sdir) == ["Local v01 - A.cbz"]
    extra = sdir / "Volume 1" / "Chapter 1.5"                                    # a chapter that came later
    extra.mkdir()
    (extra / "01.jpg").write_bytes(jpg(7))
    st = {**st, "authors": "B", "chapters": st["chapters"][:1] + [{"id": None, "name": "Chapter 1.5", "number": 1.5}]
          + st["chapters"][1:]}                                                  # and the book's name changes with the authors
    v1 = server.plan(settings, st)["volumes"][0]
    assert v1["outputs"] == ["Local v01 - A.cbz"] and v1["stale"] and v1["base"] == "Local v01 - B"
    j = pipeline(settings, st, ["organize", "convert"], [1])
    assert j.status == "done", "\n".join(j.lines)
    assert library.list_books(sdir) == ["Local v01 - B.cbz"]                     # not both
    assert any("removed the older book Local v01 - A.cbz" in ln for ln in j.lines)
    assert not server.plan(settings, st)["volumes"][0]["stale"]


# ---------------------------------------------------------------- D2: offline, the site's reading order is kept
def test_the_saved_reading_order_is_kept_and_local_chapters_are_slotted_in(tmp_path):
    saved = {"source": "fake", "id": "S1",                                       # a series with a site: its order is the site's
             "chapters": [{"id": "1", "name": "Chapter 1", "number": 1.0}, {"id": "2", "name": "Chapter 2", "number": 2.0},
                          {"id": "x", "name": "Side Story 1", "number": None},
                          {"id": "3", "name": "Chapter 3", "number": 3.0}, {"id": "4", "name": "Chapter 4", "number": 4.0}]}
    for n in ("Chapter 1", "Chapter 2", "Side Story 1", "Chapter 3", "Chapter 4", "Chapter 2.5", "Chapter 0", "Extra 9", "Chapter 7"):
        (tmp_path / n).mkdir()
    names = [c["name"] for c in library.merged_chapters(saved, tmp_path)]
    assert names == ["Chapter 0", "Chapter 1", "Chapter 2", "Chapter 2.5", "Side Story 1", "Chapter 3", "Chapter 4",
                     "Chapter 7", "Extra 9"]
    # so the special stays in the volume it is in online, and Organize leaves it there
    mapping = [{"volume": 1, "start": 1, "end": 2}, {"volume": 2, "start": 3, "end": 4}]
    online, _ = volumes.assign(saved["chapters"], mapping)
    offline, _ = volumes.assign(library.merged_chapters(saved, tmp_path / "nothing-here"), mapping)
    assert offline == online and online["Side Story 1"] == 2
    assert [c["name"] for c in library.merged_chapters({}, tmp_path)][:2] == ["Chapter 0", "Chapter 1"]   # nothing saved: by number


# ---------------------------------------------------------------- D3: a chapter called "Volume 1 Extra" is a chapter
def test_a_chapter_named_like_a_volume_is_still_a_chapter(site):
    settings, _, _ = site
    sdir = library.series_dir(settings, "Gamma")
    for n in ("Chapter 1", "Chapter Volume 1 Extra"):
        (sdir / n).mkdir(parents=True)
        (sdir / n / "01.jpg").write_bytes(jpg(1))
    chapters = sources.usable_names([{"id": "g1", "name": "Chapter 1", "number": 1.0},
                                     {"id": "g2", "name": "Volume 1 Extra", "number": 1.5},
                                     {"id": "g3", "name": "Volume 2", "number": 2.0},
                                     {"id": "g4", "name": "Volume 03 (incomplete)", "number": 3.0}])
    assert [c["name"] for c in chapters] == ["Chapter 1", "Chapter Volume 1 Extra", "Chapter Volume 2",
                                             "Chapter Volume 03 (incomplete)"]       # never the name of a volume folder
    assert library.volume_dir_number(sdir / "Chapter Volume 1 Extra") is None
    assert sorted(library.scan_series(sdir)) == ["Chapter 1", "Chapter Volume 1 Extra"]
    st = {"source": "fake", "id": "G", "title": "Gamma", "authors": "", "chapters": chapters[:2],
          "mapping": [{"volume": 1, "start": 1, "end": 2}]}
    p = server.plan(settings, st)
    assert p["volumes"][0]["downloaded"] == 2                                   # counted, so not downloaded again
    library.organise(settings, sdir, p["assignment"], {v["volume"]: v for v in p["volumes"]}, log=lambda m: None)
    vol = sdir / p["volumes"][0]["folder"]
    assert sorted(d.name for d in vol.iterdir()) == ["Chapter 1", "Chapter Volume 1 Extra"]
    assert (vol / "Chapter Volume 1 Extra" / "01.jpg").is_file() and library.volume_dir_number(vol) == 1
    assert server.plan(settings, st)["volumes"][0]["downloaded"] == 2
    # a volume folder by its name alone: empty, or with the pages straight inside (see the flat-volume tests)
    for name, n in (("Volume 9", 9), ("Volume 07", 7), ("Volume 08 - A Title", 8)):
        (sdir / name).mkdir()
        (sdir / name / "001.jpg").write_bytes(jpg(3)) if n != 9 else None
        assert library.volume_dir_number(sdir / name) == n


# ---------------------------------------------------------------- D4: a series folder renamed by hand
def test_a_renamed_series_folder_is_worked_on_where_it_is(site):
    settings, _, _ = site
    sdir = Path(settings["library"]) / "Beta Renamed"
    for n in ("Chapter 1", "Chapter 2"):
        (sdir / "Volume 1" / n).mkdir(parents=True)
        (sdir / "Volume 1" / n / "01.jpg").write_bytes(jpg(2))
    chapters = [{"id": "b1", "name": "Chapter 1", "number": 1.0}, {"id": "b2", "name": "Chapter 2", "number": 2.0}]
    library._write_json(sdir / "series.json", {"source": "fake", "id": "B", "title": "Beta", "authors": "", "chapters": chapters,
                                               "mapping": [{"volume": 1, "start": 1, "end": 2}], "mapping_source": "x"})
    assert library.series_title(settings, sdir, "Beta") == "Beta Renamed"
    off = server.Handler.offline_series(None, settings, "Beta Renamed")
    assert off["title"] == "Beta Renamed" and off["id"] == "B"
    st = {"source": off["source"], "id": off["id"], "title": off["title"], "authors": "", "chapters": off["chapters"],
          "mapping": off["saved"]["mapping"]}
    p = server.plan(settings, st)
    assert Path(p["series_dir"]) == sdir and p["volumes"][0]["downloaded"] == 2  # nothing to download again
    row = next(r for r in library.library_overview(settings) if r["folder"] == "Beta Renamed")
    status = server.series_status(settings, row)
    assert status["known"] and status["not_converted"] == [1] and status["missing"] == []
    assert not (Path(settings["library"]) / "Beta").exists()
    # a title that still leads to its folder is kept as it is, punctuation and all
    odd = library.series_dir(settings, "Re:Zero?")
    odd.mkdir()
    assert library.series_title(settings, odd, "Re:Zero?") == "Re:Zero?" and library.series_title(settings, odd, "") == odd.name


# ---------------------------------------------------------------- D6: prologues in a list that counts them as 0.01, 0.02 ...
def test_prologues_get_the_numbers_the_volume_list_uses(site):
    settings, _, _ = site
    chapters = [{"id": None, "name": f"Prologue {n}", "number": None} for n in range(1, 5)] + \
               [{"id": None, "name": f"Chapter {n}", "number": float(n)} for n in (1, 2)]
    md = [{"volume": 1, "start": 0.01, "end": 0.02}, {"volume": 2, "start": 0.03, "end": 0.04}, {"volume": 3, "start": 1, "end": 2}]
    got = volumes.number_prologues(chapters, md)
    assert [c["number"] for c in got] == [0.01, 0.02, 0.03, 0.04, 1.0, 2.0] and chapters[0]["number"] is None
    p = server.plan(settings, {"title": "Berserk-like", "chapters": chapters, "mapping": md})
    assert p["assignment"] == {"Prologue 1": 1, "Prologue 2": 1, "Prologue 3": 2, "Prologue 4": 2, "Chapter 1": 3, "Chapter 2": 3}
    assert [v["chapters"] for v in p["volumes"]][:2] == [["Prologue 1", "Prologue 2"], ["Prologue 3", "Prologue 4"]]
    tenths = [{"volume": 1, "start": 0.1, "end": 0.4}, {"volume": 2, "start": 1, "end": 2}]
    assert [c["number"] for c in volumes.number_prologues(chapters, tenths)][:4] == [0.1, 0.2, 0.3, 0.4]
    # a list that has no such chapters changes nothing: prologues go with the chapter that follows them
    plain = [{"volume": 1, "start": 1, "end": 2}]
    assert volumes.number_prologues(chapters, plain) is chapters
    assert server.plan(settings, {"title": "Berserk-like", "chapters": chapters, "mapping": plain})["assignment"]["Prologue 3"] == 1
    other = [{"id": None, "name": "Prologue", "number": None}, {"id": None, "name": "Prologue 2 (redraw)", "number": None}]
    assert volumes.number_prologues(other, md) is other                          # only the plain "Prologue N" form


# ---------------------------------------------------------------- D7: nits
def test_an_empty_volume_list_is_not_every_volume(app):
    url, lib = app
    st = {"source": "local", "id": None, "title": "Empty Pick", "authors": "", "chapters": [], "mapping": []}
    body = json.dumps({"state": st, "actions": ["organize"], "volumes": []}).encode()
    assert status_of(url, "api/run", body=body) == 400
    assert not (lib / "Empty Pick").exists() and not any(j.series == "Empty Pick" for j in server.JOBS)


def test_the_volume_of_a_book_is_the_number_before_the_dash():
    for name, n in (("Fake Series v01 - A.cbz", 1), ("Area v51 v03 - Someone.cbz", 3), ("Area v51 v03 (incomplete) - A.epub", 3),
                    ("Title v12.cbz", 12), ("Title v07 (incomplete).kepub.epub", 7), ("Rev2 Story v04 - A B.cbz", 4),
                    ("v05 - A.cbz", 5), ("Title v03 extra scans.cbz", 3), ("Area v51 - The Story v03 - A.cbz", 3),
                    ("Title v02 (digital) (incomplete) - A.cbz", 2), ("No number.cbz", None), ("Revolver.cbz", None)):
        assert server.book_volume(name) == n, name


def test_a_plan_asked_for_while_a_folder_is_moving_is_tried_again(app, monkeypatch):
    url, lib = app
    real, calls = server.plan, []

    def flaky(s, st):
        calls.append(1)
        if len(calls) == 1:
            raise FileNotFoundError("Volume 1 was just renamed (test)")
        return real(s, st)
    monkeypatch.setattr(server, "plan", flaky)
    monkeypatch.setattr(server.time, "sleep", lambda s: None)
    st = {"source": "local", "id": None, "title": "Moving", "authors": "", "chapters": [], "mapping": []}
    assert call(url, "plan", st)["volumes"] == [] and len(calls) == 2


def test_convert_alone_keeps_a_complete_book_when_the_site_lists_one_more(site):
    settings, st, state = site
    assert run(settings, st).status == "done"
    sdir = library.series_dir(settings, "Fake Series")
    whole = ["Fake Series v01 - A.cbz", "Fake Series v02 - A.cbz"]
    assert library.list_books(sdir) == whole
    before = (sdir / whole[0]).read_bytes()
    more = {**st, "chapters": st["chapters"][:2] + [{"id": "c2x", "name": "Chapter 2.5", "number": 2.5}] + st["chapters"][2:]}
    v1 = server.plan(settings, more)["volumes"][0]
    assert v1["suffix"] == " (incomplete)" and v1["whole_books"] == [whole[0]] and not v1["outputs"]
    j = server.run_pipeline(settings, more, ["organize", "convert"], [1], [])
    server.run_job(j)
    assert j.status == "done" and j.skipped == [1], "\n".join(j.lines)
    assert library.list_books(sdir) == whole and (sdir / whole[0]).read_bytes() == before     # not traded for "(incomplete)"
    assert any("has every chapter that is here" in ln for ln in j.lines)
    j = server.run_pipeline(settings, more, ["download", "organize", "convert"], [1], [])     # with Download it is remade whole
    server.run_job(j)
    assert j.status == "done", "\n".join(j.lines)
    assert library.list_books(sdir) == whole and "Chapter 2.5" in "".join(zip_names(sdir / whole[0]))


# ---------------------------------------------------------------- U2, U3: a job says which volumes it is
def test_a_job_is_named_for_its_volumes_and_lists_them(site):
    settings, st, _ = site
    for vols, title in (([1, 2], "Volumes 1 to 2"), ([2], "Volume 2"), (["2", 2], "Volume 2"), ([1, 3], "Volumes 1, 3"),
                        (list(range(1, 9)) + [12], "Volumes 1 to 12 (9 of them)")):
        j = server.run_pipeline(settings, st, ["download", "organize", "convert"], vols, [])
        assert j.title == title and j.view()["volumes"] == sorted({int(v) for v in vols}), title
        assert j.view()["steps"] == ["download", "organize", "convert"] and j.series == "Fake Series"
    j = server.run_pipeline(settings, st, ["organize", "convert"], None, [])
    assert j.title == "Organize + Convert" and j.view()["volumes"] is None
    assert server.Job("Check for new chapters", lambda job: None).view()["volumes"] is None


# ---------------------------------------------------------------- U6: names are turned round only when the order is known
def test_a_name_is_swapped_only_when_the_family_name_is_known():
    from kanzen import metadata
    assert metadata.western_name("SHIRAHAMA Kamome") == "Kamome Shirahama"
    assert metadata.western_name("Kamome SHIRAHAMA") == "Kamome Shirahama"
    assert metadata.western_name("Aya Lindqvist") == "Aya Lindqvist"            # was "Lindqvist Aya"
    assert metadata.western_name("Hoshi Kanata", family_first=True) == "Kanata Hoshi"
    assert metadata.western_name("ONE") == "ONE" and metadata.western_name("Kim Jung Gi", True) == "Kim Jung Gi"
    on, off = {"swap_name_order": True}, {"swap_name_order": False}
    md = {"authors": ["Hoshi Kanata"], "artists": ["Mori Rin"]}
    assert server.suggest_authors(on, ["Aya Lindqvist"], md) == "Kanata Hoshi & Rin Mori"      # MangaDex: family first
    assert server.suggest_authors(off, ["Aya Lindqvist"], md) == "Hoshi Kanata & Mori Rin"
    assert server.suggest_authors(on, ["Aya Lindqvist", "HOSHI Kanata"], None) == "Aya Lindqvist & Kanata Hoshi"
    assert server.suggest_authors(on, ["Hoshi Kanata"], None, family_first=True) == "Kanata Hoshi"   # MangaDex as the site
    assert server.suggest_authors(on, ["Hoshi Kanata"], {"authors": [], "artists": []}) == "Hoshi Kanata"


# ---------------------------------------------------------------- D5, U1 to U8: the page
def test_the_page_round_4_wording_and_wiring():
    static = Path(server.__file__).parent / "static"
    js, html = app_js(), (static / "index.html").read_text("utf-8")
    reader, css = (static / "js" / "reader.js").read_text("utf-8"), app_css()
    # D5: a made-up volume size is never used unseen
    assert 'id="fixedNote"' in html and "Volume info wasn't found; chapters will be grouped ${fixedPer()} per volume." in js
    assert "if (S.offline && !S.id) findVolumeList();" in js and "S.fixed_guess = !chosen && /^Fixed/.test(r.source);" in js
    assert "if (S.fixed_guess && !CFG?.advanced && actions.some(a => a !== \"download\"))" in js
    assert js.index("if (S.fixed_guess && !CFG?.advanced") < js.index('await api("run"')        # asked before it starts
    assert 'fetchMapping($("#mapSource").value, true)' in js                    # chosen by hand: not a guess
    # U1: no broken-picture marks, the number behind a loading picture, only changed tiles drawn again
    assert '$("#volGrid").addEventListener("error"' in js and "}, true);" in js[js.index('$("#volGrid").addEventListener("error"'):][:500]
    assert ".vc-img::before{content:attr(data-n)" in css and 'class="vc-img" data-n="${v.volume}"' in js
    assert "if (html === old[i]) return;" in js and '$("#volGrid").innerHTML = vols.map' not in js
    # U2: the state never wraps under a long job name
    assert ".job .js>span:first-child{min-width:0" in css and ".job .js .state,.job .js>.steps+span{flex:none;white-space:nowrap}" in css
    # U3: volumes a job is already working on are not offered again
    assert '"In Activity"' in js and '"Already being made. Follow it in Activity."' in js and "lastJobs = jobs;" in js
    assert "const vols = [...selected].filter(v => !busy(v)).sort((a, b) => a - b);" in js
    # U4: the reader's bars hide again after a toolbar button was used
    assert "if (used) { e.preventDefault(); leaveChrome(); }" in reader
    assert 'document.activeElement?.closest?.(".rd-chrome")) root.focus({preventScroll: true})' in reader
    # U5, U6, U7, U8
    assert "<span>Previous chapter</span>" in html and "<span>Next chapter</span>" in html
    assert "Put Japanese creator names given name first (HOSHI Kanata, or Hoshi Kanata from MangaDex, becomes Kanata Hoshi)." in html
    assert "--ok:#13663f;--warn:#7a4d00;" in css
    assert "will be made again, replacing what's there." in js


def test_light_theme_status_colours_have_enough_contrast():
    css = app_css()

    def lum(h):
        v = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        v = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in v]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]

    def mix(fg, bg, a):                                                         # a chip: 14% of the colour over the page
        return "#" + "".join(f"{round(int(fg[i:i + 2], 16) * a + int(bg[i:i + 2], 16) * (1 - a)):02x}" for i in (1, 3, 5))

    def ratio(a, b):
        la, lb = sorted((lum(a), lum(b)), reverse=True)
        return (la + 0.05) / (lb + 0.05)
    for colour in ("#13663f", "#7a4d00"):
        assert colour in css
        for page in ("#ffffff", "#f4f4f1", "#e9e9e5"):                           # white cards and the greyer page behind them
            assert ratio(colour, mix(colour, page, 0.14)) >= 4.5, (colour, page)


def test_a_local_series_is_looked_up_by_title_for_its_volume_list(app, monkeypatch):
    url, lib = app
    from kanzen import metadata
    asked = []
    monkeypatch.setattr(metadata, "mangadex_lookup", lambda *t, **k: (asked.append(t), {"id": "md-1", "english_titles": ["Other Name"]})[1])
    monkeypatch.setattr(metadata, "mangadex_volumes", lambda md_id: {1: [1.0, 2.0, 3.0], 2: [4.0, 5.0, 6.0]} if md_id == "md-1" else {})
    seen = []
    monkeypatch.setattr(volumes, "from_wikipedia", lambda *titles: (seen.append(titles), ([], []))[1])
    body = {"titles": ["Only Here"], "md_id": None, "max_chapter": 6, "source": "auto", "per_volume": 5}
    r = call(url, "mapping", {**body, "lookup": True})
    assert asked == [("Only Here",)] and seen == [("Only Here", "Other Name")]
    assert r["source"] == "MangaDex aggregate" and [m["volume"] for m in r["mapping"]] == [1, 2] and r["md_id"] == "md-1"
    r = call(url, "mapping", body)                                               # not asked for: as before
    assert len(asked) == 1 and r["source"].startswith("Fixed 5") and r["md_id"] is None
    r = call(url, "mapping", {**body, "lookup": True, "source": "fixed"})        # N per volume was chosen: no lookup
    assert len(asked) == 1 and r["source"].startswith("Fixed 5")
    js = app_js()
    assert 'source: "auto", per_volume: fixedPer(), lookup: true}' in js


# ================================================================ audit round 5
def tree(sdir):
    """Every folder and page under a series folder, as relative paths."""
    return sorted(f.relative_to(sdir).as_posix() for f in Path(sdir).rglob("*") if f.is_dir() or f.suffix == ".jpg")


def flat_series(settings, title, vols=(1, 2, 3)):
    """A volume rip: "Volume 01/001.jpg", the pages straight inside the volume folders."""
    sdir = library.series_dir(settings, title)
    for n in vols:
        d = sdir / f"Volume {n:02d}"
        d.mkdir(parents=True)
        for p in (1, 2, 3):
            (d / f"{p:03d}.jpg").write_bytes(jpg(n * 10 + p))
    return sdir


# ---------------------------------------------------------------- B1: a volume folder with the pages straight inside
@pytest.mark.parametrize("grouping", ["its own folders", "a volume list", "fixed"])
def test_a_volume_folder_of_pages_is_that_volume_and_is_never_moved(site, grouping):
    settings, _, _ = site
    sdir = flat_series(settings, "Rip")
    before = tree(sdir)
    off = server.Handler.offline_series(None, settings, "Rip")
    assert [c["name"] for c in off["chapters"]] == ["Volume 01", "Volume 02", "Volume 03"]
    mapping = {"its own folders": off["saved"]["mapping"],
               "a volume list": [{"volume": 1, "start": 1, "end": 8}, {"volume": 2, "start": 9, "end": 17}],   # a real list: chapters 1 to 8 ...
               "fixed": server.auto_mapping(settings, ["Rip"], None, 3, "fixed", 5)[0]}[grouping]
    assert mapping
    st = {"source": "local", "id": None, "title": "Rip", "authors": "", "chapters": off["chapters"], "mapping": mapping,
          "overrides": {}}
    p = server.plan(settings, st)
    vols = {v["volume"]: v for v in p["volumes"] if v["chapters"]}
    assert sorted(vols) == [1, 2, 3]                                             # the folder's own number, whatever the list says
    for n, v in vols.items():
        assert v["chapters"] == [f"Volume {n:02d}"] and v["folder"] == f"Volume {n:02d}" and v["flat"] == v["folder"]
        assert v["complete"] and not v["missing"] and v["downloaded"] == 1 and v["suffix"] == ""
    j = pipeline(settings, st, ["organize", "convert"], sorted(vols))
    assert j.status == "done", "\n".join(j.lines)
    assert tree(sdir) == before                                                  # nothing moved, renamed or merged
    assert library.list_books(sdir) == ["Rip v01.cbz", "Rip v02.cbz", "Rip v03.cbz"]
    assert len([n for n in zip_names(sdir / "Rip v02.cbz") if n.lower().endswith((".jpg", ".png", ".webp"))]) == 3
    after = server.plan(settings, st)
    assert all(v["cbz_exists"] and not v["stale"] for v in after["volumes"] if v["chapters"])
    assert pipeline(settings, st, ["organize", "convert"], sorted(vols)).status == "done" and tree(sdir) == before
    assert [r["name"] for r in library.reading_list(sdir)] == ["Volume 01", "Volume 02", "Volume 03"]


def test_organize_never_puts_a_volume_folder_into_another_one(site):
    """What round 4 did: "Volume 01" ... "Volume 06" were read as chapters 1 to 6 and moved into volume 1."""
    settings, _, _ = site
    sdir = flat_series(settings, "Mixed", vols=(1, 2))
    chapter_folder(sdir / "Chapter 9")                                           # and a loose chapter beside them
    chapter_folder(sdir / "Volume 02" / "Chapter 5")                             # volume 2 has a chapter folder too: not flat
    before = tree(sdir)
    chapters = library.local_chapters(sdir)
    assert [c["name"] for c in chapters] == ["Volume 01", "Chapter 5", "Chapter 9"]
    st = {"source": "local", "id": None, "title": "Mixed", "authors": "", "chapters": chapters, "overrides": {},
          "mapping": [{"volume": 1, "start": 1, "end": 20}]}                     # a list that puts everything in volume 1
    p = server.plan(settings, st)
    v1 = next(v for v in p["volumes"] if v["volume"] == 1)
    assert p["assignment"]["Volume 01"] is None and "Volume 01" not in v1["chapters"] and not v1.get("flat")
    assert "Volume 01" not in p["uncovered"]
    # even told to, straight: the volume folders stay where they are
    vols = {1: {**v1, "chapters": ["Volume 01", "Chapter 5", "Chapter 9"], "folder": "Volume 1"}}
    library.organise(settings, sdir, {"Volume 01": 1, "Chapter 5": 1, "Chapter 9": 1}, vols, log=lambda m: None)
    now = tree(sdir)
    assert "Volume 01/001.jpg" in now and "Volume 02/001.jpg" in now and not any("/Volume 0" in f for f in now)
    assert [f for f in before if f.startswith("Volume 01")] == [f for f in now if f.startswith("Volume 01")]


# ---------------------------------------------------------------- S1: a stale book made again doesn't take the user's own books with it
@pytest.mark.parametrize("replace", [False, True])
def test_a_stale_book_made_again_leaves_books_the_app_did_not_make(site, replace):
    settings, _, _ = site
    sdir, st = local_series(settings, title="Own", chapters=(1, 2))
    assert pipeline(settings, st, ["organize", "convert"], [1]).status == "done"
    assert library.list_books(sdir) == ["Own v01 - A.cbz"] and "Own v01 - A.cbz" in library.made_from(sdir)
    bought = sdir / "Own v01 (digital).cbz"                                      # the user's own copy of volume 1
    bought.write_bytes(b"PK-mine")
    extra = sdir / "Volume 1" / "Chapter 1.5"
    extra.mkdir()
    (extra / "01.jpg").write_bytes(jpg(7))
    st = {**st, "authors": "B", "chapters": st["chapters"][:1] + [{"id": None, "name": "Chapter 1.5", "number": 1.5}]
          + st["chapters"][1:]}
    v1 = server.plan(settings, st)["volumes"][0]
    assert v1["stale"] and sorted(v1["outputs"]) == ["Own v01 (digital).cbz", "Own v01 - A.cbz"]
    j = pipeline(settings, st, ["organize", "convert"], [1], overwrite=replace)
    assert j.status == "done", "\n".join(j.lines)
    assert any("removed the older book Own v01 - A.cbz" in ln for ln in j.lines)
    if replace:                             # Replace existing books is the one switch that removes every book of the volume
        assert library.list_books(sdir) == ["Own v01 - B.cbz"]
    else:
        assert library.list_books(sdir) == ["Own v01 (digital).cbz", "Own v01 - B.cbz"] and bought.read_bytes() == b"PK-mine"


# ---------------------------------------------------------------- S2: the reading order inside a book, and in the reader
def test_a_volume_is_handed_to_the_converter_in_reading_order(tmp_path):
    sdir = tmp_path / "S"
    vol = sdir / "Volume 5"
    for n in ("Chapter 1", "Chapter 2", "Chapter 10", "Prologue 15", "Prologue 16", "Side Story"):
        chapter_folder(vol / n, pages=1)
    cover = library.set_cover(sdir, 5, jpg(50), ".jpg")
    order = ["Prologue 15", "Prologue 16", "Chapter 1", "Chapter 2", "Side Story", "Chapter 10"]
    before = tree(sdir)
    logs = []
    folder, tmp = library.stage_volume(vol, order, sdir, log=logs.append, cover=cover)
    try:
        assert tmp and folder.parent == tmp and folder != vol and folder.name == "Volume 5"
        staged = sorted(d.name for d in folder.iterdir() if d.is_dir())
        assert staged == [f"0000 {library.COVER_DIR}", "0001 Prologue 15", "0002 Prologue 16", "0003 Chapter 1", "0004 Chapter 2",
                          "0005 Side Story", "0006 Chapter 10"]                  # the cover first, then as read
        assert library._natural(staged) == staged                                # which is the order the converter reads
        assert (folder / "0001 Prologue 15" / "01.jpg").read_bytes() == (vol / "Prologue 15" / "01.jpg").read_bytes()
        assert any("reading order" in ln for ln in logs)
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    assert tree(sdir) == before                                                  # the library's own folders: untouched
    assert (vol / "Prologue 15" / "01.jpg").is_file()                            # removing the links removed nothing here
    # already in order by name: converted where it is
    plain = sdir / "Volume 6"
    for n in ("Chapter 11", "Chapter 12", "Chapter 100"):
        chapter_folder(plain / n, pages=1)
    assert library.stage_volume(plain, ["Chapter 11", "Chapter 12", "Chapter 100"], sdir) == (plain, None)
    flat = sdir / "Volume 7"                                                     # only pages: nothing to order
    flat.mkdir()
    page(flat / "001.jpg", 1)
    assert library.stage_volume(flat, ["Volume 7"], sdir) == (flat, None)
    assert library.stage_volume(sdir / "Volume 99", ["x"], sdir) == (sdir / "Volume 99", None)   # not there: the caller's error


def test_prologues_are_inside_the_book_before_chapter_one(site, monkeypatch):
    settings, _, _ = site
    sdir = library.series_dir(settings, "Bk")
    names = ["Prologue 15", "Prologue 16"] + [f"Chapter {n}" for n in (1, 2, 3)]
    for i, n in enumerate(names):
        chapter_folder(sdir / "Volume 5" / n, pages=1)
    chapters = library.local_chapters(sdir)
    assert [c["name"] for c in chapters] == names                                # prologues first, 2 before 10
    st = {"source": "local", "id": None, "title": "Bk", "authors": "", "chapters": chapters, "overrides": {},
          "mapping": [{"volume": 5, "start": 0.15, "end": 3}]}
    seen = {}
    real = kcc.convert

    def convert(cmd, src, *a, **k):
        seen["src"], seen["dirs"] = Path(src), sorted(d.name for d in Path(src).iterdir() if d.is_dir())
        return real(cmd, src, *a, **k)
    monkeypatch.setattr(kcc, "convert", convert)
    before = tree(sdir)
    j = pipeline(settings, st, ["convert"], [5])
    assert j.status == "done", "\n".join(j.lines)
    assert seen["dirs"] == ["0000 Prologue 15", "0001 Prologue 16", "0002 Chapter 1", "0003 Chapter 2", "0004 Chapter 3"]
    assert not seen["src"].exists() and sdir not in seen["src"].parents           # a temp folder, gone afterwards
    assert tree(sdir) == before
    inside = [n for n in zip_names(sdir / "Bk v05.cbz") if n.lower().endswith(".jpg")]
    assert len(inside) == 5 and "Prologue 15" in inside[0] and "Prologue 16" in inside[1] and "Chapter 3" in inside[-1]
    assert server.plan(settings, st)["volumes"][0]["cbz_exists"] and not server.plan(settings, st)["volumes"][0]["stale"]


def test_a_book_is_zipped_in_reading_order_whatever_order_the_disk_lists_files(tmp_path, monkeypatch):
    kcc.paths.use_kcc()
    c2e = kcc._import()[0]
    monkeypatch.setattr(c2e, "available_archive_tools", lambda: [])               # KCC's own zip writer, not 7-Zip
    images = tmp_path / "Images"
    for d in ("0000 Prologue 15", "0001 Chapter 1", "0002 Chapter 2"):
        (images / d).mkdir(parents=True)
        for f in ("kcc-0001.jpg", "kcc-0002.jpg"):
            (images / d / f).write_bytes(b"x")
    real = os.walk

    def backwards(top, *a, **k):                                                 # a file system that lists names out of order (APFS)
        for dirpath, dirnames, filenames in real(top, *a, **k):
            dirnames.reverse()
            yield dirpath, dirnames, filenames[::-1]
    monkeypatch.setattr(c2e.os, "walk", backwards)
    book = c2e.makeZIP(str(tmp_path / "Book"), str(images))
    assert [n.replace("\\", "/") for n in zip_names(book)] == [
        f"{d}/{f}" for d in ("0000 Prologue 15", "0001 Chapter 1", "0002 Chapter 2") for f in ("kcc-0001.jpg", "kcc-0002.jpg")]


def test_the_reader_lists_local_prologues_first_and_in_number_order(tmp_path):
    sdir = tmp_path / "S"
    for n in ("Prologue 2", "Prologue 10", "Prologue", "Chapter 1", "Chapter 2", "Chapter 10", "Omake"):
        chapter_folder(sdir / n, pages=1)
    want = ["Prologue", "Prologue 2", "Prologue 10", "Chapter 1", "Chapter 2", "Chapter 10", "Omake"]
    assert [c["name"] for c in library.local_chapters(sdir)] == want
    assert [r["name"] for r in library.reading_list(sdir)] == want
    # a list saved by an earlier version (prologues after the last chapter) is put right for a series with no site
    old = ["Chapter 1", "Chapter 2", "Chapter 10", "Omake", "Prologue", "Prologue 10", "Prologue 2"]
    library._write_json(sdir / library.SERIES_FILE, {"source": "local", "id": None, "title": "S",
                                                     "chapters": [{"id": None, "name": n, "number": sources.parse_chapter_number(n)} for n in old]})
    assert [r["name"] for r in library.reading_list(sdir)] == want
    # a series with a site keeps the site's order
    library._write_json(sdir / library.SERIES_FILE, {"source": "fake", "id": "S1", "title": "S",
                                                     "chapters": [{"id": str(i), "name": n, "number": sources.parse_chapter_number(n)} for i, n in enumerate(old)]})
    assert [r["name"] for r in library.reading_list(sdir)] == old


# ---------------------------------------------------------------- S3, S4 and the smaller round 5 items
def test_the_page_round_5_wording_and_wiring():
    static = Path(server.__file__).parent / "static"
    js, html = app_js(), (static / "index.html").read_text("utf-8")
    css, core = app_css(), (static / "js" / "core.js").read_text("utf-8")
    # S3: Replace existing books is an Advanced-view switch; outside that view it is off, and cleared on leaving it
    assert 'const replaceOn = () => !!CFG?.advanced && $("#overwrite").checked;' in js
    assert 'if (!CFG?.advanced) $("#overwrite").checked = false;' in js
    assert "overwrite: replaceOn()});" in js and 'overwrite: $("#overwrite").checked' not in js
    assert js.count('$("#overwrite").checked') == 3                            # read in replaceOn; cleared on leaving Advanced and on opening a series
    # S4: the counter after the step dots never wraps
    assert ".job .js .state,.job .js>.steps+span{flex:none;white-space:nowrap}" in css and ".job .js>.steps{min-width:0}" in css
    # the step hint follows the Replace switch
    assert 'id="stepHint"' in html and "books already made are made again." in js
    # a series that has a site isn't told to find one
    assert 'const otherSite = () => S?.id ? "try another site" : "find the series on a site";' in js
    assert js.count("${otherSite()}") == 3 and "or find the series on a site" not in js
    # a guessed volume size is remembered with the series until it is confirmed or replaced
    assert "fixed_guess: !!d.saved?.fixed_guess && /^Fixed/.test(d.saved?.mapping_source || \"\")," in js
    assert "fixed_guess: S.configured ? !!S.fixed_guess : null," in js
    # a stray % in the address is not an error
    assert 'try { given = m ? decodeURIComponent(m[1]) : ""; } catch (e)' in core
    iss = (Path(server.__file__).parents[1] / "packaging" / "installer.iss").read_text("utf-8")
    icons = [ln for ln in iss.splitlines() if ln.startswith("Name: \"{auto")]
    assert len(icons) == 2 and all('WorkingDir: "{app}"' in ln for ln in icons)


def test_a_guessed_volume_size_is_saved_with_the_series(tmp_path):
    m = [{"volume": 1, "start": 1.0, "end": 5.0}]
    library.save_series_state(tmp_path, {"title": "G", "mapping": m, "mapping_source": "Fixed 5 per volume", "fixed_guess": True})
    assert library.load_series_state(tmp_path)["fixed_guess"] is True
    library.save_series_state(tmp_path, {"title": "G", "mapping": m, "mapping_source": "Fixed 5 per volume", "fixed_guess": False})
    assert library.load_series_state(tmp_path)["fixed_guess"] is False          # confirmed
    library.save_series_state(tmp_path / "old", {"title": "O", "mapping": m})
    assert library.load_series_state(tmp_path / "old")["fixed_guess"] is False


def test_mangadex_that_cannot_be_reached_is_not_a_series_that_is_not_there(app, monkeypatch):
    url, lib = app
    from kanzen import metadata

    def down(*a, **k):
        raise OSError("no route to host (test)")
    monkeypatch.setattr(metadata, "fetch_json", down)
    seen = []
    assert metadata.mangadex_lookup("Only Here", "Other", unreachable=seen) is None and seen == ["MangaDex"]
    assert metadata.mangadex_lookup("Only Here") is None                        # no list given: as before
    monkeypatch.setattr(volumes, "from_wikipedia", lambda *t: ([], []))
    body = {"titles": ["Only Here"], "md_id": None, "max_chapter": 6, "source": "auto", "per_volume": 5}
    r = call(url, "mapping", {**body, "lookup": True})
    assert r["source"].startswith("Fixed 5") and r["unreachable"] == ["MangaDex"] and r["provisional"] is True
    monkeypatch.setattr(metadata, "fetch_json", lambda *a, **k: {"data": []})   # reached, and it isn't there
    r = call(url, "mapping", {**body, "lookup": True})
    assert r["unreachable"] == [] and r["provisional"] is False


def test_the_converter_starts_in_its_own_folder_and_never_runs_a_program_from_it(tmp_path, monkeypatch):
    seen = {}
    real = kcc.subprocess.Popen

    def popen(cmd, **kw):
        seen.update(cwd=kw.get("cwd"), env=kw.get("env"), cmd=list(cmd))
        return real(cmd, **kw)
    monkeypatch.setattr(kcc.subprocess, "Popen", popen)
    chapter_folder(tmp_path / "lib" / "Volume 1" / "Chapter 1")
    monkeypatch.chdir(tmp_path / "lib")
    files = kcc.convert(kcc.command({}), Path("Volume 1"), Path("Book"), {"profile": "KPW6", "format": "CBZ"},
                        log=lambda m: None)                                    # relative paths still work from elsewhere
    assert [f.name for f in files] == ["Book.cbz"] and (tmp_path / "lib" / "Book.cbz").is_file()
    assert seen["env"]["NoDefaultCurrentDirectoryInExePath"] == "1"
    assert seen["cwd"] and Path(seen["cwd"]).name.startswith("kanzen-kcc-") and seen["cwd"] == seen["env"]["TEMP"]
    assert not os.path.exists(seen["cwd"]) and os.path.isabs(seen["cmd"][0])
    assert not [f for f in (tmp_path / "lib").iterdir() if f.name not in ("Volume 1", "Book.cbz")]


def test_a_whole_book_with_no_record_is_kept_and_the_log_says_why(site):
    settings, st, state = site
    assert run(settings, st).status == "done"
    sdir = library.series_dir(settings, "Fake Series")
    whole = "Fake Series v01 - A.cbz"
    saved = library.load_series_state(sdir)
    saved.pop("made_from", None)                                                 # a book from before this was recorded
    library._write_json(sdir / library.SERIES_FILE, saved)
    assert whole not in library.made_from(sdir)
    more = {**st, "chapters": st["chapters"][:2] + [{"id": "c2x", "name": "Chapter 2.5", "number": 2.5}] + st["chapters"][2:]}
    j = server.run_pipeline(settings, more, ["organize", "convert"], [1], [])
    server.run_job(j)
    assert j.status == "done" and j.skipped == [1], "\
".join(j.lines)
    line = next(ln for ln in j.lines if "Skipped v01" in ln)
    assert "was made as a complete volume (there is no record of what is in it, so it is kept)" in line
    assert "has every chapter that is here" not in line and library.list_books(sdir)[0] == whole


# ================================================================ audit round 6
def book_pages(book):
    return [n for n in zip_names(book) if n.lower().endswith((".jpg", ".png", ".webp"))]


# ---------------------------------------------------------------- S1: two folders of pages that claim one volume
@pytest.mark.parametrize("names", [("Volume 1 Chapter 1", "Volume 1 Chapter 2"), ("Volume 01", "Volume 01 Extras")])
def test_two_page_folders_for_one_volume_are_left_out_and_said_so(site, names):
    settings, _, _ = site
    sdir = library.series_dir(settings, "Two")
    for n in names + ("Volume 2 Chapter 3",):
        chapter_folder(sdir / n)
    before = tree(sdir)
    off = server.Handler.offline_series(None, settings, "Two")
    st = {"source": "local", "id": None, "title": "Two", "authors": "", "chapters": off["chapters"],
          "mapping": off["saved"]["mapping"], "overrides": {}}
    p = server.plan(settings, st)
    v1, v2 = (next(v for v in p["volumes"] if v["volume"] == n) for n in (1, 2))
    assert sorted(p["set_aside"]) == sorted(names)                               # both, not only the first
    assert v1["chapters"] == [] and not v1.get("flat") and all(p["assignment"][n] is None for n in names)
    assert v2["chapters"] == ["Volume 2 Chapter 3"] and v2["flat"] == "Volume 2 Chapter 3" and v2["complete"]
    j = pipeline(settings, st, ["organize", "convert"], [1, 2])
    assert j.status == "done", "\n".join(j.lines)
    assert library.list_books(sdir) == ["Two v02.cbz"] and tree(sdir) == before  # no book that calls half of volume 1 whole
    static = Path(server.__file__).parent / "static"
    js, html = app_js(), (static / "index.html").read_text("utf-8")
    assert 'id="asideNote"' in html and "const aside = planData.set_aside || [];" in js
    assert "is read as one whole volume" in js and "rename them without" in js


# ---------------------------------------------------------------- S2: chapters are never put into a folder of pages
def test_a_series_with_a_site_never_fills_your_own_volume_folder(site):
    settings, st, state = site
    sdir = library.series_dir(settings, st["title"])
    rip = sdir / "Volume 1"                                                      # the name Organize would use itself
    rip.mkdir(parents=True)
    for n in (1, 2, 3):
        (rip / f"{n:03d}.jpg").write_bytes(jpg(n))
    was = {f.name: f.read_bytes() for f in rip.iterdir()}
    v1 = server.plan(settings, st)["volumes"][0]
    assert v1["folder"] == "Volume 1 (chapters)" and not v1.get("flat")
    j = pipeline(settings, st, ["download", "organize", "convert"], [1])
    assert j.status == "done", "\n".join(j.lines)
    assert {f.name: f.read_bytes() for f in rip.iterdir()} == was                # the rip: exactly as it was
    assert sorted(d.name for d in (sdir / "Volume 1 (chapters)").iterdir()) == ["Chapter 1", "Chapter 2"]
    pages = book_pages(sdir / "Fake Series v01 - A.cbz")
    assert len(pages) == 6 and all(n.startswith(("Chapter 1/", "Chapter 2/")) for n in pages)   # not doubled with the rip
    again = server.plan(settings, st)["volumes"][0]
    assert again["folder"] == "Volume 1 (chapters)" and again["downloaded"] == 2 and again["cbz_exists"]


def test_organize_told_to_use_a_folder_of_pages_leaves_everything_where_it_is(site):
    settings, _, _ = site
    sdir = library.series_dir(settings, "Mx")
    rip = sdir / "Volume 1"
    rip.mkdir(parents=True)
    for n in (1, 2, 3):
        (rip / f"{n:03d}.jpg").write_bytes(jpg(n))
    chapter_folder(sdir / "Chapter 9")
    chapter_folder(sdir / "Chapter 10")
    assert library.is_rip(rip) and not library.is_rip(sdir) and not library.is_rip(sdir / "Nothing Here")
    st = {"source": "local", "id": None, "title": "Mx", "authors": "", "chapters": library.local_chapters(sdir), "overrides": {},
          "mapping": [{"volume": 1, "start": 9, "end": 10}]}                     # complete: its folder would be "Volume 1"
    p = server.plan(settings, st)
    v1 = next(v for v in p["volumes"] if v["volume"] == 1)
    assert v1["chapters"] == ["Chapter 9", "Chapter 10"] and v1["folder"] == "Volume 1 (chapters)" and p["set_aside"] == ["Volume 1"]
    before = tree(sdir)
    logs = []
    library.organise(settings, sdir, p["assignment"], {1: {**v1, "folder": "Volume 1"}}, log=logs.append)   # even told to
    assert tree(sdir) == before and any("'Volume 1' is a folder of pages" in ln for ln in logs)
    j = pipeline(settings, st, ["organize", "convert"], [1])
    assert j.status == "done", "\n".join(j.lines)
    assert sorted(f.name for f in rip.iterdir()) == ["001.jpg", "002.jpg", "003.jpg"]
    assert (sdir / "Volume 1 (chapters)" / "Chapter 9").is_dir() and len(book_pages(sdir / "Mx v01.cbz")) == 4


# ---------------------------------------------------------------- S3: a custom cover goes into the book, not into the library
def test_a_cover_on_a_volume_folder_of_pages_is_the_first_page_and_stays_out_of_the_folder(site):
    settings, _, _ = site
    sdir = flat_series(settings, "Cv", vols=(1,))
    library.set_cover(sdir, 1, jpg(99), ".jpg")
    off = server.Handler.offline_series(None, settings, "Cv")
    st = {"source": "local", "id": None, "title": "Cv", "authors": "", "chapters": off["chapters"],
          "mapping": off["saved"]["mapping"], "overrides": {}}
    before = tree(sdir)
    j = pipeline(settings, st, ["organize", "convert"], [1])
    assert j.status == "done", "\n".join(j.lines)
    assert tree(sdir) == before and not (sdir / "Volume 01" / library.COVER_DIR).exists()
    pages = book_pages(sdir / "Cv v01.cbz")
    assert len(pages) == 4 and pages[0].startswith("0000 000 Cover/") and all(n.startswith("0001 Volume 01/") for n in pages[1:])
    assert any("cover: v01.jpg added as the first page" in ln for ln in j.lines)


def test_a_cover_is_added_to_the_copy_the_converter_gets(tmp_path):
    sdir = tmp_path / "S"
    vol = sdir / "Volume 1"
    for n in ("Chapter 1", "Chapter 2"):
        chapter_folder(vol / n, pages=2)
    chapter_folder(vol / library.COVER_DIR, pages=1)                              # left inside by an earlier version
    cover = library.set_cover(sdir, 1, jpg(50), ".jpg")
    before = tree(sdir)
    logs = []
    assert library.cover_for(sdir, 1, log=logs.append) == cover
    folder, tmp = library.stage_volume(vol, ["Chapter 1", "Chapter 2"], sdir, log=logs.append, cover=cover)
    try:
        assert tmp and sorted(d.name for d in folder.iterdir()) == ["000 Cover", "Chapter 1", "Chapter 2", "ComicInfo.xml"]
        assert [f.name for f in (folder / "000 Cover").iterdir()] == ["000.jpg"]
        assert (folder / "000 Cover" / "000.jpg").read_bytes() == cover.read_bytes()   # the chosen one, not the old folder's
        info = (folder / "ComicInfo.xml").read_text("utf-8")
        assert '<Page Image="1" Bookmark="Chapter 1" />' in info and '<Page Image="3" Bookmark="Chapter 2" />' in info
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    assert tree(sdir) == before
    # the cover is taken away again: the old "000 Cover" folder is passed over, and still nothing is deleted
    library.remove_cover(sdir, 1)
    assert library.cover_for(sdir, 1) is None
    folder, tmp = library.stage_volume(vol, ["Chapter 1", "Chapter 2"], sdir, log=logs.append)
    try:
        assert tmp and sorted(d.name for d in folder.iterdir() if d.is_dir()) == ["Chapter 1", "Chapter 2"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    assert [f for f in tree(sdir) if f.startswith("Volume 1")] == [f for f in before if f.startswith("Volume 1")]
    (sdir / ".covers").mkdir(exist_ok=True)
    (sdir / ".covers" / "v01.jpg").write_bytes(b"<html>not a picture</html>")
    assert library.cover_for(sdir, 1, log=logs.append) is None and any("isn't a picture" in ln for ln in logs)


# ---------------------------------------------------------------- S4: the book's contents list has the chapters' own names
def test_the_table_of_contents_has_plain_chapter_names(tmp_path):
    import re
    sdir = tmp_path / "S"
    vol = sdir / "Volume 5"
    for n in ("Chapter 1", "Chapter 2", "Prologue 15", "Q & A"):
        chapter_folder(vol / n, pages=2)
    cover = library.set_cover(sdir, 5, jpg(50), ".jpg")
    folder, tmp = library.stage_volume(vol, ["Prologue 15", "Chapter 1", "Q & A", "Chapter 2"], sdir, log=lambda m: None, cover=cover)
    try:
        assert sorted(d.name for d in folder.iterdir() if d.is_dir()) == [
            "0000 000 Cover", "0001 Prologue 15", "0002 Chapter 1", "0003 Q & A", "0004 Chapter 2"]
        info = (folder / "ComicInfo.xml").read_text("utf-8")
        assert '<Page Image="1" Bookmark="Prologue 15" />' in info and '<Page Image="5" Bookmark="Q &amp; A" />' in info
        files = kcc.convert(kcc.command({}), folder, sdir / "Out", {**kcc.DEFAULT_OPTS, "format": "EPUB"}, title="T",
                            log=lambda m: None)                                  # the real converter
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(files[0]) as z:
        ncx = z.read(next(n for n in z.namelist() if n.endswith("toc.ncx"))).decode("utf-8")
        nav = z.read(next(n for n in z.namelist() if n.endswith("nav.xhtml"))).decode("utf-8")
    assert re.findall(r"<text>(.*?)</text>", ncx) == ["T", "Prologue 15", "Chapter 1", "Q &amp; A", "Chapter 2"]
    assert not re.search(r"\d{4} (Prologue|Chapter|000 Cover)", ncx + nav)        # no "0001 Chapter 1", no "000 Cover" entry


# ---------------------------------------------------------------- the smaller round 6 items
def test_delete_after_converting_never_deletes_a_volume_folder_of_pages(site):
    settings, _, _ = site
    settings = {**settings, "delete_volume_folder_after_convert": True}
    sdir = flat_series(settings, "Keep", vols=(1,))
    chapter_folder(sdir / "Volume 2" / "Chapter 2")                               # a volume the app organised: that one goes
    off = server.Handler.offline_series(None, settings, "Keep")
    st = {"source": "local", "id": None, "title": "Keep", "authors": "", "chapters": off["chapters"],
          "mapping": off["saved"]["mapping"], "overrides": {}}
    j = pipeline(settings, st, ["convert"], [1, 2])
    assert j.status == "done", "\n".join(j.lines)
    assert library.list_books(sdir) == ["Keep v01.cbz", "Keep v02.cbz"]
    assert sorted(f.name for f in (sdir / "Volume 01").iterdir()) == ["001.jpg", "002.jpg", "003.jpg"]
    assert not (sdir / "Volume 2").exists() and any("kept the folder 'Volume 01'" in ln for ln in j.lines)


def test_chapters_go_into_a_book_by_number_whatever_order_the_list_is_in():
    ch = [{"name": "Chapter 3", "number": 3.0}, {"name": "Omake", "number": None}, {"name": "Chapter 1", "number": 1.0},
          {"name": "Chapter 2", "number": 2.0}, {"name": "Side Story", "number": None}, {"name": "Chapter 9", "number": 9.0}]
    names = [c["name"] for c in ch if c["name"] != "Chapter 9"] + ["Only On Disk"]
    assert server.reading_order(ch, names) == ["Chapter 1", "Chapter 2", "Side Story", "Chapter 3", "Omake", "Only On Disk"]
    newest_first = [{"name": f"Chapter {n}", "number": float(n)} for n in (10, 9, 2, 1)]
    assert server.reading_order(newest_first, [c["name"] for c in newest_first]) == ["Chapter 1", "Chapter 2", "Chapter 9", "Chapter 10"]


# ---------------------------------------------------------------- round 6, the page: card picture, fit width, volume count
def test_the_library_card_shows_the_first_page_that_is_read(tmp_path):
    lib = tmp_path / "lib"
    for n, shade in (("Chapter 1", 10), ("Chapter 2", 20), ("Prologue 2", 30), ("Prologue 1", 40), ("Omake", 50)):
        d = lib / "Pro" / n
        d.mkdir(parents=True)
        (d / "01.jpg").write_bytes(jpg(shade))
    d = lib / "Rip" / "Volume 02"
    d.mkdir(parents=True)
    (d / "002.jpg").write_bytes(jpg(2))
    (d / "001.jpg").write_bytes(jpg(1))
    chapter_folder(lib / "Rip" / "Volume 01" / "Chapter 7")
    rows = {r["folder"]: r for r in library.library_overview({**library.default_settings(), "library": str(lib)})}
    assert Path(rows["Pro"]["thumb"]) == lib / "Pro" / "Prologue 1" / "01.jpg"   # not Chapter 1: the prologue is read first
    assert Path(rows["Rip"]["thumb"]) == lib / "Rip" / "Volume 02" / "001.jpg"   # volume 2 as pages counts as "2", before chapter 7


def test_a_volume_folder_of_pages_is_counted_as_a_volume_on_the_page(site):
    settings, _, _ = site
    sdir = flat_series(settings, "Count", vols=(1, 2))
    chapter_folder(sdir / "Chapter 30")
    assert [(c["name"], c.get("flat", False)) for c in library.local_chapters(sdir)] == [
        ("Volume 01", True), ("Volume 02", True), ("Chapter 30", False)]
    off = server.Handler.offline_series(None, settings, "Count")
    assert [c.get("flat", False) for c in off["chapters"]] == [True, True, False]
    # saved without the mark (only id, name, number are kept), and marked again when read back
    library.save_series_state(sdir, {"title": "Count", "chapters": off["chapters"]})
    assert all("flat" not in c for c in library.load_series_state(sdir)["chapters"])
    assert [c.get("flat", False) for c in library.merged_chapters(library.load_series_state(sdir), sdir)] == [True, True, False]
    import shutil
    shutil.rmtree(sdir / "Volume 02")
    chapter_folder(sdir / "Volume 02" / "Chapter 9")                              # no longer a folder of pages
    assert [(c["name"], c.get("flat", False)) for c in library.merged_chapters(library.load_series_state(sdir), sdir)] == [
        ("Volume 01", True), ("Volume 02", False), ("Chapter 9", False), ("Chapter 30", False)]   # the saved name stays, unmarked
    static = Path(server.__file__).parent / "static"
    js, css, reader = app_js(), app_css(), (static / "js" / "reader.js").read_text("utf-8")
    assert "function countChip() {" in js
    assert 'whole ? plural(whole, "volume") : ""' in js
    # Page + Fit width: as wide as the reading area, whose scrollbar room is always kept
    assert ".reader[data-fit=width]:not([data-mode=strip]) .rd-body{scrollbar-gutter:stable}" in css
    assert "width:calc(var(--rd-w,100vw) * var(--rd-zoom,1))" in css and "width:calc(100vw * var(--rd-zoom,1))" not in css
    assert 'root.style.setProperty("--rd-w", body.clientWidth + "px")' in reader and "new ResizeObserver(measure).observe(body);" in reader


# ================================================================ audit round 7
def staged_info(folder):
    import xml.etree.ElementTree as ET
    root = ET.fromstring((Path(folder) / "ComicInfo.xml").read_bytes())           # well-formed, or this raises
    return {c.tag: (c.text or "") for c in root if c.tag != "Pages"}, [(int(p.get("Image")), p.get("Bookmark")) for p in root.iter("Page")]


# ---------------------------------------------------------------- A: the staged ComicInfo.xml has the book's title and the folder's own fields
def test_a_staged_book_keeps_its_title_when_the_title_comes_from_comicinfo(tmp_path):
    import re
    import shutil
    sdir = tmp_path / "S"
    vol = sdir / "Volume 1"
    for n in ("Chapter 1", "Chapter 2"):
        chapter_folder(vol / n, pages=1)
    cover = library.set_cover(sdir, 1, jpg(50), ".jpg")
    folder, tmp = library.stage_volume(vol, ["Chapter 1", "Chapter 2"], sdir, log=lambda m: None, cover=cover, title="Mt v01")
    try:
        assert staged_info(folder) == ({"Title": "Mt v01"}, [(1, "Chapter 1"), (2, "Chapter 2")])
        files = kcc.convert(kcc.command({}), folder, sdir / "Out", {**kcc.DEFAULT_OPTS, "format": "EPUB", "metadatatitle": 2},
                            title="Mt v01", author="Au", log=lambda m: None)     # "Title from ComicInfo.xml": always
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(files[0]) as z:
        opf = z.read(next(n for n in z.namelist() if n.endswith(".opf"))).decode("utf-8")
        ncx = z.read(next(n for n in z.namelist() if n.endswith("toc.ncx"))).decode("utf-8")
    assert re.findall(r"<dc:title>(.*?)</dc:title>", opf) == ["Mt v01"]            # it was '' with only <Pages> in the file
    assert re.findall(r"<text>(.*?)</text>", ncx) == ["Mt v01", "Chapter 1", "Chapter 2"]


def test_a_volume_folders_own_comicinfo_goes_into_the_staged_copy(tmp_path):
    import shutil
    sdir = tmp_path / "S"
    rip = sdir / "Volume 01"
    rip.mkdir(parents=True)
    for n in (1, 2):
        page(rip / f"{n:03d}.jpg", n)
    own = ('<?xml version="1.0"?><ComicInfo xmlns="http://example.invalid/ci"><Series>Their Series</Series><Title>Their Title</Title>'
           '<Writer>Their Writer</Writer><Summary>Their &amp; summary</Summary><Genre></Genre>'
           '<Pages><Page Image="0" Bookmark="Old" /></Pages></ComicInfo>')
    (rip / "ComicInfo.xml").write_text(own, "utf-8")
    cover = library.set_cover(sdir, 1, jpg(50), ".jpg")
    folder, tmp = library.stage_volume(rip, ["Volume 01"], sdir, log=lambda m: None, cover=cover, title="Ci v01")
    try:
        fields, marks = staged_info(folder)
        assert fields == {"Series": "Their Series", "Writer": "Their Writer", "Summary": "Their & summary", "Title": "Ci v01"}
        assert marks == [(1, "Old")]                                             # theirs, moved along by the cover; no empty <Genre/> (the converter chokes on those)
        assert b"example.invalid" not in (folder / "ComicInfo.xml").read_bytes()  # plain tag names, as the converter looks for them
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    assert (rip / "ComicInfo.xml").read_text("utf-8") == own                     # the rip's own file: untouched
    # no title given: theirs stays. A file that isn't XML: only what is known here
    folder, tmp = library.stage_volume(rip, ["Volume 01"], sdir, log=lambda m: None, cover=cover)
    assert staged_info(folder)[0]["Title"] == "Their Title"
    shutil.rmtree(tmp)
    (rip / "ComicInfo.xml").write_text("<ComicInfo><Title>broken", "utf-8")
    folder, tmp = library.stage_volume(rip, ["Volume 01"], sdir, log=lambda m: None, cover=cover, title="Ci v01")
    assert staged_info(folder) == ({"Title": "Ci v01"}, [(1, "Volume 01")])
    shutil.rmtree(tmp)


# ---------------------------------------------------------------- B: a chapter name XML can't hold
def test_a_chapter_name_that_xml_cannot_hold_still_gets_its_bookmark(tmp_path, monkeypatch):
    import shutil
    sdir = tmp_path / "S"
    vol = sdir / "Volume 1"
    for n in ("Chapter 1", "Side Story", "Chapter 10"):
        chapter_folder(vol / n, pages=1)
    names = ["Chap\x01ter 1", "Side\ud800 Story", "Chapter 10\ufffe"]             # a control character, a lone surrogate
    monkeypatch.setattr(library, "chapter_names", lambda sdir, name: [library._XML_BAD.sub("", name)])
    made = []
    real = tempfile.mkdtemp
    monkeypatch.setattr(library.tempfile, "mkdtemp", lambda *a, **k: (made.append(real(*a, **k)), made[-1])[1])
    folder, tmp = library.stage_volume(vol, names, sdir, log=lambda m: None, title="T\x02 v01\udfff")
    try:
        assert tmp and staged_info(folder) == ({"Title": "T v01"}, [(0, "Chapter 1"), (1, "Side Story"), (2, "Chapter 10")])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # anything else that can't be written: the folder is converted as it is, and no temp folder is left behind
    def refuse(*a, **k):
        raise UnicodeEncodeError("utf-8", "\ud800", 0, 1, "surrogates not allowed")
    monkeypatch.setattr(library, "_staged_info", refuse)
    logs = []
    assert library.stage_volume(vol, names, sdir, log=logs.append, title="T") == (vol, None)
    assert len(made) == 2 and not any(os.path.exists(d) for d in made) and any("converting the folder as it is" in ln for ln in logs)


# ---------------------------------------------------------------- C and the smaller round 7 items
def test_left_out_folders_are_not_counted_as_volumes_or_shown_on_the_card(site, monkeypatch):
    settings, _, _ = site
    sdir = library.series_dir(settings, "Two")
    for i, n in enumerate(("Volume 1 Chapter 1", "Volume 1 Chapter 2", "Volume 2 Chapter 3", "Chapter 50")):
        (sdir / n).mkdir(parents=True)
        (sdir / n / "01.jpg").write_bytes(jpg(i + 1))
    off = server.Handler.offline_series(None, settings, "Two")
    st = {"source": "local", "id": None, "title": "Two", "authors": "", "chapters": off["chapters"],
          "mapping": off["saved"]["mapping"], "overrides": {}}
    p = server.plan(settings, st)
    assert sorted(p["set_aside"]) == ["Volume 1 Chapter 1", "Volume 1 Chapter 2"] and p["aside_volumes"] == [1]
    row = next(r for r in library.library_overview(settings) if r["folder"] == "Two")
    assert Path(row["thumb"]) == sdir / "Volume 2 Chapter 3" / "01.jpg"          # not a page of a folder that is in no book
    status = server.series_status(settings, row)                                 # and the card counts what the page counts
    assert status["not_converted"] == [2] and status["missing"] == [1]           # volume 1 is not "to convert": nothing of it is in a book
    assert sum(1 for v in p["volumes"] if v["chapters"] or v["cbz_exists"]) == 2  # volume 2 and the trailing "Chapter 50"
    js = app_js()
    # the chip counts by the plan: a folder of pages it left out is not a volume
    assert "aside = new Set(planData?.set_aside || []);" in js and "S.chapters.filter(c => c.flat && !aside.has(c.name)).length" in js
    assert 'if ($("#countChip")) $("#countChip").textContent = countChip();' in js and 'id="countChip">${countChip()}' in js
    assert '(planData?.aside_volumes || []).includes(v.volume) ? "Its folders are left out, see above" : "No chapters yet"' in js
    assert 'rename them without \\"Volume N\\" in front (for example \\"Chapter 1\\")' in js
    assert 'if (v.flat) range = "The whole volume, as one folder";' in js
    assert "folder in Documents` : \"Use a new folder in Documents\"" in js       # a folder that already has series isn't "new"
    # a folder that is there but can't be read counts as the user's own (nothing deletes or fills it)
    real = Path.iterdir

    def iterdir(self):
        if self.name == "Locked":
            raise PermissionError("access denied (test)")
        return real(self)
    (sdir / "Locked").mkdir()
    monkeypatch.setattr(Path, "iterdir", iterdir)
    assert library.is_rip(sdir / "Locked") is True and library.is_rip(sdir / "Not There") is False
    assert library.is_rip(sdir / "Chapter 50") is True and library.is_rip(sdir) is False
    root = Path(server.__file__).parents[1]
    road, readme = (root / "docs" / "ROADMAP.md").read_text("utf-8"), (root / "README.md").read_text("utf-8")
    assert "Ideas, not promises" in road and "- Opt-in: send reading progress" in road and "never host manga files" in road
    assert readme.count("](docs/ROADMAP.md)") == 2 and readme.index("docs/ROADMAP.md") < readme.index("## Download and install")


# ================================================================ audit round 8
def rip_folder(sdir, own=None, pages=3):
    rip = sdir / "Volume 01"
    rip.mkdir(parents=True)
    for n in range(1, pages + 1):
        page(rip / f"{n:03d}.jpg", n)
    if own is not None:
        (rip / "ComicInfo.xml").write_text(own, "utf-8")
    return rip


# ---------------------------------------------------------------- 1: the title is the book's, with or without a cover
def test_a_folder_with_its_own_comicinfo_always_gets_the_books_title(tmp_path):
    import re
    import shutil
    sdir = tmp_path / "S"
    vol = sdir / "Volume 1"
    for n in ("Chapter 1", "Chapter 2"):
        chapter_folder(vol / n, pages=1)
    assert library.stage_volume(vol, ["Chapter 1", "Chapter 2"], sdir, log=lambda m: None, title="Mt v01") == (vol, None)   # nothing of its own: as it lies
    (vol / "ComicInfo.xml").write_text("<ComicInfo><Series>Their Series</Series><Writer>Their Writer</Writer></ComicInfo>", "utf-8")
    folder, tmp = library.stage_volume(vol, ["Chapter 1", "Chapter 2"], sdir, log=lambda m: None, title="Mt v01")
    try:
        assert tmp and sorted(d.name for d in folder.iterdir()) == ["Chapter 1", "Chapter 2", "ComicInfo.xml"]   # plain names
        assert staged_info(folder) == ({"Series": "Their Series", "Writer": "Their Writer", "Title": "Mt v01"},
                                       [(0, "Chapter 1"), (1, "Chapter 2")])
        files = kcc.convert(kcc.command({}), folder, sdir / "Out", {**kcc.DEFAULT_OPTS, "format": "EPUB", "metadatatitle": 2},
                            title="Mt v01", log=lambda m: None)                  # "Title from ComicInfo.xml": always
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(files[0]) as z:
        opf = z.read(next(n for n in z.namelist() if n.endswith(".opf"))).decode("utf-8")
    assert re.findall(r"<dc:title>(.*?)</dc:title>", opf) == ["Mt v01"]            # it was '' : the file has no <Title>
    # the same title whether or not there is a cover, and whatever the file's own <Title> says
    (vol / "ComicInfo.xml").write_text("<ComicInfo><Title>Their Title</Title></ComicInfo>", "utf-8")
    cover = library.set_cover(sdir, 1, jpg(50), ".jpg")
    for c in (None, cover):
        folder, tmp = library.stage_volume(vol, ["Chapter 1", "Chapter 2"], sdir, log=lambda m: None, cover=c, title="Mt v01")
        assert staged_info(folder)[0] == {"Title": "Mt v01"}
        shutil.rmtree(tmp)


# ---------------------------------------------------------------- 2: a folder of pages keeps its own bookmarks
def test_a_volume_folder_of_pages_keeps_its_own_bookmarks(tmp_path):
    import shutil
    sdir = tmp_path / "S"
    own = ('<ComicInfo><Writer>W</Writer><Pages><Page Image="0" Bookmark="Their Ch 1"/><Page Image="1"/>'
           '<Page Image="2" Bookmark="Their Ch 2"/><Page Image="9" Bookmark="Past The End"/><Page Image="x" Bookmark="Not A Number"/>'
           '</Pages></ComicInfo>')
    rip = rip_folder(sdir, own)
    before = tree(sdir)
    folder, tmp = library.stage_volume(rip, ["Volume 01"], sdir, log=lambda m: None, title="Ci v01")
    assert sorted(f.name for f in folder.iterdir()) == ["001.jpg", "002.jpg", "003.jpg", "ComicInfo.xml"]   # no cover: the pages where they lie
    assert staged_info(folder) == ({"Writer": "W", "Title": "Ci v01"}, [(0, "Their Ch 1"), (2, "Their Ch 2")])
    shutil.rmtree(tmp)
    cover = library.set_cover(sdir, 1, jpg(50), ".jpg")
    folder, tmp = library.stage_volume(rip, ["Volume 01"], sdir, log=lambda m: None, cover=cover, title="Ci v01")
    assert sorted(d.name for d in folder.iterdir() if d.is_dir()) == ["0000 000 Cover", "0001 Volume 01"]
    assert staged_info(folder)[1] == [(1, "Their Ch 1"), (3, "Their Ch 2")]      # moved along by the cover, not replaced
    shutil.rmtree(tmp)
    (rip / "ComicInfo.xml").write_text("<ComicInfo><Writer>W</Writer></ComicInfo>", "utf-8")
    folder, tmp = library.stage_volume(rip, ["Volume 01"], sdir, log=lambda m: None, cover=cover, title="Ci v01")
    assert staged_info(folder)[1] == [(1, "Volume 01")]                          # none of its own: one for the volume
    shutil.rmtree(tmp)
    assert [f for f in tree(sdir) if f.startswith("Volume 01")] == [f for f in before if f.startswith("Volume 01")]


# ---------------------------------------------------------------- 3 and 4: a file too large or unreadable is left out, and the log says so
def test_an_oversized_or_broken_comicinfo_is_left_out_and_logged(tmp_path, monkeypatch):
    import shutil
    sdir = tmp_path / "S"
    rip = rip_folder(sdir, "<ComicInfo><Writer>W</Writer><Summary>" + "s" * 10_000 + "</Summary></ComicInfo>")
    logs = []
    folder, tmp = library.stage_volume(rip, ["Volume 01"], sdir, log=logs.append, title="T v01")
    fields = staged_info(folder)[0]
    assert fields["Writer"] == "W" and len(fields["Summary"]) == library.FIELD_MAX == 4000 and not logs    # one field: capped
    shutil.rmtree(tmp)
    (rip / "ComicInfo.xml").write_text("<ComicInfo><Summary>" + "s" * (library.INFO_MAX + 10) + "</Summary></ComicInfo>", "utf-8")
    import xml.etree.ElementTree as ET
    parsed = []
    real_parse = ET.parse
    monkeypatch.setattr(ET, "parse", lambda src, *a, **k: (parsed.append(str(src)), real_parse(src, *a, **k))[1])
    folder, tmp = library.stage_volume(rip, ["Volume 01"], sdir, log=logs.append, title="T v01")
    assert staged_info(folder) == ({"Title": "T v01"}, []) and parsed == []          # never read
    assert len(logs) == 1 and "the folder's ComicInfo.xml couldn't be read (it is 1,000 KB" in logs[0] \
        and "only the book's own details were written" in logs[0]
    shutil.rmtree(tmp)
    monkeypatch.undo()
    for broken in ("<ComicInfo><Title>cut off", "not xml at all", ""):
        (rip / "ComicInfo.xml").write_text(broken, "utf-8")
        logs.clear()
        folder, tmp = library.stage_volume(rip, ["Volume 01"], sdir, log=logs.append, title="T v01")
        assert tmp and staged_info(folder) == ({"Title": "T v01"}, [])
        assert len(logs) == 1 and "the folder's ComicInfo.xml couldn't be read (" in logs[0], broken
        shutil.rmtree(tmp)
    (rip / "ComicInfo.xml").unlink()                                              # simply not there: not a word
    logs.clear()
    assert library.stage_volume(rip, ["Volume 01"], sdir, log=logs.append, title="T v01") == (rip, None) and not logs
    assert library._own_info(rip / "ComicInfo.xml", logs.append) == ([], []) and not logs


# ---------------------------------------------------------------- 5 and the smaller round 8 items
def test_names_with_characters_that_are_not_text_do_not_break_a_job(site):
    settings, st, state = site
    # a control character or half a character pair in the title or author would break the book's XML
    args = kcc.build_args({"profile": "KPW6", "format": "EPUB"}, "Ti\x01tle\ud800 v01\ufffe", "Au\x02thor\udfff", "")
    assert "--title=Title v01" in args and "--author=Author" in args
    assert kcc.build_args({"profile": "KPW6", "format": "EPUB"}, None, None, "") == kcc.build_args({"profile": "KPW6", "format": "EPUB"}, "", "", "")
    # half a character pair in a site's chapter name: not part of any folder name, and the download goes through
    assert library.safe_name("Chapter 1 \ud800") == "Chapter 1" and library.safe_name("A\udfffB") == "AB"
    assert all("\ud800" not in n for n in library.chapter_names(Path(settings["library"]) / "X", "Chapter 1 \ud800"))
    st = {**st, "chapters": [{"id": "c1", "name": "Chapter 1 \ud800", "number": 1.0}], "mapping": [{"volume": 1, "start": 1, "end": 1}]}
    j = pipeline(settings, st, ["download", "organize"], [1])
    assert j.status == "done", "\n".join(j.lines)
    sdir = library.series_dir(settings, st["title"])
    assert (sdir / "Volume 1" / "Chapter 1").is_dir() and server.plan(settings, st)["volumes"][0]["downloaded"] == 1


def test_the_page_round_8_wording_and_wiring():
    static = Path(server.__file__).parent / "static"
    js, css = app_js(), app_css()
    # the series page counts the volumes the Library card counts: not an empty one whose folders were left out
    assert "const counted = vols.filter(v => v.chapters.length || v.cbz_exists).length;" in js
    assert "`${Math.min(done, counted)} of ${counted} made into books`" in js and "of ${vols.length} made into books" not in js
    # a dimmed card's own line about itself stays at full strength
    assert ".vcard.disabled{cursor:default}" in css and ".vcard.disabled{opacity" not in css
    assert ".vcard.disabled .vc-img,.vcard.disabled .vc-body>:not(.vc-state){opacity:.45}" in css
    assert 'if (name === "home") $("#q").focus({preventScroll: true});' in js   # Search opens ready to type


# ================================================================ audit round 9
# ---------------------------------------------------------------- 1: no ComicInfo.xml stops a job or leaves a temp folder
def test_a_comicinfo_in_an_unknown_encoding_costs_only_its_details(tmp_path, monkeypatch):
    import shutil
    sdir = tmp_path / "S"
    rip = rip_folder(sdir, "x")
    made = []
    real = tempfile.mkdtemp
    monkeypatch.setattr(library.tempfile, "mkdtemp", lambda *a, **k: (made.append(real(*a, **k)), made[-1])[1])
    for enc in ("foo", "unicode", "x-mac-roman"):
        (rip / "ComicInfo.xml").write_text(f'<?xml version="1.0" encoding="{enc}"?><ComicInfo><Writer>W</Writer></ComicInfo>', "utf-8")
        logs = []
        folder, tmp = library.stage_volume(rip, ["Volume 01"], sdir, log=logs.append, title="T v01")   # it raised LookupError
        assert tmp and staged_info(folder)[0]["Title"] == "T v01", enc
        if "Writer" not in staged_info(folder)[0]:                                # an encoding Python doesn't know: said once
            assert len(logs) == 1 and "the folder's ComicInfo.xml couldn't be read (" in logs[0] \
                and logs[0].endswith("only the book's own details were written"), enc
        shutil.rmtree(tmp)
    assert library._own_info(rip / "ComicInfo.xml", lambda m: None) is not None
    (rip / "ComicInfo.xml").write_text('<?xml version="1.0" encoding="foo"?><ComicInfo><Writer>W</Writer></ComicInfo>', "utf-8")
    logs = []
    assert library._own_info(rip / "ComicInfo.xml", logs.append) == ([], []) and len(logs) == 1
    # whatever else goes wrong, a stopped job included: the temp folder is gone before the error goes on
    for err in (KeyboardInterrupt, RuntimeError):
        def refuse(*a, err=err, **k):
            raise err()
        monkeypatch.setattr(library, "_staged_info", refuse)
        with pytest.raises(err):
            library.stage_volume(rip, ["Volume 01"], sdir, log=lambda m: None, title="T v01")
    logs = []

    def no_memory(*a, **k):
        raise MemoryError()
    monkeypatch.setattr(library, "_staged_info", no_memory)
    assert library.stage_volume(rip, ["Volume 01"], sdir, log=logs.append, title="T v01") == (rip, None)
    assert "couldn't lay the volume out for the book (MemoryError); converting the folder as it is" in logs[-1]   # not "()"
    assert len(made) == 6 and not any(os.path.exists(d) for d in made)


# ---------------------------------------------------------------- 2: the file is found whatever the case of its name
@pytest.mark.parametrize("name", ["comicinfo.xml", "COMICINFO.XML", "ComicInfo.xml"])
def test_a_comicinfo_under_any_spelling_of_its_name_is_used(tmp_path, name):
    import re
    import shutil
    sdir = tmp_path / "S"
    rip = rip_folder(sdir)
    (rip / name).write_text('<ComicInfo><Writer>W</Writer><Pages><Page Image="1" Bookmark="Theirs"/></Pages></ComicInfo>', "utf-8")
    folder, tmp = library.stage_volume(rip, ["Volume 01"], sdir, log=lambda m: None, title="LC v01")
    try:
        assert tmp and staged_info(folder) == ({"Writer": "W", "Title": "LC v01"}, [(1, "Theirs")])
        assert [f.name for f in folder.iterdir() if f.name.lower() == "comicinfo.xml"] == ["ComicInfo.xml"]
        files = kcc.convert(kcc.command({}), folder, sdir / "Out", {**kcc.DEFAULT_OPTS, "format": "EPUB", "metadatatitle": 2},
                            title="LC v01", log=lambda m: None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    with zipfile.ZipFile(files[0]) as z:
        opf = z.read(next(n for n in z.namelist() if n.endswith(".opf"))).decode("utf-8")
    assert re.findall(r"<dc:title>(.*?)</dc:title>", opf) == ["LC v01"]            # it was '' for the two other spellings


# ---------------------------------------------------------------- 3: half a character pair in a series title or its authors
def test_a_series_title_or_author_that_is_not_text_does_not_break_the_plan(site):
    settings, st, state = site
    assert library._cut("A\ud800B" * 50, 10) == "ABABABABAB"                       # it raised UnicodeEncodeError
    sdir = library.series_dir(settings, "Sur\udc80 Title")
    name = library.out_base(settings, "Sur\udc80 Title", "A\ud800 B", 1, sdir=sdir)
    assert name == library.out_base(settings, "Sur Title", "A B", 1) and name.encode("utf-8")
    for change in ({"title": "Sur\udc80 Title"}, {"authors": "A\ud800"}):
        st2 = {**st, **change}
        p = server.plan(settings, st2)
        assert p["volumes"] and json.dumps(p).encode("utf-8")
        j = pipeline(settings, st2, ["download", "organize"], [1])
        assert j.status == "done", "\n".join(j.lines)


# ---------------------------------------------------------------- the smaller round 9 items
def test_round_9_bookmarks_and_cbz_details_are_clean(tmp_path):
    import shutil
    import xml.etree.ElementTree as ET
    # a CBZ's ComicInfo.xml stays XML whatever a site put in a title
    data = kcc._comicinfo_xml({"Title": "Ti\x02tle\ud800 &<1>", "Series": "\x01", "Number": 3, "Writer": None})
    root = ET.fromstring(data)
    assert {c.tag: c.text for c in root} == {"Title": "Title &<1>", "Number": "3"}
    # bookmarks: none that is only spaces, one per picture (the first)
    sdir = tmp_path / "S"
    rip = rip_folder(sdir, '<ComicInfo><Pages><Page Image="0" Bookmark="   "/><Page Image="1" Bookmark=" One "/>'
                           '<Page Image="1" Bookmark="Again"/><Page Image="2" Bookmark="\x09"/></Pages></ComicInfo>')
    folder, tmp = library.stage_volume(rip, ["Volume 01"], sdir, log=lambda m: None, title="T v01")
    assert staged_info(folder)[1] == [(1, "One")]
    shutil.rmtree(tmp)
    # the size is that of the file that is read: opened once
    src = (Path(library.__file__)).read_text("utf-8")
    body = src[src.index("def _own_info("):src.index("def _staged_info(")]
    assert body.count("open(own") == 1 and "os.fstat(" in body and ".stat()" not in body and "ET.parse" not in body


def test_slow_buttons_show_a_busy_state_and_cannot_be_clicked_twice():
    static = Path(server.__file__).parent / "static"
    js, css = app_js(), app_css()
    helper = js[js.index("async function whileBusy"):js.index('$("#libRefresh").onclick')]
    assert 'getAttribute("aria-busy") === "true") return' in helper     # a second click does nothing
    assert "finally" in helper and "disabled = false" in helper         # back to normal on success and on error
    for btn in ("#libRefresh", "#libCheck"):
        assert f'whileBusy($("{btn}")' in js
    assert 'whileBusy(e.currentTarget, "Checking' in js                 # Check site on a series page
    assert "prefers-reduced-motion" in css and "[aria-busy=true]::before{display:none" in css


# ================================================================ macOS app (mac-support)
def test_the_mac_build_names_its_dmg_by_version_and_checks_the_app_before_packing_it():
    sh = (ROOT / "build_mac.sh").read_text(encoding="utf-8")
    assert "Kanzen-$VER-mac.dmg" in sh and "-c requirements-lock.txt" in sh and "stamp_build.py" in sh
    assert sh.index("check_mac_app.py") < sh.index("codesign --force") < sh.index("hdiutil create")
    assert "codesign --verify" in sh and "|| true" not in sh                 # a failed signature stops the build
    assert 'KANZEN_DATA="$THROWAWAY"' in sh and 'trap \'rm -rf "$THROWAWAY"\' EXIT' in sh   # a throwaway settings
    # folder for the build, never yours, and it's gone afterwards
    spec = (ROOT / "packaging" / "Kanzen.spec").read_text(encoding="utf-8")
    assert '"LSMinimumSystemVersion": "14.0"' in spec and '"CFBundleVersion": VERSION' in spec
    assert '"_cffi_backend"' in spec and 'target_arch="arm64" if MAC' in spec


@pytest.mark.skipif(paths.SYSTEM != "Darwin", reason="reads Mach-O files with macOS's own tools")
def test_the_mac_build_stops_when_a_library_needs_a_newer_macos_than_the_app_promises(tmp_path):
    import plistlib
    import shutil
    import sys
    sys.path.insert(0, str(ROOT / "packaging"))
    try:
        import check_mac_app
    finally:
        sys.path.pop(0)
    app = tmp_path / "Kanzen.app" / "Contents"
    (app / "MacOS").mkdir(parents=True)
    shutil.copy2(Path(sys.executable).resolve(), app / "MacOS" / "Kanzen")           # a real arm64 program
    (app / "Resources").mkdir()
    (app / "Resources" / "build.json").write_text("{}", encoding="utf-8")            # not Mach-O: ignored
    for floor, bad in (("1.0", True), ("99.0", False)):
        (app / "Info.plist").write_bytes(plistlib.dumps({"LSMinimumSystemVersion": floor}))
        got_floor, found = check_mac_app.problems(tmp_path / "Kanzen.app")
        assert got_floor == floor and bool(found) == bad and all("MacOS/Kanzen" in f for f in found), found


@pytest.mark.parametrize("system", ["Darwin", "Linux"])
def test_the_mac_and_linux_windows_leave_dropping_files_to_the_add_buttons(monkeypatch, system):
    from kanzen import desktop
    monkeypatch.setattr(desktop.paths, "SYSTEM", system)
    assert desktop.Desktop().bind_drop() is None             # no window at all: anything that touched one would fail
    js = app_js()
    drop = js[js.index('dz.addEventListener("drop"'):js.index('window.addEventListener("dragover"')]
    assert 'CFG.platform !== "Windows"' in drop and "Use Add files or Add folder" in drop


def test_https_on_a_mac_trusts_the_macs_own_certificates_and_windows_is_left_as_it_was(monkeypatch):
    import ssl
    import subprocess
    import urllib.request
    monkeypatch.setattr(net.paths, "SYSTEM", "Windows")
    assert net._tls_handlers() == []                                         # Windows' Python reads its own store
    monkeypatch.setattr(net.paths, "SYSTEM", "Darwin")
    ctx = ssl.create_default_context()
    monkeypatch.setattr(net, "mac_tls_context", lambda: ctx)
    (h,) = net._tls_handlers()
    assert isinstance(h, urllib.request.HTTPSHandler) and h._context is ctx
    for name in ("_tls", "_handlers", "_opener"):                            # put back after the test
        monkeypatch.setattr(net, name, getattr(net, name))
    net._tls = [h]
    net.configure("http://127.0.0.1:8080")                                   # a proxy keeps the Mac's certificates
    assert net._handlers[0] is h and isinstance(net._handlers[1], urllib.request.ProxyHandler)
    assert h in net._opener.handlers
    monkeypatch.undo()                                                       # the real mac_tls_context again
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", "no keychain"))
    assert net.mac_tls_context() is None                                     # nothing readable: Python's default stays


@pytest.mark.skipif(paths.SYSTEM != "Darwin", reason="reads this Mac's keychains")
def test_the_mac_context_holds_the_system_roots_and_still_checks_names():
    import ssl
    ctx = net.mac_tls_context()
    assert ctx.cert_store_stats()["x509_ca"] > 50
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname


def test_sidebar_toggle_is_wired_up_without_inline_script():
    """The collapse button exists, is labelled for the keyboard, and the rail rules are in the stylesheet."""
    static = Path(server.__file__).parent / "static"
    html = (static / "index.html").read_text(encoding="utf-8")
    js = (static / "js" / "shell.js").read_text(encoding="utf-8")
    css = (static / "css" / "narrow.css").read_text(encoding="utf-8")
    assert 'id="railToggle"' in html and 'aria-label="Collapse sidebar"' in html and 'aria-expanded="true"' in html
    assert 'store.set("rail-min"' in js and 'store.get("rail-min"' in js
    assert "body.rail-min .navlist a>span:not(.badge)" in css


# ================================================================ Linux
def test_the_linux_build_uses_a_throwaway_settings_folder_and_packs_the_app_by_version():
    sh = (ROOT / "build_linux.sh").read_text(encoding="utf-8")
    assert sh.startswith("#!/bin/bash") and "set -euo pipefail" in sh
    assert "-c requirements-lock.txt" in sh and "stamp_build.py" in sh and "packaging/Kanzen.spec" in sh
    assert 'KANZEN_DATA="$THROWAWAY"' in sh and 'trap \'rm -rf "$THROWAWAY"\' EXIT' in sh
    assert "Kanzen-$VER-linux-$ARCH.tar.gz" in sh and "|| true" not in sh
    assert sh.index("gi.require_version") < sh.index("PyInstaller")      # no GTK: stop before building
    spec = (ROOT / "packaging" / "Kanzen.spec").read_text(encoding="utf-8")
    assert 'icon=None if LINUX' in spec and 'target_arch="arm64" if MAC else None' in spec
    assert '["_cffi_backend"] if MAC or LINUX' in spec          # without it the built app can't load the converter


def test_linux_settings_live_in_the_xdg_config_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "SYSTEM", "Linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert paths._data_dir() == tmp_path / "cfg" / "kanzen"
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert paths._data_dir() == Path.home() / ".config" / "kanzen"


def test_a_message_box_on_linux_uses_zenity_or_kdialog_and_never_reads_markup(monkeypatch):
    import shutil
    import subprocess
    ran = []
    monkeypatch.setattr(paths, "SYSTEM", "Linux")
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: ran.append(args))
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/zenity" if name == "zenity" else None)
    paths.notify("Kanzen couldn't start: <b>port</b> & more")
    assert ran == [["zenity", "--info", "--title", "Kanzen", "--text", "Kanzen couldn't start: <b>port</b> & more",
                    "--no-markup"]]
    ran.clear()
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/kdialog" if name == "kdialog" else None)
    paths.notify("hello")
    assert ran == [["kdialog", "--title", "Kanzen", "--msgbox", "hello"]]
    ran.clear()
    monkeypatch.setattr(shutil, "which", lambda name: None)
    paths.notify("hello")                                     # neither: only the terminal, and no error
    assert ran == []


def test_only_the_windows_app_installs_updates_itself(monkeypatch):
    from kanzen import updater
    for system, own in (("Windows", False), ("Darwin", True), ("Linux", True)):
        monkeypatch.setattr(updater.paths, "SYSTEM", system)
        assert updater.notify_only() is own


def test_linux_unpacks_rar_and_7z_with_bsdtar_when_it_is_installed(monkeypatch):
    import shutil
    monkeypatch.setattr(kcc.paths, "SYSTEM", "Linux")
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/bsdtar" if name == "bsdtar" else None)
    assert kcc.system_tar() == "/usr/bin/bsdtar"
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert kcc.system_tar() == "tar"
    monkeypatch.setattr(kcc.paths, "SYSTEM", "Darwin")
    assert kcc.system_tar() == "tar"


# ---------------------------------------------------------------- download sites start switched off
def test_a_new_install_has_no_site_on_and_an_old_one_keeps_them_all(own_data):
    assert library.load_settings()["sites"] == []                            # nothing saved yet: a new install
    library.SETTINGS_FILE.write_text(json.dumps({"library": "D:/Manga"}), encoding="utf-8")
    assert library.load_settings()["sites"] == list(sources.SOURCES)         # saved before the switch existed
    library.update_settings({"sites": []})
    assert library.load_settings()["sites"] == []                            # turned all off: stays off


def test_the_sites_setting_keeps_known_sites_and_a_default_that_is_on():
    keys = list(sources.SOURCES)
    out = library.clean_settings({**library.default_settings(), "sites": [keys[-1], "nope", keys[-1]],
                                  "default_source": keys[0]})
    assert out["sites"] == [keys[-1]] and out["default_source"] == keys[-1]
    assert library.clean_settings({**library.default_settings(), "sites": "all"})["sites"] == []


def test_a_site_that_is_switched_off_is_never_reached(app, monkeypatch):
    url, lib = app
    import types
    asked = []
    monkeypatch.setitem(sources.SOURCES, "fake", types.SimpleNamespace(
        KEY="fake", NAME="Fake site", HOME="https://fake.invalid", parse_url=lambda u: "S1" if "fake.invalid" in u else None,
        search=lambda q: asked.append(q) or [{"id": "S1", "title": q}],
        series_info=lambda sid: asked.append(sid)))
    call(url, "settings", {"sites": []})
    assert {x["key"]: x["on"] for x in call(url, "sources")} == {k: False for k in sources.SOURCES}
    for path in ("search?q=x&source=fake", "search?q=x&source=all", "resolve?url=https://fake.invalid/s/1",
                 "series?source=fake&id=S1"):
        assert status_of(url, "api/" + path) == 403, path
    assert asked == []
    with pytest.raises(urllib.error.HTTPError) as e:
        call(url, "search?q=x&source=all")
    assert "Settings" in json.loads(e.value.read())["error"]
    call(url, "settings", {"sites": ["fake"]})
    assert call(url, "search?q=x&source=all")["results"][0]["source"] == "fake" and asked == ["x"]
    assert [x["key"] for x in call(url, "sources") if x["on"]] == ["fake"]


def test_a_series_on_a_site_switched_off_is_not_downloaded_or_checked(site):
    settings, st, state = site
    off = {**settings, "sites": []}
    j = run(off, st, ["download"])
    assert state["fetched"] == [] and any("switched off" in ln for ln in j.lines)
    library.save_series_state(library.series_dir(off, st["title"]), st)
    j = server.check_updates(off)
    server.run_job(j)
    assert j.status == "done" and any("switched off" in ln and st["title"] in ln for ln in j.lines)


def test_the_setup_asks_which_sites_to_switch_on_and_the_readme_names_none():
    html = page_files.read("index.html")
    assert 'id="setupSites"' in html and "<li>Sites</li>" in html and 'id="siteList"' in html
    js = app_js()
    assert "sites, onboarded: true" in js and "setupSitesPicked" in js
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
    for m in sources.SOURCES.values():
        if m.KEY != "mangadex":                       # MangaDex is also where volume lists are looked up
            assert m.NAME not in readme and m.HOME.split("//")[1] not in readme, m.NAME
    assert "Settings > Sites" in readme


def test_covers_from_a_site_switched_off_are_not_fetched(app, monkeypatch):
    url, lib = app
    import types
    fetched = []
    monkeypatch.setitem(sources.SOURCES, "fake", types.SimpleNamespace(KEY="fake", NAME="Fake site",
                                                                       HOME="https://fake.invalid", PAGE_HEADERS={}))
    monkeypatch.setattr(server, "fetch", lambda u, **kw: fetched.append(u) or b"")
    call(url, "settings", {"sites": []})
    cover = "https://fake.invalid/cover-" + uuid.uuid4().hex + ".jpg"
    assert status_of(url, "api/img?" + urllib.parse.urlencode({"source": "fake", "url": cover})) == 404
    assert fetched == []
    call(url, "settings", {"sites": ["fake"]})
    status_of(url, "api/img?" + urllib.parse.urlencode({"source": "fake", "url": cover}))
    assert fetched == [cover]


# ---------------------------------------------------------------- how the app feels: news, waits, shortcuts
def test_whats_new_is_shown_after_an_update_and_never_on_a_new_install(own_data):
    assert library.load_settings()["seen_version"] == ""                      # new install: nothing to tell
    library.SETTINGS_FILE.write_text(json.dumps({"library": "D:/Manga"}), encoding="utf-8")
    assert library.load_settings()["seen_version"] == "0"                     # saved by an older version
    js = app_js()
    assert "const WHATS_NEW" in js and "showNews()" in js and "seen_version: v" in js
    assert "WHATS_NEW" in (Path(__file__).resolve().parent.parent / "docs" / "release-process.md").read_text(encoding="utf-8")


def test_waits_say_what_is_happening_and_finished_work_is_announced():
    js = app_js()
    assert "function timeLeft(j)" in js and "renderRunProgress(jobs)" in js and 'id="runProgress"' in page_files.read("index.html")
    assert "didn't finish. Open Activity for details." in js and "just-made" in js and "just-made" in app_css()


def test_familiar_shortcuts_and_fewer_controls_in_the_simple_view():
    js = app_js()
    assert 'e.key === ","' in js and 'e.key.toLowerCase() === "f"' in js and "e.button === 3" in js
    html = page_files.read("index.html")
    assert 'id="libRefresh" class="outline secondary adv-only"' in html and 'id="libSize" class="adv-only"' in html
