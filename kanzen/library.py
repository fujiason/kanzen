"""Settings, local library scanning, downloading, volume organising and file naming."""
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import sources
from .net import fetch, public_https

from . import paths

SETTINGS_FILE = paths.DATA_DIR / "settings.json"
LEGACY_SETTINGS = paths.APP_DIR / "settings.json"     # where version 1 kept them
SERIES_FILE = "series.json"
_LOCK = threading.RLock()        # settings.json, reading.json and reader.json are shared by every request


def _retry(fn, tries=10, wait=0.05):
    """Windows refuses to open or replace a file that something else has open at that moment (a virus
    scanner, a sync program, a second copy of the app). It passes in milliseconds, so try again."""
    for attempt in range(tries):
        try:
            return fn()
        except PermissionError:
            if attempt + 1 == tries:
                raise
            time.sleep(wait)


def _read_text(path):
    return _retry(lambda: Path(path).read_text(encoding="utf-8"))


def _write_json(path, data, indent=2):
    """Write through a temporary file of its own, fully on disk before it takes the real name: a crash or a
    second writer never leaves half a file."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(data, indent=indent))
            f.flush()
            os.fsync(f.fileno())
        _retry(lambda: os.replace(tmp, path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _set_aside(path):
    """A file that can't be understood is kept beside itself as name.bad.json (.bad2, .bad3 ...), so the
    next save starts a fresh file instead of writing over whatever was in it."""
    path = Path(path)
    bad, n = path.with_name(f"{path.stem}.bad{path.suffix}"), 1
    while bad.exists():
        n += 1
        bad = path.with_name(f"{path.stem}.bad{n}{path.suffix}")
    try:
        _retry(lambda: os.replace(path, bad))
        return bad
    except OSError:
        return None


def hakuneko_dir():
    """HakuNeko's download folder, so an existing library is picked up automatically."""
    if paths.SYSTEM == "Windows":
        base = Path(os.environ.get("APPDATA", ""))
    elif paths.SYSTEM == "Darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path.home() / ".config"
    try:
        v = json.loads((base / "hakuneko-desktop" / "hakuneko.settings").read_text(encoding="utf-8"))["baseDirectory"]
        v = v["value"] if isinstance(v, dict) else v
        return v if isinstance(v, str) and v.strip() else None
    except Exception:
        return None


def default_library():
    return str(Path.home() / "Documents" / "Mangas")


def default_settings():
    from . import kcc
    lib = hakuneko_dir() or default_library()
    return {
        "library": lib,
        "kcc_path": "",                 # optional external kcc_c2e executable
        "kcc_opts": dict(kcc.DEFAULT_OPTS),
        "kcc_extra_args": "",
        "filename_template": "{title} v{volume2} - {authors}{suffix}",
        "volume_folder_template": "Volume {volume}{suffix}",
        "chapter_folder_template": "{chapter}",
        "swap_name_order": True,
        "per_volume_default": 5,
        "include_trailing": True,
        "download_threads": 4,
        "request_delay": 0.0,           # seconds between chapters (be gentle with sites)
        "proxy": "",
        "default_source": "weebcentral",
        "sites": [],                    # the download sites switched on: none until the person picks them
        "seen_version": "",             # the version whose "What's new" was last shown ("" on a new install)
        "delete_volume_folder_after_convert": False,
        "write_comicinfo": True,
        "advanced": False,
        "theme": "auto",
        "updates": "stable",            # where a build from GitHub looks for newer versions: stable, nightly or off
        "onboarded": True,              # False only while the first-run setup hasn't been finished or skipped
        "library_set": False,           # True once a manga folder was chosen (in the setup or in Settings)
    }


def settings_exist():
    return SETTINGS_FILE.exists() or LEGACY_SETTINGS.exists()


def first_run():
    """Show the setup? Only when nothing was ever saved, or a setup was started and not finished.
    Anyone who already has settings is never sent through it."""
    if not settings_exist():
        return True
    return load_settings().get("onboarded") is False


def library_confirmed(s=None):
    """Has the person said which folder is their library? Until then the folder in the settings is only a
    suggestion (HakuNeko's, or one in Documents) and the app doesn't read what is in it."""
    if not settings_exist():
        return False
    s = s or load_settings()
    return s.get("onboarded") is not False or bool(s.get("library_set"))


def _num(v, default, lo, hi, kind=int):
    try:
        v = kind(v)
    except (TypeError, ValueError):
        return default
    if v != v:                          # NaN
        return default
    return max(lo, min(hi, v))


def _bool(v, default):
    """True/False from whatever a form or a hand-edited file holds: the text "false" is not True."""
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        t = v.strip().lower()
        if t in ("true", "1", "yes", "on"):
            return True
        if t in ("false", "0", "no", "off", ""):
            return False
        return default
    return default if v is None else bool(v)


def clean_settings(s):
    """Settings arrive from a form, and a hand-edited file can hold anything: force sane types and ranges.
    (An empty 'chapters per volume' used to become 0, which made the fixed volume map loop for ever.)"""
    d = default_settings()
    out = dict(s)
    for k in ("library", "kcc_path", "kcc_extra_args", "filename_template", "volume_folder_template",
              "chapter_folder_template", "proxy", "default_source", "theme", "seen_version"):
        out[k] = str(out.get(k) if out.get(k) is not None else "").strip()
    out["library"] = out["library"].strip('"') or d["library"]
    for k in ("filename_template", "volume_folder_template", "chapter_folder_template"):
        out[k] = out[k] or d[k]
    if out["theme"] not in ("auto", "dark", "light"):
        out["theme"] = "auto"
    out["updates"] = str(out.get("updates") or "stable").strip().lower()
    if out["updates"] not in ("stable", "nightly", "off"):
        out["updates"] = "stable"
    sites = out.get("sites")
    sites = sites if isinstance(sites, (list, tuple)) else []
    out["sites"] = [k for k in sources.SOURCES if k in sites]       # known sites only, in the app's order
    if out["default_source"] not in out["sites"]:
        out["default_source"] = out["sites"][0] if out["sites"] else sources.DEFAULT
    out["per_volume_default"] = _num(out.get("per_volume_default"), d["per_volume_default"], 1, 500)
    out["download_threads"] = _num(out.get("download_threads"), d["download_threads"], 1, 16)
    out["request_delay"] = _num(out.get("request_delay"), 0.0, 0.0, 120.0, float)
    for k in ("swap_name_order", "include_trailing", "delete_volume_folder_after_convert", "write_comicinfo",
              "advanced", "onboarded", "library_set"):
        out[k] = _bool(out.get(k), d[k])
    if not isinstance(out.get("kcc_opts"), dict):
        out["kcc_opts"] = d["kcc_opts"]
    return out


