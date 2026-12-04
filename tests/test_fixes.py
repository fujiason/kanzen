"""One test per bug found while reading the code for release: each failed before its fix."""
import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import zipfile

import pytest

from kanzen import kcc, library, net, server, volumes
from test_server import call, page, status_of, wait_job


# ---------------------------------------------------------------- settings
@pytest.fixture
def own_settings(tmp_path, monkeypatch):
    """A settings folder of its own, as on a computer where the app has never run."""
    monkeypatch.setattr(library, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(library, "LEGACY_SETTINGS", tmp_path / "legacy-settings.json")
    monkeypatch.setattr(library, "PROGRESS_FILE", tmp_path / "reading.json")
    monkeypatch.setattr(library, "READER_FILE", tmp_path / "reader.json")
    monkeypatch.setattr(library, "hakuneko_dir", lambda: None)
    return tmp_path


def test_zero_chapters_per_volume_cannot_loop_for_ever():
    """Clearing the 'chapters per volume' box saved 0, and fixed(0, ...) never reached the last chapter."""
    assert volumes.fixed(0, 10)[-1] == {"volume": 10, "start": 10.0, "end": 10.0}
    assert len(volumes.fixed("", 3)) == 3 and len(volumes.fixed(5, 1e12)) <= 20001
    s = library.clean_settings({**library.default_settings(), "per_volume_default": 0, "download_threads": "",
                                "request_delay": -3, "theme": "pink", "default_source": "nowhere", "library": "  "})
    assert s["per_volume_default"] == 1 and s["download_threads"] == 4 and s["request_delay"] == 0
    assert s["theme"] == "auto" and s["default_source"] == "weebcentral" and s["library"]
    m, label = server.auto_mapping(s, ["x"], None, 12, "fixed", per_volume=0)
    assert len(m) == 12 and "1 chapters" in label


def test_settings_from_the_page_are_cleaned(app):
    url, lib = app
    s = call(url, "settings", {"per_volume_default": 0, "download_threads": 99, "request_delay": "abc"})
    assert s["per_volume_default"] == 1 and s["download_threads"] == 16 and s["request_delay"] == 0
    assert call(url, "mapping", {"titles": [], "max_chapter": 7, "source": "fixed", "per_volume": 0})["mapping"]
    call(url, "settings", {"per_volume_default": 5, "download_threads": 4})


def test_two_quick_setting_changes_keep_both(own_settings):
    """The page saves each field on its own; a slow save used to write back the other field's old value."""
    library.save_settings(library.default_settings())
    errors = []

    def change(i):
        try:
            library.update_settings({"kcc_opts": {f"opt{i}": i}})
            library.update_settings({"proxy" if i % 2 else "kcc_extra_args": f"v{i}"})
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=change, args=(i,)) for i in range(24)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    s = library.load_settings()
    assert not errors and all(s["kcc_opts"].get(f"opt{i}") == i for i in range(24))
    assert s["kcc_opts"]["profile"] == "KPW6" and not list(own_settings.glob("*.tmp"))


def test_an_unreadable_settings_file_is_kept_not_lost(own_settings):
    library.SETTINGS_FILE.write_text("{ this is not json", encoding="utf-8")
    assert library.load_settings()["theme"] == "auto"                    # the app still starts
    assert (own_settings / "settings.unreadable.json").read_text(encoding="utf-8").startswith("{ this")


# ---------------------------------------------------------------- first run
def test_setup_shows_once_and_never_for_existing_users(own_settings):
    assert library.first_run()                                           # nothing saved yet
    library.update_settings({"onboarded": False, "library": str(own_settings / "lib")})
    assert library.first_run()                                           # started, closed half way: ask again
    library.update_settings({"onboarded": True})
    assert not library.first_run()
    # someone who used the app before this version has settings without the flag: never asked
    library.SETTINGS_FILE.write_text(json.dumps({"library": "D:/Manga", "theme": "dark"}), encoding="utf-8")
    assert not library.first_run() and library.load_settings()["library"] == "D:/Manga"


def test_setup_suggests_hakunekos_folder(own_settings, monkeypatch):
    haku = own_settings / "HakuNeko"
    (haku / "Some Series").mkdir(parents=True)
    (haku / ".hidden").mkdir()
    monkeypatch.setattr(library, "hakuneko_dir", lambda: str(haku))
    info = server.setup_info(library.load_settings())
    assert info["hakuneko"] == str(haku) and info["current"] == str(haku) and info["found"][str(haku)] == 1
    assert info["default"] == library.default_library() and info["found"][info["default"]] is None   # not there yet
    assert set(info["found"]) == {str(haku), info["default"]}
    monkeypatch.setattr(library, "hakuneko_dir", lambda: None)
    assert server.setup_info(library.load_settings())["current"] == library.default_library()


