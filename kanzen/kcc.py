"""Kindle Comic Converter 10.1 (vendored source: ISC, with two files under GPL-3.0-or-later; see
THIRD_PARTY_NOTICES.md): every option it has, and running it.

The option list is read from KCC's own command-line parser, so the app always offers exactly what KCC
supports. Conversions run in a separate process (this app started again with --kcc), which keeps the
window responsive and lets a conversion be cancelled.
"""
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

from . import paths

# The pre-set used until you choose your own in the first-run setup or in Settings:
# Kindle Paperwhite (2024), CBZ, right-to-left, spreads rotated, upscale, white borders, mozJpeg, cropping 2 / power 1.0
DEFAULT_OPTS = {"profile": "KPW6", "format": "CBZ", "righttoleft": True, "splitter": 1, "upscale": True,
                "white_borders": True, "mozjpeg": True, "cropping": 2, "croppingp": 1.0, "preservemargin": 0}

FORMATS = [("Auto", "Auto (best for the device)"), ("CBZ", "CBZ"), ("EPUB", "EPUB"),
           ("EPUB-200MB", "EPUB, split at 200 MB (Send to Kindle)"), ("MOBI", "MOBI / AZW3 (needs KindleGen)"),
           ("MOBI+EPUB", "MOBI + EPUB"), ("MOBI+EPUB-200MB", "MOBI + EPUB, split at 200 MB"),
           ("KFX", "KFX (via Calibre KFX Output)"), ("PDF", "PDF"), ("PDF-200MB", "PDF, split at 200 MB")]

LABELS = {
    "profile": "Device", "righttoleft": "Manga reads right to left", "hq": "High-quality Panel View zoom",
    "autoscale": "Two-panel Panel View", "webtoon": "Webtoon mode", "targetsize": "Max file size (MB)",
    "metadatatitle": "Title from ComicInfo.xml", "format": "Book format",
    "noKepub": "Plain .epub extension (not .kepub.epub)", "batchsplit": "Split output",
    "spreadshift": "Shift first page (spread alignment)", "norotate": "Don't rotate spreads",
    "rotateright": "Rotate spreads the other way", "rotatefirst": "Rotated spread first",
    "noprocessing": "No image processing", "pdfextract": "Legacy PDF image extraction",
    "pdfwidth": "Render PDFs to device width", "nosmartcovercrop": "No smart cover crop",
    "coverfill": "Crop cover to fill the screen", "upscale": "Upscale small images",
    "stretch": "Stretch to the screen", "splitter": "Double-page spreads", "gamma": "Gamma (0 = auto)",
    "autolevel": "Auto level", "noautocontrast": "No autocontrast", "colorautocontrast": "Autocontrast colour pages",
    "filefusion": "Combine all inputs into one file", "cropping": "Cropping", "croppingp": "Cropping power",
    "preservemargin": "Preserve margin (%)", "croppingm": "Cropping minimum area", "interpanelcrop": "Inter-panel crop",
    "black_borders": "Force black borders", "white_borders": "Force white borders", "forcecolor": "Keep colour",
    "eraserainbow": "Erase rainbow effect (colour e-ink)", "forcepng": "PNG for black & white pages",
    "force_png_rgb": "PNG for colour pages", "webp": "WebP images", "pnglegacy": "Legacy 8-bit PNG",
    "noquantize": "Don't reduce PNGs to 16 greys", "mozjpeg": "mozJpeg compression", "jpegquality": "JPEG quality",
    "maximizestrips": "Turn 1×4 strips into 2×2", "tempdir": "Temp files on the source drive",
    "customwidth": "Custom width (px)", "customheight": "Custom height (px)",
}
GROUP_NAMES = {"MAIN": "Main", "PROCESSING": "Image processing", "OUTPUT SETTINGS": "Output",
               "CUSTOM PROFILE": "Custom screen size"}
SIMPLE = {"profile", "format", "righttoleft"}            # shown in the simple view
SKIP = {"input", "help", "output", "title", "author", "delete"}   # set by the app itself


def _import():
    paths.use_kcc()
    from kindlecomicconverter import comic2ebook, image, __version__
    return comic2ebook, image, __version__