def load_settings():
    """The saved settings over the defaults. A file that is there but can't be opened right now raises
    (after a few tries): answering with the defaults would point the app at the wrong library, and the
    next save would write them over the real settings."""
    s = default_settings()
    with _LOCK:                          # never read while another request is half way through a save
        f = SETTINGS_FILE if SETTINGS_FILE.exists() else LEGACY_SETTINGS
        try:
            text = _read_text(f)
        except FileNotFoundError:
            text = None
        if text is not None:
            try:
                saved = json.loads(text)
                if not isinstance(saved, dict):
                    raise ValueError("not a settings file")
                if "kcc_opts" not in saved and isinstance(saved.get("kcc"), dict):
                    from . import kcc
                    saved["kcc_opts"] = kcc.legacy_to_opts(saved["kcc"])
                    saved["kcc_extra_args"] = saved["kcc"].get("extra_args", "")
                saved.pop("kcc", None)
                if "sites" not in saved:     # saved before sites could be switched off: keep them all on
                    saved["sites"] = list(sources.SOURCES)
                saved.setdefault("seen_version", "0")   # saved by an older version: show what's new since
                s.update(saved)
            except (ValueError, TypeError, AttributeError):   # not JSON, or not settings: keep a copy of it
                try:
                    if f == SETTINGS_FILE:
                        shutil.copy2(f, f.with_name("settings.unreadable.json"))
                except OSError:
                    pass
    return clean_settings(s)


def save_settings(s):
    s = clean_settings({k: v for k, v in s.items() if k not in ("kcc_status", "kcc")})
    with _LOCK:
        _write_json(SETTINGS_FILE, s)


def update_settings(patch):
    """Read, change and save in one step, so two quick changes from the page can't undo each other."""
    with _LOCK:
        s = load_settings()
        patch = dict(patch)
        if isinstance(patch.get("kcc_opts"), dict):
            patch["kcc_opts"] = {**s.get("kcc_opts", {}), **patch["kcc_opts"]}
        else:
            patch.pop("kcc_opts", None)
        s.update(patch)
        save_settings(s)
        return load_settings()


# ------------------------------------------------------------------ naming
_RESERVED = re.compile(r"^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$", re.I)


# Names are kept whole, so the folders and books of a library made by any earlier version are found again.
# Windows stops at 260 characters for a whole path (unless long paths are switched on), so a name is
# shortened only where the path it ends up in would pass PATH_MAX, and only as far as needed.
PATH_MAX = 250
NAME_MAX = 240                  # one folder or file name can't be longer than 255 on any disk
_WHOLE = 10 ** 6                # "no limit", for a name that is shortened with a tag of its own afterwards
_CHAPTER_ROOM = 42              # under a series folder: "\Volume 123 (incomplete)\" + chapter + "\0001.jpeg.tmp"
_SERIES_ROOM = 100              # under the library: the series folder, then a chapter or a book inside it
_BOOK_ROOM = 16                 # after a book's name: " 12.kepub.epub"
_OLD_NAME, _OLD_TITLE, _OLD_AUTHORS, _OLD_BOOK = 80, 60, 36, 120    # caps an unreleased build used: still looked for


_NOT_TEXT = re.compile("[\ud800-\udfff]")       # half of a character pair, from a broken page: can't be in a name


def _cut(s, limit):
    """At most `limit` characters as Windows counts them (UTF-16 units), not ending in a dot or a space."""
    s = _NOT_TEXT.sub("", s)[:limit]
    while len(s.encode("utf-16-le")) // 2 > limit:
        s = s[:-1]
    return s.rstrip(". ")


def _shorter(name, limit):
    """`name` in at most `limit` characters. A cut name ends in a short tag made from the whole name, so two
    long names that start the same stay two names."""
    if len(name) <= limit:
        return name
    tag = " ~" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:4]
    return _cut(name, max(1, limit - len(tag))) + tag


def chapter_folder(sdir, name):
    """The folder name a chapter gets under series folder `sdir`: its name, shortened only if its pages
    would otherwise sit at a path Windows can't open."""
    return _shorter(safe_name(name, _WHOLE), min(NAME_MAX, max(16, PATH_MAX - len(str(sdir)) - _CHAPTER_ROOM)))


def chapter_names(sdir, name):
    """Every folder name this chapter may have on disk: as the site wrote it, made safe, shortened for this
    series folder, and as an unreleased build shortened it."""
    safe = safe_name(name)
    name = str(name)
    # as the site wrote it only when that is one plain folder name: no separators, no drive or stream
    # colon, no "..", so a lookup can never leave the series folder
    raw = name if not re.search(r'[\\/:\ud800-\udfff]', name) and ".." not in name and name.strip(". ") else ""
    names = [raw, safe, _cut(safe, _OLD_NAME)] + ([chapter_folder(sdir, name)] if sdir else [])
    return [n for n in dict.fromkeys(names) if n]


def on_disk(local, sdir, name):
    """The key of chapter `name` in `local` (folder names, from scan_series), or None if it isn't there."""
    return next((n for n in chapter_names(sdir, name) if n in local), None)


def safe_name(s, limit=NAME_MAX):
    """A name that is valid as a Windows folder or file name."""
    s = str(s).replace(":", " -").replace("?", "").replace("*", "").replace('"', "'")
    s = re.sub(r'[<>|/\\]', "-", s)
    s = re.sub(r"[\x00-\x1f\x7f]", " ", s)           # control characters (tabs, line breaks) aren't allowed
    s = re.sub(r"[\ud800-\udfff]", "", s)            # half of a character pair, from a broken page: not text at all
    s = re.sub(r"\s+", " ", s).strip().rstrip(". ")
    s = _shorter(s, limit) if limit >= NAME_MAX else _cut(s, limit)
    if _RESERVED.match(s):                           # CON, NUL, COM1... are devices, not names
        s = "_" + s
    return s


_FIELD = re.compile(r"\{(\w+)\}")


def fill_template(template, values):
    """'{title} v{volume2}' with the known placeholders filled in. An unknown placeholder is left as it is
    (str.format would raise, and one typo in Settings would break every series page)."""
    return _FIELD.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), template)


def suffix_for(vol):
    if vol.get("trailing") or not vol.get("complete", True):
        return " (incomplete)"
    return ""