def test_the_setup_can_create_the_library_folder(app, tmp_path):
    url, lib = app
    new = tmp_path / "New Manga Folder"
    s = call(url, "settings", {"library": str(new), "create_library": True})
    assert new.is_dir() and s["library"] == str(new) and s["library_exists"]
    assert call(url, "library") == []
    s = call(url, "settings", {"library": str(lib)})
    assert s["library_exists"] and "create_library" not in s and "first_run" in s
    assert set(call(url, "setup")) == {"hakuneko", "default", "current", "found"}


# ---------------------------------------------------------------- naming and paths
def test_a_typo_in_a_naming_template_does_not_break_series_pages():
    s = {**library.default_settings(), "filename_template": "{title} {vol} v{volume2}{suffix} {0} {title.x}",
         "volume_folder_template": "Tome {volume}{nope}"}
    assert library.out_base(s, "Blue Box", "Kouji Miura", 3) == "Blue Box {vol} v03 {0} {title.x}"
    assert library.volume_folder(s, 3, " (incomplete)") == "Volume 3 (incomplete)"     # still found as a volume folder
    assert library.volume_folder({"volume_folder_template": "Volume {volume3}{suffix}"}, 3) == "Volume 003"
    assert library.out_base({"filename_template": "{suffix}"}, "T", "", 2) == "Volume 2"   # never an empty name


def test_names_windows_cannot_use_are_made_safe():
    assert library.safe_name("CON") == "_CON" and library.safe_name("nul.txt") == "_nul.txt"
    assert library.safe_name("Line\tone\nLine two") == "Line one Line two"
    assert library.safe_name("Ends with dots. . .") == "Ends with dots"
    assert library.safe_name('What? "Now": a/b') == "What 'Now' - a-b"
    assert library.safe_name("Vol. 1") == "Vol. 1" and library.safe_name("Console") == "Console"


def test_a_volume_map_with_empty_boxes_still_plans(app):
    url, lib = app
    chapters = [{"name": f"Chapter {n}", "number": float(n)} for n in range(1, 7)]
    st = {"title": "Half Edited", "authors": "", "chapters": chapters, "overrides": {"Chapter 6": "abc", "Chapter 1": "2"},
          "mapping": [{"volume": 1, "start": None, "end": 3}, {"volume": 2, "start": 4, "end": ""}, {"volume": "x", "start": 1},
                      {"volume": 2, "start": 9, "end": 10}, "junk", {"volume": 3, "start": 5, "end": 2}]}
    p = call(url, "plan", st)
    assert p["assignment"]["Chapter 4"] == 2 and p["assignment"]["Chapter 1"] == 2 and p["assignment"]["Chapter 5"] == 3
    assert volumes.clean_mapping(st["mapping"]) == [{"volume": 2, "start": 4.0, "end": None},
                                                    {"volume": 3, "start": 5.0, "end": 5.0}]


def test_a_series_folder_outside_the_library_is_refused(app):
    url, lib = app
    for extra in ({}, {"online": 1}):
        assert status_of(url, "api/series?" + urllib.parse.urlencode({"folder": "..", **extra})) == 404
        assert status_of(url, "api/series?" + urllib.parse.urlencode({"folder": "No Such", **extra})) == 404
    assert status_of(url, "api/series?" + urllib.parse.urlencode({"url": "https://example.invalid/not-a-series"})) == 400


# ---------------------------------------------------------------- organise
def test_merging_two_folders_of_one_volume_does_not_nest_chapters(tmp_path):
    s = library.default_settings()
    sdir = tmp_path / "S"
    for folder, chs in (("Volume 1", (1, 2)), ("Volume 1 (incomplete)", (2, 3))):
        for ch in chs:
            (sdir / folder / f"Chapter {ch}").mkdir(parents=True)
            (sdir / folder / f"Chapter {ch}" / "01.jpg").write_bytes(b"x" + folder.encode())
    chapters = [{"name": f"Chapter {n}", "number": float(n)} for n in (1, 2, 3)]
    assignment, vols = volumes.assign(chapters, [{"volume": 1, "start": 1, "end": 3}])
    log = []
    library.organise(s, sdir, assignment, vols, log=log.append)
    assert sorted(p.name for p in (sdir / "Volume 1").iterdir()) == ["Chapter 1", "Chapter 2", "Chapter 3"]
    assert not (sdir / "Volume 1" / "Chapter 2" / "Chapter 2").exists()          # it used to end up in here
    assert (sdir / "Volume 1" / "Chapter 2" / "01.jpg").read_bytes() == b"xVolume 1"
    assert (sdir / "Volume 1 (incomplete)" / "Chapter 2").is_dir() and any("already has it" in ln for ln in log)


