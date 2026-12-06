"""Offline tests: naming, volume maps, library organising, covers, KCC options, metadata, settings.

Run:  python -m pytest tests -q        (no internet needed; KCC conversions are in test_kcc.py)
"""
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from kanzen import kcc, library, metadata, sources, volumes


# ------------------------------------------------------------------ chapter names
@pytest.mark.parametrize("raw,want", [
    ("# 1", "Chapter 1"), ("#12", "Chapter 12"), ("Ch. 12", "Chapter 12"), ("Chapter 012.5", "Chapter 12.5"),
    ("Episode 3", "Chapter 3"), ("12", "Chapter 12"), ("Chapter 7", "Chapter 7"),
    ("Prologue", "Prologue"), ("Vol.2 Chapter 12", "Vol.2 Chapter 12"), ("Chapter 5: Title", "Chapter 5: Title"),
])
def test_normalize_chapter_name(raw, want):
    assert sources.normalize_chapter_name(raw) == want


@pytest.mark.parametrize("raw,want", [
    ("Chapter 90.5", 90.5), ("Prologue 3", None), ("Vol.2 Chapter 12", 12.0), ("Extra", None),
    ("Episode 4", 4.0), ("Side Story", None), ("Ch.7", 7.0), ("something 33", 33.0),
])
def test_parse_chapter_number(raw, want):
    assert sources.parse_chapter_number(raw) == want


def test_source_links():
    m, sid = sources.from_url("https://weebcentral.com/series/01J76XYEMXXHG63FKC2DMTNC7B/Blue-Box")
    assert m.KEY == "weebcentral" and sid == "01J76XYEMXXHG63FKC2DMTNC7B"
    m, sid = sources.from_url("https://mangadex.org/title/a1c7c817-4e59-43b7-9365-09675a149a6f/one-piece")
    assert m.KEY == "mangadex"
    m, _ = sources.from_url("https://mangapill.com/manga/2/one-piece")
    assert m.KEY == "mangapill"
    assert sources.from_url("https://example.com/whatever")[0] is None


# ------------------------------------------------------------------ authors
@pytest.mark.parametrize("raw,want", [
    ("SHIRAHAMA Kamome", "Kamome Shirahama"), ("Hoshi Kanata", "Kanata Hoshi"),
    ("Eiichiro Oda Sensei", "Eiichiro Oda Sensei"), ("ONE", "ONE"),
])
def test_western_name(raw, want):
    assert metadata.western_name(raw, family_first=True) == want      # as MangaDex writes them


def test_join_authors_dedupes():
    assert metadata.join_authors(["Kouji Miura", "Kouji Miura", " "]) == "Kouji Miura"
    assert metadata.join_authors(["A", "B"]) == "A & B"


# ------------------------------------------------------------------ volume maps
def chs(*names):
    return [{"name": n, "number": sources.parse_chapter_number(n)} for n in names]


def test_assign_basic_missing_and_trailing():
    chapters = chs("Chapter 1", "Chapter 2", "Chapter 3", "Chapter 5", "Chapter 6", "Chapter 7", "Chapter 8")
    mapping = [{"volume": 1, "start": 1, "end": 3}, {"volume": 2, "start": 4, "end": 6}]
    a, v = volumes.assign(chapters, mapping)
    assert a["Chapter 1"] == 1 and a["Chapter 3"] == 1 and a["Chapter 5"] == 2
    assert v[1]["complete"] and not v[2]["complete"] and v[2]["missing"] == [4]
    assert a["Chapter 7"] == 3 and v[3]["trailing"]          # past the last published volume
    assert library.suffix_for(v[2]) == " (incomplete)" and library.suffix_for(v[1]) == ""


def test_assign_without_trailing_and_specials_and_overrides():
    chapters = chs("Prologue", "Chapter 1", "Chapter 2", "Extra", "Chapter 3", "Chapter 9")
    mapping = [{"volume": 1, "start": 1, "end": 2}, {"volume": 2, "start": 3, "end": 4}]
    a, v = volumes.assign(chapters, mapping, overrides={"Chapter 2": 2}, trailing=False)
    assert a["Prologue"] == 1               # specials follow the next numbered chapter
    assert a["Extra"] == 2
    assert a["Chapter 2"] == 2              # moved by hand
    assert a["Chapter 9"] is None and 3 not in v