def out_base(settings, title, authors, volume, suffix="", sdir=None):
    """Output file name without extension, e.g. 'Blue Box v03 - Kouji Miura'.

    The name is the whole title and author list. With the series folder `sdir` given: a book that is already
    there under that name (or under the shorter name an unreleased build gave it) keeps its name, and a
    name whose path Windows couldn't open is shortened, authors first, then the title, so the volume
    number and "(incomplete)" survive."""
    t = settings.get("filename_template") or "{title} v{volume2} - {authors}{suffix}"
    volume = int(volume)
    title, authors = _NOT_TEXT.sub("", str(title)), _NOT_TEXT.sub("", str(authors or ""))

    def build(ti, au, limit=NAME_MAX):
        name = fill_template(t, {"title": ti, "authors": au, "volume": volume, "volume2": f"{volume:02d}",
                                 "volume3": f"{volume:03d}", "suffix": suffix})
        name = re.sub(r"\s+-\s*(?=\s*(\(|$))", " ", name) if not authors else name  # drop dangling ' - '
        return safe_name(name, limit) or f"Volume {volume}"
    full = build(title, authors)
    if sdir is None:
        return full
    old = build(_cut(title, _OLD_TITLE), _cut(authors, _OLD_AUTHORS), _OLD_BOOK)
    for known in dict.fromkeys([full, old]):
        if find_output(sdir, known):
            return known
    room = max(24, PATH_MAX - len(str(sdir)) - 1 - _BOOK_ROOM)
    if len(full) <= room:
        return full
    au = _cut(authors, _OLD_AUTHORS)
    name = build(title, au)
    if len(name) > room:
        rest = len(build("", au, _WHOLE))                       # everything in the name that isn't the title
        name = build(_cut(title, max(8, room - rest)), au)
    return name


def find_output(sdir, base):
    """Files already converted for this base name, whatever the format ('x.cbz', 'x.kepub.epub', 'x 1.azw3')."""
    p = Path(sdir)
    if not p.is_dir():
        return []
    pat = re.compile(re.escape(base) + r"( \d+)?\.(cbz|epub|kepub\.epub|kfx\.epub|azw3|mobi|pdf)$", re.I)
    return sorted(f.name for f in p.iterdir() if f.is_file() and pat.match(f.name))


def volume_folder(settings, volume, suffix=""):
    t = settings.get("volume_folder_template") or "Volume {volume}{suffix}"
    volume = int(volume)
    name = safe_name(fill_template(t, {"volume": volume, "volume2": f"{volume:02d}", "volume3": f"{volume:03d}",
                                       "suffix": suffix}))
    # the app finds volume folders by their "Volume N" name, so a template that loses it falls back
    return name if _VOL_RE.match(name) else safe_name(f"Volume {volume}{suffix}")


# ------------------------------------------------------------------ covers
# Covers you upload (or fetch from MangaDex) are kept in <series>/.covers/vNN.<ext> and put, as "000 Cover/",
# into the copy of the volume folder that KCC gets, so they become the first page (see stage_volume).
COVER_DIR = "000 Cover"
IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")


def cover_path(sdir, volume):
    for ext in IMG_EXT:
        p = Path(sdir) / ".covers" / f"v{int(volume):02d}{ext}"
        if p.exists():
            return p
    return None


def is_image_file(path):
    """True if the file starts like a picture (reads a few bytes, not the whole file)."""
    try:
        with open(path, "rb") as f:
            return bool(image_ext(f.read(16)))
    except OSError:
        return False


def image_ext(data):
    """Real image type from the file's first bytes, or None (e.g. an HTML error page)."""
    if data[:3] == bytes([0xFF, 0xD8, 0xFF]):
        return ".jpg"
    if data[:8] == bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]):
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:4] == b"GIF8":
        return ".gif"
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return ".avif"
    return None


def set_cover(sdir, volume, data, ext=None):
    ext = image_ext(data)
    if not ext:
        raise ValueError("that file isn't a JPEG, PNG or WebP image")
    remove_cover(sdir, volume)
    d = Path(sdir) / ".covers"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"v{int(volume):02d}{ext}"
    p.write_bytes(data)
    return p


def remove_cover(sdir, volume):
    while True:
        p = cover_path(sdir, volume)
        if not p:
            return
        p.unlink()


def cover_for(sdir, volume, log=print):
    """The custom cover picture to put first in volume `volume`'s book, or None. It is added to the copy
    of the volume that the converter gets (see stage_volume), never inside the library's own folder."""
    p = cover_path(sdir, volume)
    if p and not is_image_file(p):
        log(f"cover: {p.name} isn't a picture, so it was skipped. Replace it on the series page.")
        return None
    return p


# ------------------------------------------------------------------ local scan
_VOL_RE = re.compile(r"^Volume\s+(\d+)", re.I)


def library_folder(settings):
    """The library folder. One that is only missing its last part is made. One whose parent isn't there either
    (a drive that isn't connected, a folder that was moved or renamed) is an error: making it again somewhere
    that happens to be writable would quietly start a second, empty library."""
    raw = str(settings.get("library") or "").strip()
    if not raw:
        raise RuntimeError("No manga folder is chosen yet. Choose one in Settings.")
    lib = Path(raw)
    try:
        if lib.is_dir():
            return lib
        if lib.parent != lib and lib.parent.is_dir():
            lib.mkdir(exist_ok=True)
            return lib
    except OSError:
        pass
    raise RuntimeError(f"Your manga folder can't be found: {lib}. If it is on a drive that isn't connected, "
                       "connect it and try again. Otherwise choose the folder again in Settings.")


def series_dir(settings, title):
    """The folder of a series: the one that is already there under its whole name (or under the shorter name
    an unreleased build gave it), else its name, shortened only if the library's own path is so long that
    chapters and books inside wouldn't fit in a Windows path."""
    lib = Path(settings["library"])
    safe = safe_name(title)
    fitted = _shorter(safe_name(title, _WHOLE), min(NAME_MAX, max(20, PATH_MAX - len(str(lib)) - 1 - _SERIES_ROOM)))
    for name in dict.fromkeys([safe, _cut(safe, _OLD_NAME), fitted]):
        try:
            if name and (lib / name).is_dir():
                return lib / name
        except OSError:
            pass
    return lib / fitted


def volume_dir_number(d):
    """The volume number of folder `d` if it is a volume folder ("Volume 3", "Volume 03 (incomplete)",
    "Volume 01 - Title"), else None. By its name alone, whatever is inside: a volume someone ripped as
    "Volume 01/001.jpg" (pages, no chapter folders) is still that volume, never a chapter to file away."""
    m = _VOL_RE.match(Path(d).name)
    return int(m.group(1)) if m else None


def _natural(names):
    """Names in the order the converter reads folders (natsort's, as the file manager shows them)."""
    try:
        from natsort import os_sorted
        return os_sorted(names)
    except Exception:  # noqa: BLE001  (not installed in some dev setup: close enough)
        return sorted(names, key=lambda s: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)])