def test_an_empty_chapter_folder_is_downloaded_again(tmp_path, monkeypatch):
    class Site:
        NAME, KEY, PAGE_HEADERS = "Fake", "fake", {}
        chapter_pages = staticmethod(lambda cid: ["https://example.invalid/1.jpg"])
    monkeypatch.setattr(library, "fetch", lambda url, **kw: b"\xff\xd8\xff rest of a jpeg")
    (tmp_path / "Chapter 1").mkdir()                                     # left over from an interrupted move
    assert library.download_chapter(tmp_path, {"id": "c1", "name": "Chapter 1"}, Site) == "1 pages"
    assert library.download_chapter(tmp_path, {"id": "c1", "name": "Chapter 1"}, Site) == "exists"


# ---------------------------------------------------------------- converting
def cbz_with_pages(path, n=3):
    with zipfile.ZipFile(path, "w") as z:
        for i in range(1, n + 1):
            page(path.parent / f"_p{i}.jpg", i)
            z.write(path.parent / f"_p{i}.jpg", f"{i:02d}.jpg")
            (path.parent / f"_p{i}.jpg").unlink()
    return path.read_bytes()


def test_converting_a_file_next_to_itself_keeps_the_original(app, tmp_path):
    """CBZ in, CBZ out, same folder: the result used to replace the file it was made from."""
    url, lib = app
    src = tmp_path / "My Book.cbz"
    before = cbz_with_pages(src)
    j = wait_job(url, call(url, "convert_files", {"paths": [str(src)], "opts": {"format": "CBZ"}})["job"])
    assert j["status"] == "done", "\n".join(j["lines"])
    assert src.read_bytes() == before
    assert sorted(f.name for f in tmp_path.iterdir()) == ["My Book (converted).cbz", "My Book.cbz"]
    assert j["out_dirs"] == [str(tmp_path)]
    j = wait_job(url, call(url, "convert_files", {"paths": [str(src)], "opts": {"format": "CBZ"}})["job"])
    assert j["status"] == "done" and src.read_bytes() == before          # a second run never replaces anything either
    assert sorted(f.name for f in tmp_path.iterdir()) == ["My Book (converted 2).cbz", "My Book (converted).cbz", "My Book.cbz"]


def test_two_inputs_with_the_same_name_are_unpacked_apart(tmp_path):
    a, b = tmp_path / "a" / "Volume 1.cbz", tmp_path / "b" / "Volume 1.cbz"
    for f, name in ((a, "from-a.jpg"), (b, "from-b.jpg")):
        f.parent.mkdir()
        with zipfile.ZipFile(f, "w") as z:
            z.writestr(name, b"\xff\xd8\xff")
    work = tmp_path / "work"
    work.mkdir()
    da, db = kcc.prepare_input(a, work), kcc.prepare_input(b, work)
    assert da != db and (da / "from-a.jpg").is_file() and (db / "from-b.jpg").is_file()
    assert da.name == db.name == "Volume 1"                              # KCC names the book after the folder


def test_a_failed_book_info_save_leaves_the_file_alone(tmp_path):
    bad = tmp_path / "Broken.cbz"
    bad.write_bytes(b"this is not a zip file")
    with pytest.raises(zipfile.BadZipFile):
        kcc.write_comicinfo(bad, {"Series": "X"})
    assert bad.read_bytes() == b"this is not a zip file" and list(tmp_path.iterdir()) == [bad]


def test_book_info_of_a_non_cbz_is_a_clear_error(app, tmp_path):
    url, lib = app
    bad = lib / "Broken.cbz"
    bad.write_bytes(b"not a zip")
    assert status_of(url, "api/meta?" + urllib.parse.urlencode({"path": str(bad)})) == 400
    bad.unlink()
    assert status_of(url, "api/meta?" + urllib.parse.urlencode({"path": str(tmp_path / "x.txt")})) == 400
    assert status_of(url, "api/meta") == 400


def test_quitting_stops_running_conversions(monkeypatch):
    killed = []
    monkeypatch.setattr(kcc, "_kill_tree", killed.append)
    fake = object()
    monkeypatch.setattr(kcc, "ACTIVE", {fake})
    kcc.kill_all()
    assert killed == [fake]