def test_fixed_and_coverage():
    m = volumes.fixed(5, 23)
    assert [x["start"] for x in m] == [1, 6, 11, 16, 21] and m[0]["end"] == 5
    assert volumes.coverage(m) >= 23


def test_from_mangadex_aggregate():
    m = volumes.from_mangadex({1: [1, 2, 3], 2: [4, 5]})
    assert m == [{"volume": 1, "start": 1, "end": 3}, {"volume": 2, "start": 4, "end": 5}]


def test_parse_wikitext_li_values_and_numbered_list():
    text = """
{{Graphic novel list
 | VolumeNumber = 1
 | ChapterList =
<ol><li value="1">A</li><li value="2">B</li><li value="3">C</li></ol>
 | Summary = x
}}
{{Graphic novel list
 | VolumeNumber = 2
 | ChapterList =
{{Numbered list|start=4
 | D
 | E
}}
 | Summary = y
}}"""
    vols = volumes.parse_wikitext(text)
    assert vols[1][:2] == (1.0, 3.0)
    assert vols[2][:2] == (4.0, 5.0)


# ------------------------------------------------------------------ naming
SET = {"filename_template": "{title} v{volume2} - {authors}{suffix}", "volume_folder_template": "Volume {volume}{suffix}"}


def test_out_base_and_folder():
    assert library.out_base(SET, "Blue Box", "Kouji Miura", 3) == "Blue Box v03 - Kouji Miura"
    assert library.out_base(SET, "Blue Box", "", 3, " (incomplete)") == "Blue Box v03 (incomplete)"
    assert library.out_base(SET, "Frieren: Beyond", "A & B", 12) == "Frieren - Beyond v12 - A & B"
    assert library.volume_folder(SET, 4, " (incomplete)") == "Volume 4 (incomplete)"


@pytest.mark.parametrize("raw,want", [
    ('What? "Yes" <no>', "What 'Yes' -no-"), ("a/b\\c|d", "a-b-c-d"), ("trailing. ", "trailing"), ("x:y", "x -y"),
])
def test_safe_name(raw, want):
    assert library.safe_name(raw) == want


def test_find_output_matches_every_format(tmp_path):
    for n in ["T v01 - A.cbz", "T v01 - A.kepub.epub", "T v01 - A 2.azw3", "T v01 - A (incomplete).cbz", "T v011 - A.cbz"]:
        (tmp_path / n).write_text("x")
    assert library.find_output(tmp_path, "T v01 - A") == ["T v01 - A 2.azw3", "T v01 - A.cbz", "T v01 - A.kepub.epub"]


# ------------------------------------------------------------------ library: scan + organise
def make_series(root):
    s = root / "S"
    for d in ["Volume 1/# 1", "Volume 1/# 2", "# 3", "Chapter 4", "Prologue", "Chapter 5.part", ".covers"]:
        (s / d).mkdir(parents=True)
        (s / d / "01.jpg").write_bytes(b"\xff\xd8\xff" + b"0" * 20)
    return s


def test_scan_series_normalises_and_skips(tmp_path):
    s = make_series(tmp_path)
    scan = library.scan_series(s)
    assert set(scan) == {"Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4", "Prologue"}
    assert scan["Chapter 1"]["volume_dir"] == "Volume 1" and scan["Chapter 3"]["volume_dir"] is None
    names = [c["name"] for c in library.local_chapters(s)]
    assert names == ["Prologue", "Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4"]      # a prologue is read first


def test_organise_moves_renames_and_is_idempotent(tmp_path):
    s = make_series(tmp_path)
    chapters = library.local_chapters(s)
    a, v = volumes.assign(chapters, [{"volume": 1, "start": 1, "end": 2}, {"volume": 2, "start": 3, "end": 5}])
    library.organise(SET, s, a, v, log=lambda m: None)
    assert (s / "Volume 1" / "Chapter 1").is_dir() and not (s / "Volume 1" / "# 1").exists()
    assert (s / "Volume 2 (incomplete)" / "Chapter 3").is_dir()      # chapter 5 is missing
    assert library.organise(SET, s, a, v, log=lambda m: None) == 0
    # chapter 5 arrives: the folder loses "(incomplete)"
    (s / "Chapter 5").mkdir()
    (s / "Chapter 5" / "01.jpg").write_bytes(b"x")
    a, v = volumes.assign(library.local_chapters(s), [{"volume": 1, "start": 1, "end": 2}, {"volume": 2, "start": 3, "end": 5}])
    library.organise(SET, s, a, v, log=lambda m: None)
    assert (s / "Volume 2" / "Chapter 5").is_dir() and not (s / "Volume 2 (incomplete)").exists()