def _clean_help(h):
    h = re.sub(r"\s*\[Default=[^\]]*\]", "", h or "")
    h = re.sub(r"\s*\(Available options:[^)]*\)", "", h)
    return h.strip()


def _int_choices(h):
    pairs = re.findall(r"(\d+): (.+?)(?= \d+: | \[|$)", h or "")
    return [{"value": int(v), "label": t.strip().rstrip(".")} for v, t in pairs]


@lru_cache(maxsize=1)
def schema():
    """All KCC options, grouped: [{name, options: [{dest, flag, label, help, type, default, choices, simple}]}]."""
    c2e, image, version = _import()
    parser = c2e.makeParser()
    groups = []
    for g in parser._action_groups:
        opts = []
        for a in g._group_actions:
            if a.dest in SKIP or not a.option_strings:
                continue
            flag = max(a.option_strings, key=len)
            o = {"dest": a.dest, "flag": flag, "label": LABELS.get(a.dest, a.dest), "help": _clean_help(a.help),
                 "simple": a.dest in SIMPLE, "choices": None}
            if a.nargs == 0:                      # store_true
                o["type"], o["default"] = "bool", bool(a.default)
            else:
                t = a.type or str
                o["type"] = {int: "int", float: "float"}.get(t, "str")
                try:
                    o["default"] = t(a.default) if a.default is not None else None
                except (TypeError, ValueError):
                    o["default"] = a.default
            if a.dest == "profile":
                o["type"] = "choice"
                o["choices"] = []
                for grp, table in (("Kindle", image.ProfileData.ProfilesKindle), ("Kobo", image.ProfileData.ProfilesKobo),
                                   ("reMarkable", image.ProfileData.ProfilesRemarkable)):
                    o["choices"] += [{"value": k, "label": v[0], "group": grp} for k, v in table.items()]
                listed = {c["value"] for c in o["choices"]}
                o["choices"] += [{"value": k, "label": v[0], "group": "Other"}
                                 for k, v in image.ProfileData.Profiles.items() if k not in listed]
            elif a.dest == "format":
                o["type"] = "choice"
                o["choices"] = [{"value": v, "label": lbl} for v, lbl in FORMATS]
            elif o["type"] == "int":
                ch = _int_choices(a.help)
                if ch:
                    if a.dest == "metadatatitle" and not any(c["value"] == 0 for c in ch):
                        ch.insert(0, {"value": 0, "label": "Off"})
                    o["type"], o["choices"] = "choice", ch
                    o["help"] = re.sub(r"\s*\d+: .*$", "", o["help"]).strip()
            opts.append(o)
        if opts:
            groups.append({"name": GROUP_NAMES.get(g.title, (g.title or "").title()), "options": opts})
    return {"version": version, "groups": groups}


def _options_by_dest():
    return {o["dest"]: o for g in schema()["groups"] for o in g["options"]}


def legacy_to_opts(k):
    """Settings saved by version 1 used their own keys; translate them to KCC's."""
    o = {"profile": k.get("profile", "KPW6"), "format": k.get("format", "CBZ"),
         "righttoleft": bool(k.get("manga", True)), "splitter": int(k.get("splitter", 1)),
         "upscale": bool(k.get("upscale")), "stretch": bool(k.get("stretch")),
         "cropping": int(k.get("cropping", 2)), "croppingp": float(k.get("cropping_power", 1.0)),
         "preservemargin": int(k.get("preserve_margin", 0))}
    if k.get("borders") == "white":
        o["white_borders"] = True
    elif k.get("borders") == "black":
        o["black_borders"] = True
    img = k.get("image", "mozjpeg")
    o.update({"mozjpeg": img == "mozjpeg", "forcepng": img == "png", "webp": img == "webp"})
    return o


def build_args(opts, title=None, author=None, extra=""):
    known = _options_by_dest()
    a = []
    for dest, v in (opts or {}).items():
        o = known.get(dest)
        if not o:
            continue
        if o["type"] == "bool":
            if v:
                a.append(o["flag"])
        elif v is not None and v != "" and (dest in ("profile", "format") or v != o["default"]):
            a += [o["flag"], str(v)]
    # the converter writes both into the book's XML as they are: what XML can't hold would break the book
    title, author = (_XML_BAD.sub("", str(v)).strip() if v else v for v in (title, author))
    if title:                        # as one argument each: a value that starts with "-" is still a value
        a.append(f"--title={title}")
    if author:
        a.append(f"--author={author}")
    if extra:
        a += shlex.split(extra, posix=(paths.SYSTEM != "Windows"))
    return a