def is_rip(d):
    """Is folder `d` a whole volume kept as pages ("Volume 01/001.jpg"): page images straight inside and
    no chapter folders? Such a folder is the user's own and is never added to, renamed or removed."""
    pages = False
    if not Path(d).is_dir():
        return False
    try:
        for c in Path(d).iterdir():
            if c.is_dir():
                if not c.name.endswith(".part") and c.name != COVER_DIR:
                    return False
            elif not pages and PAGE_RE.search(c.name):
                pages = True
    except OSError:
        return True         # there, but it can't be read: taken for the user's own, so nothing deletes or fills it
    return pages


_XML_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")    # what XML 1.0 can't hold


INFO_MAX, FIELD_MAX = 1_000_000, 4000       # a volume folder's own ComicInfo.xml: the file, and one field of it


def _own_info(own, log=print):
    """What a volume folder's own ComicInfo.xml says: ([(field, text)], [(page, bookmark)]). Nothing when
    there is none; nothing, and a line in the log, when it is too large to be one or can't be read.
    Whatever is wrong with the file (not XML, an encoding nobody knows), it only costs the book those
    details: nothing here is allowed to stop the job."""
    import xml.etree.ElementTree as ET
    why, data = "", b""
    try:
        with open(own, "rb") as f:              # opened once: the size and the bytes are of the same file
            size = os.fstat(f.fileno()).st_size
            if size <= INFO_MAX:
                data = f.read(INFO_MAX + 1)
        if max(size, len(data)) > INFO_MAX:
            why = f"it is {max(size, len(data)) // 1000:,} KB, more than such a file ever holds"
    except FileNotFoundError:
        return [], []
    except OSError as e:
        why = str(e) or type(e).__name__
    fields, marks = [], {}
    if not why:
        try:
            for child in ET.fromstring(data):
                tag = child.tag.split("}")[-1]  # written back without a namespace: the converter reads plain names
                if tag == "Pages":
                    for p in child:
                        try:
                            label = _XML_BAD.sub("", p.get("Bookmark") or "").strip()[:FIELD_MAX]
                            if label:           # one per picture, the first: a table of contents has one line for it
                                marks.setdefault(int(p.get("Image")), label)
                        except (TypeError, ValueError):
                            pass
                    continue
                text = _XML_BAD.sub("", child.text or "").strip()[:FIELD_MAX]
                if text:                        # never an empty one: the converter can't read those
                    fields.append((tag, text))
        except Exception as e:                  # noqa: BLE001  not XML, an unknown encoding, anything else
            fields, marks, why = [], {}, str(e) or type(e).__name__
    if why:
        log(f"the folder's ComicInfo.xml couldn't be read ({why[:200]}); only the book's own details were written")
    return fields, list(marks.items())


def _staged_info(dest, title, marks, fields=()):
    """Write the ComicInfo.xml of a staged volume: the `fields` of the volume folder's own one (its Writer,
    Summary and so on), <Title> set to the book's title, and one bookmark per entry of `marks`. The title
    matters: with the converter's "Title from ComicInfo.xml" option set to always, a file without a <Title>
    gives the book an empty title."""
    import xml.etree.ElementTree as ET
    clean = lambda s: _XML_BAD.sub("", str(s))  # noqa: E731
    root = ET.Element("ComicInfo")
    for tag, text in fields:
        if tag != "Title" or not title:
            ET.SubElement(root, tag).text = text
    if title:
        ET.SubElement(root, "Title").text = clean(title)
    if marks:
        pages = ET.SubElement(root, "Pages")
        for i, label in marks:
            ET.SubElement(pages, "Page", {"Image": str(i), "Bookmark": clean(label)})
    if len(root):
        Path(dest).write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))


def stage_volume(vol_dir, names, sdir=None, log=print, cover=None, title=None):
    """The folder to hand to the converter for volume folder `vol_dir`, whose chapters are `names` in
    reading order, with picture `cover` (or none) as its first page.
    -> (folder, temp folder to remove afterwards or None).

    The converter reads chapter folders in name order, which puts "Prologue 15" after "Chapter 6" and a
    side story wherever its name falls, and it reads pages lying straight in the folder before any folder.
    So when the name order isn't the reading order, or a cover has to go first, or the folder has a
    ComicInfo.xml of its own, the volume is laid out again in a temp folder made of hard links to the
    pages (copies where links can't be made):
      * nothing to reorder: the chapter folders under their own names (loose pages where they lie), with
        "000 Cover" beside them if there is a cover;
      * otherwise "0000 000 Cover", "0001 <chapter>", "0002 <chapter>" ..., a folder of loose pages
        as one of them under the volume folder's name.
    A ComicInfo.xml goes with it (see _staged_info): the folder's own fields, the book's `title` (so the
    title is the same whether or not the volume has a cover), and a bookmark per chapter, so the table of
    contents of an EPUB, MOBI or KFX has the plain chapter names. A folder of pages keeps the bookmarks
    of its own ComicInfo.xml, moved along by the cover. Two limits, both the converter's: a CBZ has no
    table of contents and keeps the numbered folder names (readers order a CBZ by name, so they can't be
    dropped), and a volume so large that the converter splits it into several books ignores bookmarks,
    so those parts list the numbered names too.
    Nothing in the library is renamed, added or removed; a "000 Cover" folder an earlier version left
    inside a volume folder is passed over."""
    vol_dir = Path(vol_dir)
    cover = Path(cover) if cover else None
    try:
        kids = list(vol_dir.iterdir())
    except OSError:
        return vol_dir, None
    dirs = [d.name for d in kids if d.is_dir() and not d.name.endswith(".part") and d.name != COVER_DIR]
    loose = _natural([f.name for f in kids if f.is_file() and PAGE_RE.search(f.name)])
    old_cover = any(d.is_dir() and d.name == COVER_DIR for d in kids)
    info = next((f for f in kids if f.is_file() and f.name.lower() == "comicinfo.xml"), None)  # any case: the converter's rule
    has_info = info is not None
    by_key, label_of = {}, {}
    for d in dirs:
        by_key.setdefault(sources.normalize_chapter_name(d), d)
    wanted = []
    for name in names:
        d = next((by_key[n] for n in chapter_names(sdir, name) if n in by_key), None)
        if d and d not in wanted:
            wanted.append(d)
            label_of[d] = str(name)
    wanted += [d for d in _natural(dirs) if d not in wanted]
    reorder = wanted != _natural(dirs)
    if not reorder and not cover and not old_cover and not has_info:
        return vol_dir, None                    # as it lies: name order is reading order, nothing to add
    nest = bool(loose) and bool(cover or reorder)       # loose pages get a folder only when something must precede them
    numbered = reorder or nest
    root = Path(tempfile.mkdtemp(prefix="kanzen-in-"))
    stage = root / vol_dir.name
    try:
        stage.mkdir()
        fields, own_marks = _own_info(info, log) if has_info else ([], [])

        def put(src, dest):
            try:
                os.link(src, dest)
            except OSError:
                shutil.copy2(src, dest)
        parts = []                              # (folder in the copy, its title or None, pages in it)
        if cover:
            parts.append((COVER_DIR, None, 1))
        if loose:
            parts.append((vol_dir.name, vol_dir.name, None))
        parts += [(d, label_of.get(d, d), None) for d in wanted]
        marks, at = [], 0
        for i, (d, label, n) in enumerate(parts):
            out = stage / (f"{i:04d} {d}" if numbered else d)
            if d == COVER_DIR and label is None:
                out.mkdir()
                shutil.copy2(cover, out / ("000" + cover.suffix))
            elif loose and d == vol_dir.name and i == (1 if cover else 0):
                if nest:
                    out.mkdir()
                for f in loose:
                    put(vol_dir / f, (out if nest else stage) / f)
                n = len(loose)
                if not dirs:
                    # a folder of pages: its own bookmarks, moved along by what now comes before them;
                    # without any, one for the volume when it sits in a folder of its own
                    theirs = [(at + p, t) for p, t in own_marks if 0 <= p < n]
                    marks += theirs or ([(at, label)] if nest else [])
                    label = None
            else:
                n = 0
                for dp, dn, fn in os.walk(vol_dir / d):
                    dn.sort()
                    sub = out / os.path.relpath(dp, vol_dir / d)
                    sub.mkdir(parents=True, exist_ok=True)
                    for f in fn:
                        put(os.path.join(dp, f), sub / f)
                        n += bool(PAGE_RE.search(f))
            if label is not None and n:
                marks.append((at, label))
            at += n
        _staged_info(stage / "ComicInfo.xml", title, marks, fields)
    except (OSError, ValueError, MemoryError) as e:     # a path too long, a full disk, a name that can't be
        #                                                 written: convert the folder as it is
        shutil.rmtree(root, ignore_errors=True)
        log(f"couldn't lay the volume out for the book ({str(e) or type(e).__name__}); converting the folder as it is"
            + (", without its cover" if cover else ""))
        return vol_dir, None
    except BaseException:                               # anything else, a stopped job too: no temp folder left behind
        shutil.rmtree(root, ignore_errors=True)
        raise
    if cover:
        log(f"cover: {cover.name} added as the first page")
    if reorder:
        log(f"chapters put in reading order for the book ({len(wanted)} folders)")
    return stage, root