def test_first_page_natural_order(tmp_path):
    for n in ["10.jpg", "2.jpg", "1.png", "notes.txt"]:
        (tmp_path / n).write_bytes(b"x")
    assert Path(library.first_page(tmp_path)).name == "1.png"


# ------------------------------------------------------------------ covers
PNG = bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) + b"0" * 30


def test_covers(tmp_path):
    with pytest.raises(ValueError):
        library.set_cover(tmp_path, 1, b"<!DOCTYPE html><html>challenge</html>")
    p = library.set_cover(tmp_path, 1, PNG, ".jpg")
    assert p.name == "v01.png"                     # real type wins over the given extension
    vol = tmp_path / "Volume 1"
    (vol / "Chapter 1").mkdir(parents=True)
    (vol / "Chapter 1" / "01.png").write_bytes(PNG)
    assert library.cover_for(tmp_path, 1, log=lambda m: None) == p
    folder, tmp = library.stage_volume(vol, ["Chapter 1"], tmp_path, log=lambda m: None, cover=p)
    assert (folder / library.COVER_DIR / "000.png").exists()      # in the copy the converter gets
    assert not (vol / library.COVER_DIR).exists()                 # never in the library's own folder
    shutil.rmtree(tmp)
    library.remove_cover(tmp_path, 1)
    assert library.cover_for(tmp_path, 1, log=lambda m: None) is None
    assert library.stage_volume(vol, ["Chapter 1"], tmp_path, log=lambda m: None) == (vol, None)


# ------------------------------------------------------------------ series state + settings
def test_series_state_keeps_update_info(tmp_path):
    library.save_series_state(tmp_path, {"title": "X", "latest": {"new": 3}})
    library.save_series_state(tmp_path, {"title": "X", "mapping": []})      # e.g. from a run
    assert library.load_series_state(tmp_path)["latest"] == {"new": 3}


def test_settings_migrate_from_v1(tmp_path, monkeypatch):
    legacy = tmp_path / "old.json"
    legacy.write_text(json.dumps({"library": "L", "kcc": {"profile": "KO", "format": "EPUB", "manga": False,
                                  "borders": "black", "image": "png", "splitter": 2, "extra_args": "--spreadshift"}}))
    monkeypatch.setattr(library, "SETTINGS_FILE", tmp_path / "new.json")
    monkeypatch.setattr(library, "LEGACY_SETTINGS", legacy)
    s = library.load_settings()
    o = s["kcc_opts"]
    assert s["library"] == "L" and o["profile"] == "KO" and o["format"] == "EPUB" and o["righttoleft"] is False
    assert o["black_borders"] and o["forcepng"] and not o["mozjpeg"] and o["splitter"] == 2
    assert s["kcc_extra_args"] == "--spreadshift" and "kcc" not in s
    library.save_settings({**s, "kcc_status": {"x": 1}})
    saved = json.loads((tmp_path / "new.json").read_text())
    assert "kcc_status" not in saved and saved["kcc_opts"]["profile"] == "KO"


# ------------------------------------------------------------------ KCC options
def test_kcc_schema_covers_every_parser_option():
    paths_ = kcc._import()[0].makeParser()
    dests = {a.dest for a in paths_._actions if a.option_strings} - kcc.SKIP
    have = {o["dest"] for g in kcc.schema()["groups"] for o in g["options"]}
    assert dests == have, dests ^ have
    assert kcc.schema()["version"] == "10.1.0"


def test_kcc_choices_and_defaults():
    o = {x["dest"]: x for g in kcc.schema()["groups"] for x in g["options"]}
    assert {"KPW6", "KS", "KoLC", "OTHER"} <= {c["value"] for c in o["profile"]["choices"]}
    assert [c["value"] for c in o["splitter"]["choices"]] == [0, 1, 2]
    assert o["gamma"]["type"] == "float" and o["upscale"]["type"] == "bool"
    assert o["format"]["choices"][0]["value"] == "Auto"


def test_build_args_from_user_preset():
    args = kcc.build_args(kcc.DEFAULT_OPTS, "T v01", "A & B", "--spreadshift")
    assert args[:4] == ["--profile", "KPW6", "--format", "CBZ"]
    for f in ["--manga-style", "--upscale", "--whiteborders", "--mozjpeg"]:
        assert f in args
    assert args[args.index("--splitter") + 1] == "1"
    assert "--cropping" not in args            # 2 is KCC's default, so it's not repeated
    assert args[-3:] == ["--title=T v01", "--author=A & B", "--spreadshift"]
    assert "--unknown" not in kcc.build_args({"bogus": True, "stretch": False})