def output_ext(opts):
    """The extension KCC will most likely give the file (used to show names and spot existing files)."""
    f = str((opts or {}).get("format", "CBZ")).upper()
    p = str((opts or {}).get("profile", ""))
    if f.startswith("PDF"):
        return ".pdf"
    if f == "KFX":
        return ".kfx.epub"
    if f.startswith("MOBI"):
        return ".azw3"
    if f.startswith("EPUB"):
        return ".kepub.epub" if p.startswith("Ko") and not opts.get("noKepub") else ".epub"
    if f == "AUTO":
        if p == "KDX":
            return ".cbz"
        if p.startswith("Rmk"):
            return ".pdf"
        return ".azw3" if p.startswith("K") and not p.startswith("Ko") else ".kepub.epub"
    return ".cbz"


# ------------------------------------------------------------------ running
def command(settings):
    """How to start KCC: an external kcc_c2e executable if one is set, else this app itself with --kcc."""
    p = settings.get("kcc_path") or ""
    if p and os.path.isfile(p):
        return [p]
    if paths.FROZEN:
        return [sys.executable, "--kcc"]
    return [sys.executable, str(paths.ENTRY), "--kcc"]


def find_tool(name):
    return shutil.which(name, path=os.pathsep.join([os.environ.get("PATH", "")] + paths.tool_paths()))


def status(settings):
    try:
        version = schema()["version"]
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"KCC could not load: {e}", "kindlegen": False, "sevenzip": False}
    p = settings.get("kcc_path") or ""
    detail = f"external: {p}" if p and os.path.isfile(p) else f"built-in KCC {version}"
    return {"ok": True, "detail": detail, "version": version, "kindlegen": bool(find_tool("kindlegen")),
            "sevenzip": bool(find_tool("7zz" if paths.SYSTEM == "Darwin" else "7z"))}