# ---------------------------------------------------------------- jobs
def test_cancelling_a_waiting_job_shows_at_once(monkeypatch):
    monkeypatch.setattr(server, "JOBS", [])
    monkeypatch.setattr(server.Q, "put", lambda j: None)                 # the worker is busy with something else
    ran = []
    j = server.submit("waits its turn", lambda job: ran.append(1))
    assert j.status == "queued" and server.cancel_job(j.id)
    assert j.status == "cancelled" and j.view()["lines"][-1].endswith("cancelled")
    server.run_job(j)                                                    # when the worker reaches it: skipped
    assert not ran and j.status == "cancelled"
    assert not server.cancel_job(j.id) and not server.cancel_job(None) and not server.cancel_job(999999)


def test_a_cancel_interrupts_the_wait_between_retries():
    j = server.Job("x", lambda job: None)
    threading.Timer(0.2, lambda: setattr(j, "cancelled", True)).start()
    t = time.time()
    assert j.sleep(30) is False and time.time() - t < 3
    assert server.Job("y", lambda job: None).sleep(0.05) is True


def test_a_job_error_is_reported_in_plain_words():
    def offline(job):
        raise urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed"))
    j = server.Job("x", offline)
    server.run_job(j)
    assert j.status == "error" and j.finished and "Check your internet connection" in j.lines[-1]
    assert len(j.lines) == 1                                             # no traceback for an everyday failure

    def bug(job):
        raise KeyError("oops")
    j = server.Job("y", bug)
    server.run_job(j)
    assert j.status == "error" and any("Traceback" in ln for ln in j.lines)


def test_checking_for_new_chapters_without_a_library_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "submit", lambda title, fn: server.Job(title, fn))
    j = server.check_updates({**library.default_settings(), "library": str(tmp_path / "gone")})
    server.run_job(j)
    assert j.status == "error" and "doesn't exist" in j.lines[-1]
    j = server.check_updates({**library.default_settings(), "library": str(tmp_path)}, ["..", "nope"])
    server.run_job(j)
    assert j.status == "done" and "no series is linked" in j.lines[-1]


def test_a_run_without_a_title_or_steps_is_refused(app):
    url, lib = app
    assert status_of(url, "api/run", body={"state": {"title": " . "}, "actions": ["organize"]}) == 400
    assert status_of(url, "api/run", body={"state": {"title": "X"}, "actions": ["nonsense"]}) == 400
    assert status_of(url, "api/run", body={}) == 400
    assert status_of(url, "api/job?id=abc") == 200 and call(url, "job?id=abc") == {}
    assert status_of(url, "api/convert_files", body={"paths": [None, 5, ""]}) == 400


# ---------------------------------------------------------------- network
def test_offline_fails_fast_instead_of_retrying(monkeypatch):
    slept, calls = [], []

    class Opener:
        def open(self, req, timeout=None):
            calls.append(req.full_url)
            raise urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed"))
    monkeypatch.setattr(net, "_opener", Opener())
    monkeypatch.setattr(net.time, "sleep", slept.append)
    with pytest.raises(urllib.error.URLError) as e:
        net.fetch("https://example.invalid/x")
    assert len(calls) == 1 and not slept                                 # it used to wait 22 seconds first
    assert net.explain(e.value) == "Couldn't reach the site. Check your internet connection."


def test_no_wait_after_the_last_attempt(monkeypatch):
    slept = []

    class Opener:
        def open(self, req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 503, "busy", {}, None)
    monkeypatch.setattr(net, "_opener", Opener())
    monkeypatch.setattr(net.time, "sleep", slept.append)
    with pytest.raises(urllib.error.HTTPError) as e:
        net.fetch("https://example.invalid/x", retries=3)
    assert len(slept) == 2 and "503" in net.explain(e.value)
    assert "blocking" in net.explain(urllib.error.HTTPError("u", 403, "", {}, None))
    assert "too long" in net.explain(TimeoutError())