def series_title(settings, sdir, saved_title):
    """The title to work under for the series in folder `sdir`: the saved one while it still leads to this
    folder. A folder renamed by hand no longer matches it, and a Get under the old title would start a second
    folder and download everything again, so then the folder's own name is the title."""
    t = str(saved_title or "").strip()
    try:
        if t and series_dir(settings, t) == Path(sdir):
            return t
    except OSError:
        pass
    return Path(sdir).name


def scan_series(path):
    """-> {chapter_name: {"path", "volume_dir", "pages"}} for chapter folders at depth 1 and 2."""
    path = Path(path)
    out = {}
    if not path.is_dir():
        return out
    for d in path.iterdir():
        if not d.is_dir() or d.name.endswith(".part") or d.name.startswith("."):
            continue
        if volume_dir_number(d) is not None:
            for c in d.iterdir():
                if c.is_dir() and not c.name.endswith(".part") and c.name != COVER_DIR:
                    out.setdefault(sources.normalize_chapter_name(c.name), {"path": str(c), "volume_dir": d.name})
            if is_rip(d):
                # a whole volume as one folder of pages: it is that volume's content, listed under its own
                # name, and stays where and as it is (see "flat" in organise and in server.plan)
                out.setdefault(d.name, {"path": str(d), "volume_dir": d.name, "flat": True})
        else:
            out.setdefault(sources.normalize_chapter_name(d.name), {"path": str(d), "volume_dir": None})
    return out


PAGE_RE = re.compile(r"\.(jpe?g|png|webp|gif|avif)$", re.I)


def first_page(chapter_dir):
    """The first image of a chapter folder (used as a thumbnail)."""
    try:
        imgs = chapter_pages(chapter_dir)
    except OSError:
        return None
    return imgs[0] if imgs else None