def cli(argv):
    """Entry point of the KCC worker process: `Kanzen --kcc <kcc-c2e arguments>`."""
    log = os.environ.get("KANZEN_KCC_LOG")
    if log:      # a windowed app has no console, so output goes to a file the app reads
        f = open(log, "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = f
    paths.extend_path()
    from multiprocessing import set_start_method
    try:
        set_start_method("spawn")
    except RuntimeError:
        pass
    c2e, _, version = _import()
    print(f"KCC {version}")
    try:
        rc = c2e.main(argv)
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 1
    except Exception as e:  # noqa: BLE001
        print(f"ERROR: {e}")
        rc = 1
    sys.stdout.flush()
    os._exit(rc or 0)


ACTIVE = set()        # KCC processes running right now, so quitting the app can stop them


def kill_all():
    """Stop every running conversion (the app is closing; a converter left behind would keep working unseen)."""
    for p in list(ACTIVE):
        _kill_tree(p)


def _kill_tree(p, wait=8):
    """Stop the converter and everything it started, and wait until they are really gone: only then are the
    files they had open free to be deleted."""
    try:
        import psutil
        proc = psutil.Process(p.pid)
        procs = proc.children(recursive=True) + [proc]
        for c in procs:
            try:
                c.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(procs, timeout=wait)
    except Exception:  # noqa: BLE001
        try:
            p.kill()
        except OSError:
            pass
    try:
        p.wait(timeout=wait)
    except Exception:  # noqa: BLE001
        pass


def _remove_tree(path, tries=20, pause=0.25):
    """Delete a work folder, trying again for a few seconds: Windows lets go of a stopped program's files late."""
    for _ in range(tries):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            return True
        time.sleep(pause)
    return False


def sweep_temp(older_than=3600, now=None):
    """Remove converter work folders a crash or a power cut left in the temp folder (kanzen-kcc-*, kanzen-in-*).
    Only ones untouched for an hour: a younger one may belong to a conversion running in another window."""
    now = now or time.time()
    gone = 0
    try:
        found = [d for pat in ("kanzen-kcc-*", "kanzen-in-*") for d in Path(tempfile.gettempdir()).glob(pat)]
    except OSError:
        return 0
    for d in found:
        try:
            if d.is_dir() and now - d.stat().st_mtime > older_than:
                shutil.rmtree(d, ignore_errors=True)
                gone += not d.exists()
        except OSError:
            pass
    return gone


def run(kcc_cmd, args, log=print, cancel=lambda: False):
    """Run KCC with `args`, streaming its output to `log`. Raises on failure or cancel."""
    # KCC clears every KCC-* folder in the temp folder when it starts, so each run gets a temp folder of
    # its own: two conversions at once (a second window, KCC's own app, a test run) can't wipe each other.
    own_tmp = tempfile.mkdtemp(prefix="kanzen-kcc-")
    logpath = os.path.join(own_tmp, "kcc.log")
    open(logpath, "wb").close()
    # NoDefaultCurrentDirectoryInExePath: Windows otherwise looks for a program named without a path (7z,
    # kindlegen) in the current folder first. The worker also starts in its own empty temp folder.
    env = dict(os.environ, KANZEN_KCC_LOG=logpath, PYTHONIOENCODING="utf-8",
               TEMP=own_tmp, TMP=own_tmp, TMPDIR=own_tmp, NoDefaultCurrentDirectoryInExePath="1")
    kcc_cmd = [os.path.abspath(kcc_cmd[0])] + list(kcc_cmd[1:]) if os.path.dirname(str(kcc_cmd[0])) else list(kcc_cmd)
    log("$ kcc " + subprocess.list2cmdline(args))
    flags = subprocess.CREATE_NO_WINDOW if paths.SYSTEM == "Windows" else 0
    external = kcc_cmd[-1] != "--kcc"
    out = open(logpath, "ab") if external else subprocess.DEVNULL
    pos, buf, lines, p, rc = 0, b"", [], None, None
    try:
        p = subprocess.Popen(list(kcc_cmd) + list(args), stdout=out, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, env=env, creationflags=flags, cwd=own_tmp)
        ACTIVE.add(p)
        while True:
            rc = p.poll()
            with open(logpath, "rb") as f:
                f.seek(pos)
                buf += f.read()
                pos = f.tell()
            *done, buf = re.split(rb"[\r\n]", buf)
            for line in done:
                t = line.decode("utf-8", "replace").strip()
                if t:
                    lines.append(t)
                    log("  kcc: " + t)
            if rc is not None:
                if buf.strip():
                    lines.append(buf.decode("utf-8", "replace").strip())
                    log("  kcc: " + lines[-1])
                break
            if cancel():
                _kill_tree(p)
                raise RuntimeError("cancelled")
            time.sleep(0.25)
    finally:
        if p is not None and p.poll() is None:      # an error on the way out: don't leave the converter running
            _kill_tree(p)
        ACTIVE.discard(p)
        if external:
            out.close()
        _remove_tree(own_tmp)
    errs = [ln for ln in lines if ln.startswith("ERROR")]
    if rc != 0 or errs:
        raise RuntimeError(errs[-1] if errs else f"KCC exited with code {rc}")


def _full_ext(name):
    low = name.lower()
    for e in (".kepub.epub", ".kfx.epub"):
        if low.endswith(e):
            return e
    return Path(name).suffix


def _free_name(path, keep=()):
    """`path`, or 'name (converted).ext', 'name (converted 2).ext' ... if a file with that name is already
    there or it is one of the files to keep. Nothing that exists is ever written over."""
    keep = {os.path.normcase(str(Path(k).resolve())) for k in keep}

    def taken(p):
        return p.exists() or os.path.normcase(str(p.resolve())) in keep
    if not taken(path):
        return path
    ext = _full_ext(path.name)
    stem = path.name[:len(path.name) - len(ext)]
    n = 1
    while True:
        cand = path.with_name(f"{stem} (converted{'' if n == 1 else ' ' + str(n)}){ext}")
        if not taken(cand):
            return cand
        n += 1


def convert(kcc_cmd, src, out_base, opts, title=None, author=None, extra="", log=print,
            cancel=lambda: False, comicinfo=None, keep=(), replace=False):
    """Convert one folder or file. Output is named `out_base` + KCC's extension (e.g. '.cbz').

    A file that already has that name is left alone and the new one is called 'name (converted).ext',
    unless `replace` is set (the series page does that for its own books, when asked to rebuild them).
    `keep` lists more files that must never be replaced (the originals, when converting a file next to itself).
    Returns the list of files written (more than one when KCC splits a large book).
    """
    src, out_base = Path(os.path.abspath(src)), Path(os.path.abspath(out_base))    # the worker starts elsewhere
    tmp = out_base.parent / ".kcc_tmp"       # KCC writes here; only its own output is ever moved
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        run(kcc_cmd, build_args(opts, title, author, extra) + ["-o", str(tmp), str(src)], log, cancel)
        produced = sorted(f for f in tmp.iterdir() if f.is_file())
        if not produced:
            raise RuntimeError("KCC finished but no output file was found")
        prefix = src.name if src.is_dir() else src.stem
        written = []
        for f in produced:
            rest = f.name[len(prefix):] if f.name.startswith(prefix) else _full_ext(f.name)
            final = out_base.parent / (out_base.name + rest)
            if not replace:
                final = _free_name(final, keep)
            elif final.exists():             # only now, with the new book finished and waiting
                final.unlink()
            shutil.move(str(f), str(final))
            if comicinfo and final.suffix.lower() == ".cbz":
                add_comicinfo(final, comicinfo)
            written.append(final)
        return written
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ ComicInfo.xml (metadata editor)
COMICINFO_FIELDS = ["Series", "Title", "Volume", "Number", "Count", "Year", "Writer", "Penciller", "Inker",
                    "Colorist", "Publisher", "Genre", "Summary", "Notes", "LanguageISO", "Manga", "Web"]


def read_comicinfo(cbz):
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(cbz) as z:
        name = next((n for n in z.namelist() if n.lower().endswith("comicinfo.xml")), None)
        pages = sum(1 for n in z.namelist() if re.search(r"\.(jpe?g|png|webp|gif)$", n, re.I))
        data = {}
        if name:
            try:
                root = ET.fromstring(z.read(name))
                data = {c.tag: (c.text or "") for c in root if c.tag in COMICINFO_FIELDS}
            except ET.ParseError:
                pass
    return {"fields": data, "pages": pages, "has": bool(name)}


_XML_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")     # what XML 1.0 can't hold


def _comicinfo_xml(fields):
    body = "".join(f"  <{k}>{escape(v)}</{k}>\n" for k in COMICINFO_FIELDS
                   if (v := _XML_BAD.sub("", str(fields.get(k) if fields.get(k) is not None else ""))) != "")
    return ('<?xml version="1.0" encoding="utf-8"?>\n<ComicInfo xmlns:xsd="http://www.w3.org/2001/XMLSchema" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n' + body + "</ComicInfo>\n").encode("utf-8")


def write_comicinfo(cbz, fields):
    """Rewrite the CBZ with a new ComicInfo.xml (everything else is copied unchanged)."""
    cbz = Path(cbz)
    tmp = cbz.with_name(cbz.name + ".tmp")
    try:
        with zipfile.ZipFile(cbz) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED) as zout:
            for item in zin.infolist():
                if item.filename.lower().endswith("comicinfo.xml"):
                    continue
                zout.writestr(item, zin.read(item.filename))
            zout.writestr("ComicInfo.xml", _comicinfo_xml(fields))
        os.replace(tmp, cbz)
    finally:
        if tmp.exists():                 # something failed: the original is untouched, drop the half-written copy
            tmp.unlink()