def test_a_cover_that_is_not_a_picture_is_not_served_or_cached(app, monkeypatch):
    url, lib = app
    monkeypatch.setattr(server, "fetch", lambda *a, **k: b"<html>Access denied</html>")
    q = "api/img?" + urllib.parse.urlencode({"source": "mangadex", "url": "https://example.invalid/not-a-cover.jpg"})
    assert status_of(url, q) == 404

    def offline(*a, **k):
        raise urllib.error.URLError("down")
    monkeypatch.setattr(server, "fetch", offline)
    assert status_of(url, q) == 404
    import hashlib
    from kanzen import paths
    cached = paths.DATA_DIR / "covers-cache" / (hashlib.sha1(b"https://example.invalid/not-a-cover.jpg").hexdigest() + ".img")
    assert not cached.exists() and not list(cached.parent.glob(cached.stem + "*"))     # nothing was kept for next time
    assert status_of(url, "api/img?" + urllib.parse.urlencode({"url": "http://insecure.example/x.jpg"})) == 400
    assert status_of(url, "api/img?" + urllib.parse.urlencode({"url": "file:///C:/Windows/win.ini"})) == 400


# ---------------------------------------------------------------- reading
def test_reading_positions_survive_a_damaged_file_and_can_be_marked(own_settings):
    library.PROGRESS_FILE.write_text("[1, 2", encoding="utf-8")
    assert library.get_progress("S") == {} and library.all_progress() == {}
    p = library.set_progress("S", "Chapter 1", 2, 10, read={"Chapter 0": True})
    assert p["read"] == ["Chapter 0"] and p["page"] == 2
    p = library.set_progress("S", "Chapter 1", 9, 10)
    assert p["read"] == ["Chapter 0", "Chapter 1"]
    p = library.set_progress("S", "Chapter 2", None, None, read={"Chapter 0": False})
    assert p["read"] == ["Chapter 1"] and p["page"] == 0
    library.PROGRESS_FILE.write_text(json.dumps({"S": "nonsense", "T": [1]}), encoding="utf-8")
    assert library.get_progress("S") == {} and library.set_progress("S", "c", 1, 5)["chapter"] == "c"


def test_many_saves_at_once_keep_the_reading_file_whole(own_settings):
    errors = []

    def save(i):
        try:
            library.set_progress(f"Series {i % 5}", f"Chapter {i}", i, 100)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
    threads = [threading.Thread(target=save, args=(i,)) for i in range(40)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(library.all_progress()) == 5 and not list(own_settings.glob("*.tmp"))


def test_reader_settings_are_remembered_per_series(own_settings):
    assert library.reader_prefs("A") == library.READER_DEFAULTS
    a = library.set_reader_prefs("A", {"mode": "spread", "zoom": 9999, "fit": "sideways", "speed": "fast", "junk": 1})
    assert a["mode"] == "spread" and a["zoom"] == 400 and a["fit"] == "width" and a["speed"] == 60 and "junk" not in a
    library.set_reader_prefs("B", {"mode": "single", "direction": "ltr"})
    assert library.reader_prefs("A")["mode"] == "spread" and library.reader_prefs("A")["direction"] == "auto"
    assert library.reader_prefs("B")["mode"] == "single"
    assert library.reader_prefs("Never Opened")["mode"] == "single"      # a new series starts like the last one read
    library.READER_FILE.write_text("garbage", encoding="utf-8")
    assert library.reader_prefs("A") == library.READER_DEFAULTS


def test_reader_settings_and_read_marks_over_the_api(app):
    url, lib = app
    d = lib / "Prefs Series"
    for ch in (1, 2):
        (d / f"Chapter {ch}").mkdir(parents=True)
        for n in (1, 2, 10):
            page(d / f"Chapter {ch}" / f"{n}.jpg", n)
    r = call(url, "readlist?" + urllib.parse.urlencode({"folder": d.name}))
    assert r["reader"]["mode"] in ("strip", "single", "spread") and r["title"] == d.name
    pages = call(url, "pages?" + urllib.parse.urlencode({"path": r["chapters"][0]["path"]}))["pages"]
    assert [p.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for p in pages] == ["1.jpg", "2.jpg", "10.jpg"]   # 10 after 2
    v = call(url, "readerprefs", {"folder": d.name, "view": {"mode": "spread", "cover_offset": False}})
    assert v["mode"] == "spread" and v["cover_offset"] is False
    assert call(url, "readlist?" + urllib.parse.urlencode({"folder": d.name}))["reader"]["mode"] == "spread"
    assert call(url, "series?" + urllib.parse.urlencode({"folder": d.name}))["reader"]["mode"] == "spread"
    assert status_of(url, "api/readerprefs", body={"folder": "../x", "view": {}}) == 400
    p = call(url, "progress", {"folder": d.name, "chapter": "Chapter 2", "page": 0, "pages": 3, "read": {"Chapter 1": True}})
    assert p["read"] == ["Chapter 1"]