def chapter_pages(chapter_dir):
    """The page files of one chapter folder, in reading order (1, 2, 10: not 1, 10, 2)."""
    files = [f for f in Path(chapter_dir).iterdir() if f.is_file() and PAGE_RE.search(f.name)]
    files.sort(key=lambda f: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", f.name)])
    return [str(f) for f in files]


def image_size(path):
    """(width, height) of a JPEG, PNG, GIF or WebP read from its header, or None. No image library needed."""
    import struct
    try:
        with open(path, "rb") as f:
            head = f.read(32)
            if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
                return tuple(struct.unpack(">II", head[16:24]))
            if head[:6] in (b"GIF87a", b"GIF89a"):
                return tuple(struct.unpack("<HH", head[6:10]))
            if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
                kind = head[12:16]
                if kind == b"VP8X":
                    return (int.from_bytes(head[24:27], "little") + 1, int.from_bytes(head[27:30], "little") + 1)
                if kind == b"VP8L":
                    bits = int.from_bytes(head[21:25], "little")
                    return ((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
                if kind == b"VP8 ":
                    w, h = struct.unpack("<HH", head[26:30])
                    return (w & 0x3FFF, h & 0x3FFF)
                return None
            if head[:2] != b"\xff\xd8":
                return None
            f.seek(2)
            for _ in range(200):                 # JPEG: walk the segments to the frame header
                c = f.read(1)
                while c and c != b"\xff":
                    c = f.read(1)
                while c == b"\xff":
                    c = f.read(1)
                if not c:
                    return None
                m = c[0]
                if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">HH", f.read(7)[3:7])
                    return (w, h)
                if m == 0x01 or 0xD0 <= m <= 0xD8:
                    continue
                n = f.read(2)
                if len(n) < 2:
                    return None
                f.seek(struct.unpack(">H", n)[0] - 2, 1)
    except (OSError, struct.error, IndexError):
        pass
    return None


def left_out(chaps):
    """The folders of pages in `chaps` (from scan_series) that can't be taken as one whole volume: two of
    them have the same volume number, or the volume has chapter folders as well. They are in no book (the
    plan says the same from the volume list, see server.plan), so the Library doesn't count or show them."""
    claims = [volume_dir_number(c["path"]) for c in chaps.values() if c.get("flat")]
    held = {volume_dir_number(c["volume_dir"]) for c in chaps.values() if c["volume_dir"] and not c.get("flat")}
    return {n for n, c in chaps.items() if c.get("flat") and (
        claims.count(volume_dir_number(c["path"])) > 1 or volume_dir_number(c["path"]) in held)}


def local_chapters(path):
    """Chapters on disk as [{name, number}] sorted in reading order."""
    items = []
    for name, c in scan_series(path).items():
        n = volume_dir_number(c["path"]) if c.get("flat") else sources.parse_chapter_number(name)
        items.append({"name": name, "number": float(n) if c.get("flat") else n, "id": None,
                      **({"flat": True} if c.get("flat") else {})})
    items.sort(key=_local_order)
    return items


_PROLOGUE_N = re.compile(r"^prologue(?:\s+(\d+))?\b", re.I)


def _local_order(c):
    """Reading order for chapters known only by their names: prologues first (Prologue 2 before Prologue 10),
    then the numbered chapters, then the other specials by name."""
    n, name = c.get("number"), str(c.get("name", ""))
    m = _PROLOGUE_N.match(name.strip()) if n is None else None
    if m:
        return (0, float(m.group(1) or 0), name.lower())
    if n is not None:
        return (1, float(n), name.lower())
    return (2, 0.0, name.lower())


def local_mapping(path):
    """A volume map read from the 'Volume N' folders on disk: each volume spans the chapters inside it."""
    spans = {}
    for name, c in scan_series(path).items():
        m = _VOL_RE.match(c["volume_dir"] or "")
        n = float(m.group(1)) if m and c.get("flat") else sources.parse_chapter_number(name)
        if m and n is not None:
            lo, hi = spans.get(int(m.group(1)), (n, n))
            spans[int(m.group(1))] = (min(lo, n), max(hi, n))
    return [{"volume": v, "start": a, "end": b} for v, (a, b) in sorted(spans.items())]


def merged_chapters(saved, path):
    """The site's chapter list as last saved, plus any chapters on disk it doesn't know about."""
    out = [dict(c) for c in (saved or {}).get("chapters") or []]
    known = {n for c in out for n in chapter_names(path, c["name"])}
    # The saved list stays in the site's reading order, specials (Side Story, Extra, Prologue) where the
    # site has them: sorting by number would move them to the end and out of their volumes. A chapter that
    # is only on disk goes after the last chapter with a number up to its own; one without a number, last.
    for c in local_chapters(path):
        if c["name"] in known:
            continue
        n, at = c.get("number"), len(out)
        if n is not None:
            numbered = [i for i, o in enumerate(out) if o.get("number") is not None]
            upto = [i for i in numbered if out[i]["number"] <= n]
            at = upto[-1] + 1 if upto else (numbered[0] if numbered else len(out))
        out.insert(at, c)
    if not (saved or {}).get("id"):
        # only on this computer: there is no site order to keep, and the list saved last time was in the
        # order of an older version (prologues after the last chapter, 1, 10, 11 ... 2)
        out.sort(key=_local_order)
    have = scan_series(path)
    for c in out:                               # a whole volume kept as pages: the page counts it as a volume
        k = on_disk(have, path, c["name"])
        if k and have[k].get("flat"):
            c["flat"] = True
        else:
            c.pop("flat", None)
    return out


# ------------------------------------------------------------------ reading position
PROGRESS_FILE = paths.DATA_DIR / "reading.json"


def _read_json(path):
    """reading.json / reader.json as a dict. Missing: {}. Damaged: the file is set aside as .bad and {} is
    returned, so the save that follows can't destroy it. There but locked: raises after a few tries."""
    with _LOCK:
        try:
            text = _read_text(path)
        except FileNotFoundError:
            return {}
        try:
            d = json.loads(text)
            if not isinstance(d, dict):
                raise ValueError("not an object")
            return d
        except ValueError:
            _set_aside(path)
            return {}


def all_progress():
    return _read_json(PROGRESS_FILE)


def get_progress(folder):
    """{"chapter", "page", "pages", "at", "read": [finished chapters]} for one series folder, or {}."""
    p = all_progress().get(folder)
    return p if isinstance(p, dict) else {}


def set_progress(folder, chapter, page, pages, read=None):
    """Remember the page. `read` (optional) marks chapters as finished (True) or not (False) by name."""
    import time
    with _LOCK:                              # the page saves from a timer and again as the window closes
        allp = all_progress()
        p = allp.get(folder) if isinstance(allp.get(folder), dict) else {}
        done = set(p.get("read") or [])
        page, pages = max(0, int(page or 0)), max(0, int(pages or 0))
        if pages and page >= pages - 1:      # reached the last page: chapter finished
            done.add(chapter)
        for name, flag in (read or {}).items():
            (done.add if flag else done.discard)(str(name))
        allp[folder] = {"chapter": str(chapter), "page": page, "pages": pages, "at": int(time.time()),
                        "read": sorted(done)}
        _write_json(PROGRESS_FILE, allp, indent=1)
        return allp[folder]


# ------------------------------------------------------------------ reader settings (per series)
READER_FILE = paths.DATA_DIR / "reader.json"
# `fit` is for the long strip, `fit_paged` for one page and two pages: each has its own natural default
READER_DEFAULTS = {"mode": "strip", "fit": "width", "fit_paged": "height", "zoom": 100, "direction": "auto",
                   "cover_offset": True, "speed": 60, "gap": 0, "background": "black",
                   # in one page and two pages, the mouse wheel and trackpad scroll a tall page but don't turn it
                   # unless this is on (a trackpad's momentum would skip pages); brightness and warmth are in %
                   "wheel_turns": False, "brightness": 100, "warmth": 0}
_FITS = ("width", "height", "original")
_READER_CHOICES = {"mode": ("strip", "single", "spread"), "fit": _FITS, "fit_paged": _FITS,
                   "direction": ("auto", "rtl", "ltr"), "background": ("black", "gray", "white")}


def _clean_reader(v):
    out = {}
    for k, val in (v or {}).items():
        if k in _READER_CHOICES:
            if val in _READER_CHOICES[k]:
                out[k] = val
        elif k == "zoom":
            out[k] = _num(val, 100, 25, 400)
        elif k == "speed":
            out[k] = _num(val, 60, 10, 600)
        elif k == "gap":
            out[k] = _num(val, 0, 0, 80)
        elif k == "cover_offset":
            out[k] = _bool(val, True)
        elif k == "wheel_turns":
            out[k] = _bool(val, False)
        elif k == "brightness":
            out[k] = _num(val, 100, 50, 150)
        elif k == "warmth":
            out[k] = _num(val, 0, 0, 100)
    return out


def reader_prefs(folder=None):
    """How the reader is set up for this series: the built-in defaults, then what you last used anywhere,
    then what you chose for this series."""
    d = _read_json(READER_FILE)
    series = d["series"].get(folder) if folder and isinstance(d.get("series"), dict) else None
    return {**READER_DEFAULTS, **_clean_reader(d.get("last")), **_clean_reader(series)}


def set_reader_prefs(folder, view):
    view = _clean_reader(view)
    with _LOCK:
        d = _read_json(READER_FILE)
        if not isinstance(d.get("series"), dict):
            d["series"] = {}
        last_before = _clean_reader(d.get("last"))
        d["last"] = {**last_before, **view}
        if folder:                       # the whole setup, so a later change elsewhere doesn't alter this series
            s = d.setdefault("series", {})
            s[folder] = {**READER_DEFAULTS, **last_before, **_clean_reader(s.get(folder)), **view}
        _write_json(READER_FILE, d, indent=1)
    return reader_prefs(folder)


def reading_list(path):
    """Chapters on disk in reading order, with their folders: what the reader can open without the internet."""
    have = scan_series(path)
    st = load_series_state(path) or {}
    order = [c["name"] for c in merged_chapters(st, path)]
    out = []
    for name in order:
        c = have.get(on_disk(have, path, name))
        if c:
            out.append({"name": name, "path": c["path"], "volume": c["volume_dir"]})
    return out


BOOK_RE = re.compile(r"\.(cbz|epub|azw3|mobi|pdf)$", re.I)


def list_books(path):
    p = Path(path)
    return sorted(x.name for x in p.iterdir() if x.is_file() and BOOK_RE.search(x.name)) if p.is_dir() else []


def load_series_state(path, strict=False):
    """series.json of one series folder, or None. With strict (used before saving over it), a file that
    can't be opened raises and a damaged one is set aside as series.bad.json first."""
    f = Path(path) / SERIES_FILE
    try:
        text = _read_text(f)
    except FileNotFoundError:
        return None
    except OSError:
        if strict:
            raise
        return None
    try:
        st = json.loads(text)
        if not isinstance(st, dict):
            raise ValueError("not an object")
    except ValueError:
        if strict:
            _set_aside(f)
        return None
    if "latest" in st:
        st["latest"] = clean_latest(st["latest"])
    return st


def save_series_state(path, state):
    Path(path).mkdir(parents=True, exist_ok=True)
    keep = {k: state.get(k) for k in ("source", "id", "url", "title", "authors", "mapping", "md_id",
                                       "mapping_source", "overrides", "per_volume", "cover", "latest")}
    keep["fixed_guess"] = bool(state.get("fixed_guess"))     # N per volume that nobody chose or confirmed yet
    # the site's chapter list (without page data), so the library can say which volumes are missing
    keep["chapters"] = [{k: c.get(k) for k in ("id", "name", "number")} for c in state.get("chapters") or []]
    old = load_series_state(path, strict=True) or {}
    for k in ("latest", "chapters"):
        if not keep.get(k):
            keep[k] = old.get(k)
    keep["in_books"] = old.get("in_books")          # kept by the app itself (see note_in_books)
    keep["made_from"] = old.get("made_from")        # and which chapters each book was made from (note_made)
    if state.get("mapping_provisional"):            # a stand-in list made while the lookups couldn't be reached
        keep["mapping"], keep["mapping_source"] = old.get("mapping"), old.get("mapping_source")
    _write_json(Path(path) / SERIES_FILE, keep)


def clean_latest(v):
    """What the last check for new chapters found. series.json sits in the library, where anything can write
    it, and these values end up on the page: numbers are forced to numbers, the name to plain text."""
    v = v if isinstance(v, dict) else {}
    out = {k: _num(v.get(k), 0, 0, 10 ** 12) for k in ("online", "new", "checked") if k in v}
    if "newest" in v:
        out["newest"] = str(v.get("newest") or "")[:200]
    return out


def books_holding(sdir, state=None):
    """{chapter name: book file} for chapters whose folders were deleted after they were made into a book
    ("Delete volume folder after converting"), as long as that book is still there. Those chapters are
    not on disk as folders any more, but they are not missing either."""
    st = state if state is not None else (load_series_state(sdir) or {})
    rec = st.get("in_books")
    if not isinstance(rec, dict) or not rec:
        return {}
    have = set(list_books(sdir))
    return {str(k): v for k, v in rec.items() if isinstance(v, str) and v in have}


def made_from(sdir, state=None):
    """{book file: set of chapter names it was made from}, for books that are still there. Books made
    before this was recorded are only known by the chapters whose folders were deleted (in_books)."""
    st = state if state is not None else (load_series_state(sdir) or {})
    have = set(list_books(sdir))
    out = {}
    for ch, book in books_holding(sdir, st).items():
        out.setdefault(book, set()).add(ch)
    rec = st.get("made_from")
    for book, names in (rec.items() if isinstance(rec, dict) else ()):
        if book in have and isinstance(names, list):
            out.setdefault(str(book), set()).update(str(n) for n in names)
    return out


def note_made(sdir, books, names):
    """Remember which chapters these book files were just made from, so a volume that gets more chapters
    later is seen as a book to make again and not as one that is finished."""
    st = load_series_state(sdir, strict=True) or {}
    have = set(list_books(sdir))
    rec = st.get("made_from") if isinstance(st.get("made_from"), dict) else {}
    rec = {b: n for b, n in rec.items() if b in have and isinstance(n, list)}
    for b in books:
        rec[str(b)] = [str(n) for n in names]
    st["made_from"] = rec
    _write_json(Path(sdir) / SERIES_FILE, st)


def note_in_books(sdir, names, book):
    """Remember that these chapters now only exist inside `book` (their folders are about to be deleted)."""
    st = load_series_state(sdir, strict=True) or {}
    rec = books_holding(sdir, st)                   # drops entries whose book is gone
    rec.update({str(n): str(book) for n in names})
    st["in_books"] = rec
    _write_json(Path(sdir) / SERIES_FILE, st)


def library_overview(settings):
    root = Path(settings["library"])
    out = []
    if not root.is_dir():
        return out
    reading = all_progress()
    for d in sorted(root.iterdir(), key=lambda x: x.name.lower()):
        if not d.is_dir() or d.name.startswith("."):
            continue
        chaps = scan_series(d)
        vols = {c["volume_dir"] for c in chaps.values() if c["volume_dir"]}
        st = load_series_state(d) or {}
        thumb = None
        if not st.get("cover") and not cover_path(d, 1) and chaps:
            # the first chapter as it is read (a prologue before chapter 1), like the series page orders them
            aside = left_out(chaps)
            first = min([n for n in chaps if n not in aside] or chaps, key=lambda n: _local_order({
                "name": n, "number": float(volume_dir_number(chaps[n]["path"])) if chaps[n].get("flat")
                else sources.parse_chapter_number(n)}))
            thumb = first_page(chaps[first]["path"])
        try:
            sd = d.stat()                # when the series folder was made: macOS and Windows keep it
            added = int(getattr(sd, "st_birthtime", 0) or sd.st_ctime)
        except OSError:
            added = 0
        out.append({"folder": d.name, "path": str(d), "chapters": len(chaps),
                    "loose": sum(1 for c in chaps.values() if not c["volume_dir"]),
                    "volume_dirs": len(vols), "cbz": len(list_books(d)),
                    "linked": bool(st.get("id")), "title": st.get("title") or d.name,
                    "authors": st.get("authors") or "", "source": st.get("source") or "",
                    "cover": str(st.get("cover") or ""), "latest": clean_latest(st.get("latest")),
                    "local_cover": bool(cover_path(d, 1)), "thumb": thumb, "added": added,
                    "reading": reading.get(d.name) if isinstance(reading.get(d.name), dict) else {}})
    return out


# ------------------------------------------------------------------ download
def _ext(url, data):
    m = re.search(r"\.(jpe?g|png|webp|gif|avif)(?:\?|$)", url, re.I)
    if m:
        return "." + m.group(1).lower().replace("jpeg", "jpg")
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[8:12] == b"WEBP":
        return ".webp"
    return ".jpg"


def download_chapter(sdir, chapter, src, threads=4, cancel=lambda: False, log=print):
    """Download one chapter from source module `src` into <series>/<Chapter name>/NN.ext (HakuNeko layout)."""
    # a name with nothing usable in it ("...", "?") must not become the series folder itself
    for known in chapter_names(sdir, chapter["name"]):      # a folder an earlier version made, under any of its names
        try:
            if (Path(sdir) / known).is_dir() and any((Path(sdir) / known).iterdir()):
                return "exists"
        except OSError:
            pass
    folder = chapter_folder(sdir, chapter["name"]) or safe_name(f"Chapter {chapter.get('id') or ''}") or "Untitled"
    final = Path(sdir) / folder
    if final.is_dir() and any(final.iterdir()):
        return "exists"
    if final.is_dir():                  # an empty folder left behind isn't a downloaded chapter
        final.rmdir()
    part = Path(str(final) + ".part")
    part.mkdir(parents=True, exist_ok=True)
    pages = src.chapter_pages(chapter["id"])
    if not pages:
        raise RuntimeError(f"no pages found for {chapter['name']}")
    width = max(2, len(str(len(pages))))

    def one(i, url):
        if cancel():
            return
        existing = [f for f in part.glob(f"{i:0{width}d}.*") if f.suffix != ".tmp"]
        if existing and existing[0].stat().st_size > 0:
            return
        data = fetch(url, headers=src.PAGE_HEADERS, timeout=60, allow=public_https)   # see net.public_https
        real = image_ext(data[:16])
        if not real:            # an error page or a cut-off file, not a picture: fail so it's retried
            raise RuntimeError(f"page {i} isn't an image ({len(data)} bytes)")
        tmp = part / f"{i:0{width}d}{real}.tmp"     # under its real name only once it is whole: a page cut
        tmp.write_bytes(data)                       # short by a crash is never counted as downloaded
        os.replace(tmp, part / f"{i:0{width}d}{real}")

    with ThreadPoolExecutor(max_workers=max(1, threads)) as ex:
        futs = [ex.submit(one, i + 1, u) for i, u in enumerate(pages)]
        for f in as_completed(futs):
            f.result()
    if cancel():
        return "cancelled"
    for f in part.glob("*.tmp"):                    # left by a run that was killed half way through a page
        f.unlink()
    got = sum(1 for f in part.iterdir() if f.is_file() and f.stat().st_size > 0)
    if got < len(pages):        # double-check before calling the chapter done
        raise RuntimeError(f"only {got} of {len(pages)} pages downloaded")
    part.rename(final)
    return f"{len(pages)} pages"


# ------------------------------------------------------------------ organise
def organise(settings, sdir, assignment, volumes, log=print, only=None):
    """Move chapter folders into 'Volume N[ (incomplete)]' folders; fix suffixes of existing ones."""
    sdir = Path(sdir)
    chaps = scan_series(sdir)
    existing_vol_dirs = {}
    flat = {Path(i["path"]) for i in chaps.values() if i.get("flat")}     # whole volumes as one folder of pages
    for d in sdir.iterdir():
        n = volume_dir_number(d) if d.is_dir() else None
        if n is not None and d not in flat:
            existing_vol_dirs.setdefault(n, []).append(d)
    moved = 0
    for vnum, vol in volumes.items():
        if only and vnum not in only:
            continue
        if not vol["chapters"] or vol.get("flat"):          # a flat volume folder stays exactly as it is
            continue
        # the folder the plan named (a partly downloaded volume is "(incomplete)" there), so the convert
        # step that follows looks for the very folder made here
        target = sdir / (vol.get("folder") or volume_folder(settings, vnum, suffix_for(vol)))
        if target in flat or is_rip(target):
            # a folder of pages of the user's own has this very name: nothing is ever put into it
            log(f"left volume {vnum}'s chapters where they are: '{target.name}' is a folder of pages, not of chapters")
            continue
        for old in existing_vol_dirs.get(vnum, []):
            if old != target and old.exists():
                if not target.exists():
                    old.rename(target)
                    log(f"renamed folder '{old.name}' -> '{target.name}'")
                else:                   # two folders for one volume: merge them
                    for c in list(old.iterdir()):
                        if (target / c.name).exists():      # shutil.move would nest it inside the other one
                            log(f"left '{c.name}' in '{old.name}': '{target.name}' already has it")
                            continue
                        shutil.move(str(c), str(target / c.name))
                    if not any(old.iterdir()):
                        old.rmdir()
        target.mkdir(exist_ok=True)
        for name in vol["chapters"]:
            info = chaps.get(on_disk(chaps, sdir, name))
            if not info or info.get("flat"):
                continue
            src = Path(info["path"])
            if src.parent == sdir and volume_dir_number(src) is not None:
                continue                # a volume folder is never moved into another one
            dest = target / chapter_folder(sdir, name)  # also renames '# 12' style folders to 'Chapter 12'
            if src == dest:
                continue
            if dest.exists():
                log(f"skipped '{src.name}': '{dest.name}' already exists in {target.name}")
                continue
            shutil.move(str(src), str(dest))
            moved += 1
    # chapters whose assignment was removed go back to the series root
    for name, info in scan_series(sdir).items():
        if info["volume_dir"] and not info.get("flat") and assignment.get(name) is None and name in assignment:
            back = sdir / chapter_folder(sdir, name)
            if back.exists():
                log(f"left '{name}' in '{info['volume_dir']}': the series folder already has one")
                continue
            shutil.move(info["path"], str(back))
            moved += 1
    for d in list(sdir.iterdir()):
        if d.is_dir() and _VOL_RE.match(d.name) and not any(d.iterdir()):
            d.rmdir()
    log(f"organized: {moved} chapter folder{'' if moved == 1 else 's'} moved")
    return moved