def add_comicinfo(cbz, fields):
    with zipfile.ZipFile(cbz) as z:
        has = any(n.lower().endswith("comicinfo.xml") for n in z.namelist())
    if has:
        return write_comicinfo(cbz, {**read_comicinfo(cbz)["fields"], **fields})
    with zipfile.ZipFile(cbz, "a", zipfile.ZIP_STORED) as z:
        z.writestr("ComicInfo.xml", _comicinfo_xml(fields))


def system_tar():
    """Windows' own tar (bsdtar, which reads RAR and 7z). A bare 'tar' can be another one that happens to
    come first on the PATH, such as the GNU tar that comes with Git, which reads neither. On Linux, bsdtar when
    it is installed; without it only .cbt and .tar unpack."""
    if paths.SYSTEM == "Windows":
        own = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / "tar.exe"
        if own.is_file():
            return str(own)
    elif paths.SYSTEM == "Linux":       # Linux's own tar is GNU tar: bsdtar (libarchive-tools) is a separate package
        return shutil.which("bsdtar") or "tar"
    return "tar"


def _untar(archive, dest):
    """Unpack with bsdtar into `dest`. Windows' tar reads its arguments in the system code page, so a name
    like 日本語.cbt never reaches it intact: it is given plain names in a work folder instead (the archive
    is copied there only when its own path isn't plain ASCII)."""
    archive, dest = Path(archive), Path(dest)
    work = dest.parent
    out = Path(tempfile.mkdtemp(prefix="unpack-", dir=work))     # a name no archive's own folder can have
    src = str(archive)
    try:
        src.encode("ascii")
    except UnicodeEncodeError:
        shutil.copy2(archive, work / ("in" + archive.suffix.lower()))
        src = "in" + archive.suffix.lower()
    flags = subprocess.CREATE_NO_WINDOW if paths.SYSTEM == "Windows" else 0
    r = subprocess.run([system_tar(), "-xf", src, "-C", out.name], cwd=str(work), capture_output=True, creationflags=flags)
    if r.returncode != 0:
        raise RuntimeError(f"Couldn't unpack {archive.name}: {r.stderr.decode(errors='replace').strip()}")
    if src.startswith("in."):
        (work / src).unlink()
    dest.rmdir()
    out.rename(dest)