@pytest.mark.parametrize("opts,ext", [
    ({"format": "CBZ"}, ".cbz"), ({"format": "EPUB", "profile": "KoLC"}, ".kepub.epub"),
    ({"format": "EPUB", "profile": "KoLC", "noKepub": True}, ".epub"), ({"format": "EPUB", "profile": "KPW6"}, ".epub"),
    ({"format": "MOBI"}, ".azw3"), ({"format": "PDF-200MB"}, ".pdf"), ({"format": "Auto", "profile": "KPW6"}, ".azw3"),
    ({"format": "Auto", "profile": "KDX"}, ".cbz"),
])
def test_output_ext(opts, ext):
    assert kcc.output_ext(opts) == ext


# ------------------------------------------------------------------ ComicInfo + archives
def make_cbz(path, with_info=False):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("001.jpg", b"img1")
        z.writestr("002.jpg", b"img2")
        if with_info:
            z.writestr("ComicInfo.xml", "<ComicInfo><Series>Old</Series><Summary>s</Summary></ComicInfo>")


def test_comicinfo_add_and_edit(tmp_path):
    f = tmp_path / "a.cbz"
    make_cbz(f)
    assert kcc.read_comicinfo(f) == {"fields": {}, "pages": 2, "has": False}
    kcc.add_comicinfo(f, {"Series": "Blue & Box", "Volume": "2", "Writer": "K <M>"})
    r = kcc.read_comicinfo(f)
    assert r["fields"] == {"Series": "Blue & Box", "Volume": "2", "Writer": "K <M>"} and r["pages"] == 2
    kcc.write_comicinfo(f, {"Series": "New", "Summary": ""})          # empty fields are dropped
    assert kcc.read_comicinfo(f)["fields"] == {"Series": "New"}
    with zipfile.ZipFile(f) as z:
        assert sorted(z.namelist()) == ["001.jpg", "002.jpg", "ComicInfo.xml"]


def test_add_comicinfo_merges_existing(tmp_path):
    f = tmp_path / "b.cbz"
    make_cbz(f, with_info=True)
    kcc.add_comicinfo(f, {"Volume": "3"})
    assert kcc.read_comicinfo(f)["fields"] == {"Series": "Old", "Summary": "s", "Volume": "3"}


def test_prepare_input_zip_blocks_path_traversal(tmp_path):
    f = tmp_path / "evil.cbz"
    with zipfile.ZipFile(f, "w") as z:
        z.writestr("01.jpg", b"x")
        z.writestr("../../escaped.txt", b"bad")
    out = kcc.prepare_input(f, tmp_path / "work", log=lambda m: None)
    assert (out / "01.jpg").exists()
    assert not (tmp_path / "escaped.txt").exists() and not (tmp_path.parent / "escaped.txt").exists()
    assert kcc.prepare_input(tmp_path, tmp_path / "w2") == tmp_path            # folders pass through


def test_update_check_finds_a_newer_build(tmp_path, monkeypatch):
    from kanzen import updater
    dist = tmp_path / "dist"
    src, inst = dist / "Kanzen", tmp_path / "installed"
    for d, b in ((src, "20261204120000"), (inst, "20261203120000")):
        d.mkdir(parents=True)
        (d / "Kanzen.exe").write_bytes(b"")
        (d / "build.json").write_text(json.dumps({"version": "2.0.0", "build": b, "dist": str(dist)}))
    monkeypatch.setattr(updater.paths, "SYSTEM", "Windows")       # updating from a build folder is the Windows app's
    monkeypatch.setattr(updater, "EXE_DIR", inst)
    r = updater.check()
    assert r["enabled"] and r["available"]["build"] == "20261204120000"
    (src / "build.json").write_text(json.dumps({"version": "2.0.0", "build": "20261203120000", "dist": str(dist)}))
    assert updater.check()["available"] is None          # same build: nothing to do
    monkeypatch.setattr(updater, "EXE_DIR", src)
    assert not updater.check()["enabled"]                 # the build folder itself never updates
    monkeypatch.setattr(updater, "EXE_DIR", None)
    assert not updater.check()["enabled"]                 # running from source
