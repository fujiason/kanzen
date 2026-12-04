"""The local API, end to end but offline: a fake series is organised and converted with the real KCC."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest
from PIL import Image, ImageDraw

from kanzen import library, server


def call(url, path, body=None, raw=False):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url + "api/" + path, data=data,
                                 headers={"Content-Type": "application/json", server.TOKEN_HEADER: server.TOKEN})
    with urllib.request.urlopen(req, timeout=120) as r:
        b = r.read()
    return b if raw else json.loads(b)


def status_of(url, path, body=None, headers=None, token=True):
    """The HTTP status of one request, sent the way the app's own page would unless told otherwise."""
    h = {server.TOKEN_HEADER: server.TOKEN} if token else {}
    h.update(headers or {})
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    try:
        urllib.request.urlopen(urllib.request.Request(url + path, data=data, headers=h), timeout=10)
        return 200
    except urllib.error.HTTPError as e:
        return e.code


def wait_job(url, jid, timeout=300):
    t = time.time()
    while time.time() - t < timeout:
        j = call(url, f"job?id={jid}")
        if j["status"] not in ("queued", "running"):
            return j
        time.sleep(0.5)
    raise TimeoutError(jid)


def page(path, n):
    im = Image.new("RGB", (800, 1200), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([40, 40, 760, 1160], outline="black", width=8)
    d.text((380, 580), str(n), fill="black")
    im.save(path)


def test_settings_and_schema(app):
    url, lib = app
    s = call(url, "settings")
    assert s["library"] == str(lib) and s["kcc_status"]["ok"] and s["kcc_opts"]["profile"] == "KPW6"
    sch = call(url, "kcc/schema")
    assert sum(len(g["options"]) for g in sch["groups"]) == 47
    s = call(url, "settings", {"kcc_opts": {"gamma": 1.8}})
    assert s["kcc_opts"]["gamma"] == 1.8 and s["kcc_opts"]["profile"] == "KPW6"      # merged, not replaced
    call(url, "settings", {"kcc_opts": {"gamma": 0.0}})


def test_plan_organise_convert_read(app):
    url, lib = app
    sdir = lib / "Test Manga"
    for ch in range(1, 5):                     # chapters as weebcentral names them
        d = sdir / f"# {ch}"
        d.mkdir(parents=True)
        for p in range(1, 4):
            page(d / f"{p:02d}.jpg", ch * 10 + p)
    st = {"source": "local", "id": None, "title": "Test Manga", "authors": "Ann Author & Art Ist",
          "chapters": library.local_chapters(sdir),
          "mapping": [{"volume": 1, "start": 1, "end": 2}, {"volume": 2, "start": 3, "end": 5}]}
    p = call(url, "plan", st)
    v1, v2 = p["volumes"]
    assert v1["downloaded"] == 2 and v1["cbz"] == "Test Manga v01 - Ann Author & Art Ist.cbz" and not v1["cbz_exists"]
    assert v2["suffix"] == " (incomplete)" and v2["missing"] == [5] and v1["thumb"].endswith("01.jpg")

    # a cover for volume 1 becomes its first page
    png = Image.new("RGB", (600, 900), "red")
    png.save(lib / "cover.png")
    req = urllib.request.Request(url + "api/cover/upload?" + urllib.parse.urlencode({"title": "Test Manga", "volume": 1}),
                                 data=(lib / "cover.png").read_bytes(), method="POST",
                                 headers={server.TOKEN_HEADER: server.TOKEN})
    assert json.loads(urllib.request.urlopen(req).read())["ok"]

    j = call(url, "run", {"state": st, "actions": ["organize", "convert"], "volumes": [1, 2], "chapters": []})
    job = wait_job(url, j["job"])
    assert job["status"] == "done", "\n".join(job["lines"])
    assert (sdir / "Volume 1" / "Chapter 1").is_dir() and (sdir / "Volume 2 (incomplete)" / "Chapter 4").is_dir()
    books = library.list_books(sdir)
    assert books == ["Test Manga v01 - Ann Author & Art Ist.cbz", "Test Manga v02 - Ann Author & Art Ist (incomplete).cbz"]
    meta = call(url, "meta?" + urllib.parse.urlencode({"path": str(sdir / books[0])}))
    assert meta["fields"]["Series"] == "Test Manga" and meta["fields"]["Volume"] == "1"
    assert meta["fields"]["Manga"] == "YesAndRightToLeft" and meta["pages"] >= 7      # 6 pages + cover (spreads may add)
    assert meta["fields"]["Title"] == "Volume 1" and not meta["fields"].get("Notes")
    m2 = call(url, "meta?" + urllib.parse.urlencode({"path": str(sdir / books[1])}))["fields"]
    assert m2["Title"] == "Volume 2 (incomplete)" and "Chapter 5" in m2["Notes"]     # says so on the e-reader too

    # running again skips finished volumes
    j = wait_job(url, call(url, "run", {"state": st, "actions": ["convert"], "volumes": [1], "chapters": []})["job"])
    assert any("book already made" in ln for ln in j["lines"]) and j["skipped"] == [1]

    # reader
    p = call(url, "plan", st)
    chap = p["local_paths"]["Chapter 3"]
    pages = call(url, "pages?" + urllib.parse.urlencode({"path": chap}))["pages"]
    assert [x[-6:] for x in pages] == ["01.jpg", "02.jpg", "03.jpg"]
    img = call(url, "file?" + urllib.parse.urlencode({"path": pages[0]}), raw=True)
    assert img[:3] == b"\xff\xd8\xff"

    # library view
    row = next(r for r in call(url, "library") if r["folder"] == "Test Manga")
    assert row["cbz"] == 2 and row["chapters"] == 4 and row["volume_dirs"] == 2 and row["local_cover"]


def test_file_access_is_limited_to_the_library(app):
    url, lib = app
    outside = lib.parent / "secret.jpg"
    outside.write_bytes(b"\xff\xd8\xff secret")
    assert status_of(url, "api/file?" + urllib.parse.urlencode({"path": str(outside)})) == 404
    assert status_of(url, "api/file?" + urllib.parse.urlencode({"path": str(lib / ".." / outside.name)})) == 404
    assert status_of(url, "api/pages?" + urllib.parse.urlencode({"path": str(lib.parent)})) == 404
    assert status_of(url, "api/../../etc/passwd") == 404


def test_convert_files_tool(app, tmp_path):
    url, lib = app
    import zipfile
    cbz = tmp_path / "Some Book.cbz"
    with zipfile.ZipFile(cbz, "w") as z:
        for n in range(1, 4):
            page(tmp_path / f"p{n}.jpg", n)
            z.write(tmp_path / f"p{n}.jpg", f"{n:02d}.jpg")
    out = tmp_path / "out"
    j = wait_job(url, call(url, "convert_files", {"paths": [str(cbz)], "out_dir": str(out),
                                                  "opts": {"format": "EPUB", "profile": "KoLC"}})["job"])
    assert j["status"] == "done", "\n".join(j["lines"])
    assert [f.name for f in out.iterdir()] == ["Some Book.kepub.epub"]
    with pytest.raises(urllib.error.HTTPError):
        call(url, "convert_files", {"paths": [str(tmp_path / "missing.cbz")]})


def test_cancel_a_job(app):
    url, lib = app
    big = lib / "Big"
    for ch in range(1, 3):
        d = big / f"Chapter {ch}"
        d.mkdir(parents=True)
        for p in range(1, 60):
            page(d / f"{p:02d}.jpg", p)
    st = {"source": "local", "title": "Big", "authors": "", "chapters": library.local_chapters(big),
          "mapping": [{"volume": 1, "start": 1, "end": 2}]}
    jid = call(url, "run", {"state": st, "actions": ["organize", "convert"], "volumes": [1], "chapters": []})["job"]
    t = time.time()                            # cancel as soon as the converter has started, not after a guess
    while time.time() - t < 60:
        j = call(url, f"job?id={jid}")
        if any("$ kcc" in ln for ln in j["lines"]) or j["status"] not in ("queued", "running"):
            break
        time.sleep(0.05)
    call(url, "cancel", {"id": jid})
    j = wait_job(url, jid)
    assert j["status"] == "cancelled", "\n".join(j["lines"])
    assert not library.list_books(big) and not (big / ".kcc_tmp").exists(), "\n".join(j["lines"])


# ---------------------------------------------------------------- reading from the library, offline
class NoInternet:
    """Stands in for the app's internet access and records any attempt to use it."""
    def __init__(self):
        self.calls = []

    def open(self, req, timeout=None):
        self.calls.append(getattr(req, "full_url", str(req)))
        raise OSError("offline (test)")


@pytest.fixture
def offline(monkeypatch):
    from kanzen import net
    fake = NoInternet()
    monkeypatch.setattr(net, "_opener", fake)
    return fake


def linked_series(lib, name="Linked Read"):
    d = lib / name
    for ch in (1, 2, 3):
        (d / "Volume 1" / f"Chapter {ch}").mkdir(parents=True)
        for p in (1, 2, 3, 4):
            page(d / "Volume 1" / f"Chapter {ch}" / f"{p:02d}.jpg", p)
    library.save_series_state(d, {"source": "weebcentral", "id": "01TESTSERIES", "url": "https://weebcentral.com/series/x",
                                  "title": name, "authors": "Ann Author",
                                  "chapters": [{"id": f"c{n}", "name": f"Chapter {n}", "number": float(n)} for n in range(1, 6)],
                                  "mapping": [{"volume": 1, "start": 1, "end": 3}, {"volume": 2, "start": 4, "end": 6}],
                                  "mapping_source": "test", "md_id": "md-123"})
    return d


def test_library_series_opens_without_the_internet(app, offline):
    url, lib = app
    d = linked_series(lib)
    s = call(url, "series?" + urllib.parse.urlencode({"folder": d.name}))
    assert s["offline"] and s["source"] == "weebcentral" and s["id"] == "01TESTSERIES"
    assert [c["name"] for c in s["chapters"]] == [f"Chapter {n}" for n in range(1, 6)]   # the saved site list
    assert s["saved"]["mapping"][0] == {"volume": 1, "start": 1, "end": 3} and s["md_id"] == "md-123"
    p = call(url, "plan", {**s, "mapping": s["saved"]["mapping"]})
    assert p["volumes"][0]["downloaded"] == 3
    call(url, "library")
    assert offline.calls == []                                   # nothing was fetched


def test_unlinked_folder_gets_its_volume_map_from_disk(app, offline):
    url, lib = app
    d = lib / "Only Local"
    for v, chs in ((1, (1, 2)), (2, (3, 4, 5))):
        for ch in chs:
            (d / f"Volume {v}" / f"Chapter {ch}").mkdir(parents=True)
    (d / "Chapter 6").mkdir()
    s = call(url, "series?" + urllib.parse.urlencode({"folder": "Only Local"}))
    assert s["source"] == "local" and not s["configured"] and len(s["chapters"]) == 6
    assert s["saved"]["mapping"] == [{"volume": 1, "start": 1.0, "end": 2.0}, {"volume": 2, "start": 3.0, "end": 5.0}]
    assert offline.calls == []


def test_reader_list_and_resume_position(app, offline):
    url, lib = app
    d = linked_series(lib, "Resume Me")
    r = call(url, "readlist?" + urllib.parse.urlencode({"folder": d.name}))
    assert [c["name"] for c in r["chapters"]] == ["Chapter 1", "Chapter 2", "Chapter 3"] and r["progress"] == {}
    pages = call(url, "pages?" + urllib.parse.urlencode({"path": r["chapters"][1]["path"]}))["pages"]
    assert len(pages) == 4
    p = call(url, "progress", {"folder": d.name, "chapter": "Chapter 2", "page": 2, "pages": 4})
    assert p["chapter"] == "Chapter 2" and p["page"] == 2 and p["read"] == []
    p = call(url, "progress", {"folder": d.name, "chapter": "Chapter 2", "page": 3, "pages": 4})   # last page
    assert p["read"] == ["Chapter 2"]
    call(url, "progress", {"folder": d.name, "chapter": "Chapter 3", "page": 1, "pages": 4})
    again = call(url, "readlist?" + urllib.parse.urlencode({"folder": d.name}))["progress"]   # "after a restart"
    assert again["chapter"] == "Chapter 3" and again["page"] == 1 and again["read"] == ["Chapter 2"]
    row = next(x for x in call(url, "library") if x["folder"] == d.name)
    assert row["reading"]["chapter"] == "Chapter 3"
    s = call(url, "series?" + urllib.parse.urlencode({"folder": d.name}))
    assert s["progress"]["page"] == 1
    assert offline.calls == []


def test_reader_and_progress_stay_inside_the_library(app):
    url, lib = app
    assert status_of(url, "api/readlist?" + urllib.parse.urlencode({"folder": ".."})) == 404
    assert status_of(url, "api/readlist?" + urllib.parse.urlencode({"folder": "No Such Series"})) == 404
    with pytest.raises(urllib.error.HTTPError) as e:
        call(url, "progress", {"folder": "../../elsewhere", "chapter": "x", "page": 1, "pages": 2})
    assert e.value.code == 400


def test_series_covers_are_cached(app, monkeypatch):
    url, lib = app
    from kanzen import net
    page(lib / "c.jpg", 1)                       # a picture of its own, whatever ran before
    jpeg = (lib / "c.jpg").read_bytes()
    (lib / "c.jpg").unlink()
    seen = []

    class Opener:
        def open(self, req, timeout=None):
            seen.append(req.full_url)
            import io

            class R(io.BytesIO):
                status = 200
                headers = {}

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def getcode(self):
                    return 200
            return R(jpeg)
    monkeypatch.setattr(net, "_opener", Opener())
    monkeypatch.setattr(net.urllib.request, "build_opener", lambda *a: Opener())     # the one made for checked addresses
    q = urllib.parse.urlencode({"source": "mangadex", "url": "https://uploads.mangadex.org/covers/test/cover.jpg"})
    a = call(url, "img?" + q, raw=True)
    b = call(url, "img?" + q, raw=True)
    assert a == b == jpeg and len(seen) == 1                    # the second time comes from the cache