def drop_links(folder):
    """Remove every link inside an unpacked archive (symbolic links, Windows junctions and other reparse points),
    without following any: the converter must only ever read files that came out of the archive itself.
    Returns how many were removed."""
    n, stack = 0, [str(folder)]
    while stack:
        with os.scandir(stack.pop()) as it:
            entries = list(it)
        for e in entries:
            try:
                st = os.lstat(e.path)
            except OSError:
                continue
            link = e.is_symlink() or bool(getattr(st, "st_file_attributes", 0) & 0x400)   # FILE_ATTRIBUTE_REPARSE_POINT
            if not link and hasattr(os.path, "isjunction"):
                link = os.path.isjunction(e.path)
            if link:
                try:
                    os.unlink(e.path)
                except OSError:
                    try:
                        os.rmdir(e.path)        # a junction: removes the link, never what it points at
                    except OSError:
                        raise RuntimeError(f"Couldn't remove a link inside the unpacked archive: {e.name}") from None
                n += 1
            elif e.is_dir(follow_symlinks=False):
                stack.append(e.path)
    return n


# ------------------------------------------------------------------ inputs for the file converter
ARCHIVES = (".cbz", ".zip", ".cbr", ".rar", ".cb7", ".7z", ".cbt", ".tar")


def prepare_input(path, workdir, log=print):
    """Folders and PDFs go to KCC as they are; comic archives are unpacked first (no 7-Zip needed)."""
    p = Path(path)
    if p.is_dir() or p.suffix.lower() not in ARCHIVES:
        return p
    # its own folder per input: two files called 'Volume 1.cbz' from different places must not share one
    n = 0
    while (Path(workdir) / str(n)).exists():
        n += 1
    dest = Path(workdir) / str(n) / p.stem
    dest.mkdir(parents=True)
    if p.suffix.lower() in (".cbz", ".zip"):
        root = dest.resolve()
        with zipfile.ZipFile(p) as z:
            for m in z.infolist():
                if (dest / m.filename).resolve().is_relative_to(root):
                    z.extract(m, dest)
    else:   # bsdtar (built into Windows 10+ and macOS; a package on Linux) reads RAR, 7z and tar
        _untar(p, dest)
    links = drop_links(dest)
    log(f"unpacked {p.name}" + (f" (left out {links} link{'s' if links != 1 else ''})" if links else ""))
    return dest
