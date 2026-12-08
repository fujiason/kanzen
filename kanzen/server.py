"""Local web UI + JSON API. Binds to 127.0.0.1 only.

Only this app's own page may use the API. A web page open in the user's browser can send requests to
127.0.0.1 too, so every request is checked (see Handler._guard):
  * the Host header must be this server's own address (stops DNS rebinding),
  * an Origin header, when the browser sends one, must be this server's own origin,
  * every API call carries a random token made at launch. The app opens its page at <address>#tk=<token>;
    the page served at "/" does not contain it, so another program on this computer can't read it there.
"""
import hmac
import itertools
import json
import mimetypes
import os
import queue
import re
import secrets
import threading
import time
import zipfile
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from concurrent.futures import ThreadPoolExecutor

from . import kcc, library, metadata, net, paths, sources, updater, volumes
from .net import TOOL_UA, fetch

STATIC = paths.STATIC
PKG = paths.PKG_DIR


def app_version():
    """Changes whenever any app file changes, so a relaunch can tell an outdated copy from a current one."""
    files = list(PKG.rglob("*.py")) + list(STATIC.rglob("*.*"))
    return paths.VERSION + "+" + str(int(max(f.stat().st_mtime for f in files)))


SERVER = None
TOKEN = secrets.token_urlsafe(32)   # new at every launch; the app opens its page at <address>#tk=<token>
TOKEN_HEADER = "X-App-Token"
OPEN_GETS = {"/api/version"}        # readable without the token: a second launch asks which copy is running
MAX_BODY = 64 * 1024 * 1024
COVER_MAX = 12 * 1024 * 1024        # a cover picture fetched for the page
OPEN_ROOTS = set()                  # output folders chosen in Convert files this session (for Show / Open)
# what "Open" may hand to the system: books and pictures, never programs or scripts
OPEN_DOCS = (".cbz", ".cbr", ".cb7", ".cbt", ".zip", ".epub", ".pdf", ".azw3", ".mobi", ".kfx",
             ".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif")
# The page may only run the scripts served here (no inline script, nothing from elsewhere), so text that
# slipped into the page unescaped still can't run; and it may only talk to this server.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
PICKED = set()        # files chosen in the native file picker this session (see kcc_path_problem)
OPEN_PATHS = set()    # single folders and files Convert files wrote to this session, when no "Save to" was set
ON_FOCUS = None       # set by the desktop window: bring it to the front
ON_SHUTDOWN = None    # set by the desktop window: close it
DESKTOP = None        # the desktop window's helpers (native dialogs), if running as an app
STARTED_VERSION = app_version()  # the code this process is actually running


# ------------------------------------------------------------------ jobs
class Job:
    _ids = itertools.count(1)       # next() is atomic, and requests arrive on several threads

    def __init__(self, title, fn):
        self.id = next(Job._ids)
        self.title, self.fn = title, fn
        self.status, self.done, self.total = "queued", 0, 0
        self.lines, self.cancelled = [], False
        self.started = self.finished = None
        self.steps, self.step, self.unit = [], "", ""
        self.series = ""
        self.skipped = []               # volumes left alone because their book was already made

    def begin(self, step, total, unit):
        self.step, self.total, self.done, self.unit = step, total, 0, unit

    def log(self, msg):
        self.lines.append(time.strftime("%H:%M:%S ") + str(msg))
        if len(self.lines) > 2000:
            self.lines = self.lines[-1500:]

    def sleep(self, seconds):
        """Wait, but stop waiting as soon as the job is cancelled. False if it was."""
        end = time.time() + seconds
        while time.time() < end:
            if self.cancelled:
                return False
            time.sleep(min(0.2, max(0.0, end - time.time())))
        return not self.cancelled

    @property
    def active(self):
        return self.status in ("queued", "running")

    def view(self, full=False):
        return {"id": self.id, "title": self.title, "series": self.series, "status": self.status,
                "done": self.done, "total": self.total, "unit": self.unit, "step": self.step,
                "skipped": self.skipped, "steps": self.steps, "volumes": getattr(self, "volumes", None),
                "lines": self.lines if full else self.lines[-6:],
                "out_dirs": getattr(self, "out_dirs", [])}


JOBS, Q = [], queue.Queue()


def run_job(job):
    if job.cancelled:
        job.status = "cancelled"
        return
    job.status, job.started = "running", time.time()
    try:
        job.fn(job)
        status = "cancelled" if job.cancelled else "done"
    except BaseException as e:  # noqa: BLE001  (a job must never take the worker down with it)
        if job.cancelled:            # stopping a conversion raises inside KCC's runner
            status = "cancelled"
        else:
            status = "error"
            job.log(f"ERROR: {net.explain(e) if isinstance(e, OSError) else e}")
            if not isinstance(e, (RuntimeError, OSError)):      # unexpected: keep where it happened
                job.log(traceback.format_exc(limit=3))
    if status == "cancelled":
        job.log("cancelled")
    job.step = ""
    job.finished = time.time()
    job.status = status              # last: the page reads the job as finished only when all of it is set


def worker():
    while True:
        run_job(Q.get())


def submit(title, fn):
    if updater.updating():           # the app is about to close and be replaced: nothing new starts now
        raise Refused(409, "An update is being installed. Try again when the app has opened again.")
    j = Job(title, fn)
    JOBS.append(j)
    done = [x for x in JOBS if not x.active]
    for old in done[:-100]:          # the list is kept for the Activity panel, not for ever
        JOBS.remove(old)
    Q.put(j)
    return j


def cancel_job(jid):
    for j in JOBS:
        if j.id == jid and j.active:
            j.cancelled = True
            if j.status == "queued":     # nothing to stop: show it as cancelled at once, the worker skips it
                j.status = "cancelled"
                j.log("cancelled")
            return True
    return False


# ------------------------------------------------------------------ series logic
def suggest_title(settings, wc_title, associated, md):
    """Prefer an existing library folder, then MangaDex English title, then weebcentral's."""
    cands = [wc_title] + (md or {}).get("english_titles", []) + associated
    root = Path(settings["library"])
    if root.is_dir():
        folders = {library.safe_name(f.name).lower(): f.name for f in root.iterdir() if f.is_dir()}
        for c in cands:
            hit = folders.get(library.safe_name(c).lower())
            if hit:
                return hit, True
    return (wc_title or (md or {}).get("english_titles", [None])[0] or ""), False


def suggest_authors(settings, wc_authors, md, family_first=False):
    """Authors for a series looked up for the first time. MangaDex writes names family name first, so those
    are turned round; a site's own names only when the site marks the family name (see metadata.western_name).
    `family_first` says the site's names are MangaDex's too."""
    names = []
    if md and (md.get("authors") or md.get("artists")):
        names, family_first = md["authors"] + md["artists"], True
    else:
        names = wc_authors
    if settings.get("swap_name_order", True):
        names = [metadata.western_name(n, family_first) for n in names]
    return metadata.join_authors(names)


def auto_mapping(settings, titles, md_id, max_chapter, source="auto", per_volume=None, unreachable=None):
    """-> (mapping, where it came from). `unreachable` (a list, if given) receives the names of the places
    that couldn't be reached: "no answer" is not "there is no volume list", and the caller says so."""
    unreachable = unreachable if unreachable is not None else []
    try:
        per_volume = max(1, int(float(per_volume or settings.get("per_volume_default", 5))))
    except (TypeError, ValueError):
        per_volume = 5
    results = {}
    if source in ("auto", "wikipedia"):
        try:
            m, pages = volumes.from_wikipedia(*titles)
            if m:
                results["wikipedia"] = (m, "Wikipedia: " + ", ".join(pages))
        except OSError as e:
            unreachable.append("Wikipedia")
            print("wikipedia unreachable", e)
        except Exception as e:
            print("wikipedia failed", e)
    if source in ("auto", "mangadex") and md_id:
        try:
            m = volumes.from_mangadex(metadata.mangadex_volumes(md_id))
            if m:
                results["mangadex"] = (m, "MangaDex aggregate")
        except OSError as e:
            unreachable.append("MangaDex")
            print("mangadex unreachable", e)
        except Exception as e:
            print("mangadex failed", e)
    if source in ("wikipedia", "mangadex") and source not in results and unreachable:
        raise Refused(502, f"{unreachable[0]} couldn't be reached. Check your internet connection and try again.")
    if source == "fixed" or (source == "auto" and not results) or source not in ("auto", "wikipedia", "mangadex"):
        results["fixed"] = (volumes.fixed(per_volume, max(max_chapter, per_volume)),
                            f"Fixed {per_volume} chapters per volume")
    if source != "auto" and source in results:
        m, label = results[source]
        return m, label
    if not results:
        return [], "none found"
    best = max(results.values(), key=lambda r: volumes.coverage(r[0]))
    return best


def plan(settings, st):
    """st: client series state -> assignment, volumes with names & local status."""
    chapters = st.get("chapters") or []
    mapping = st.get("mapping") or []
    if not st.get("id") and str(st.get("mapping_source") or "").startswith("Fixed"):
        # only on this computer, in made-up volumes of N chapters: the last one ends where the chapters end
        numbers = [c["number"] for c in chapters if c.get("number") is not None]
        if numbers:
            mapping = volumes.clip(mapping, max(numbers))
    chapters = volumes.number_prologues(chapters, mapping)       # "Prologue 3" is 0.03 in a list that counts so
    sdir = library.series_dir(settings, st["title"]) if st.get("title") else None
    local = library.scan_series(sdir) if sdir else {}
    # A volume kept as one folder of pages ("Volume 01/001.jpg"): it is volume 1, whatever the volume list
    # says about chapter numbers.
    overrides, flat_of = dict(st.get("overrides") or {}), {}
    for c in chapters:
        k = library.on_disk(local, sdir, c["name"]) if sdir else None
        if k and local[k].get("flat"):
            flat_of[c["name"]] = (library.volume_dir_number(local[k]["path"]), local[k]["volume_dir"])
            overrides[c["name"]] = flat_of[c["name"]][0]
    assignment, vols = volumes.assign(chapters, mapping, overrides,
                                      trailing=settings.get("include_trailing", True))
    claims, set_aside, aside_volumes = {}, [], []
    for name, (n, folder) in flat_of.items():
        claims.setdefault(n, []).append(name)
    for n, names in claims.items():            # judged by what the volume held before anything is taken out
        v = vols.get(n)
        if v and v["chapters"] == names and len(names) == 1:
            # the folder is the volume: whole, converted as it is, never reorganised
            v.update(flat=flat_of[names[0]][1], missing=[], complete=True)
            v.pop("trailing", None)
        else:
            # two such folders for one volume ("Volume 1 Chapter 1", "Volume 1 Chapter 2"), or one beside
            # the volume's chapter folders: which pages are the volume can't be told, so they are left
            # alone, in no book, and the page says so
            aside_volumes.append(n)
            for name in names:
                assignment[name] = None
                set_aside.append(name)
            if v:
                v["chapters"] = [c for c in v["chapters"] if c not in names]
    rips = {i["volume_dir"].casefold() for i in local.values() if i.get("flat")}
    held = library.books_holding(sdir) if sdir else {}      # chapters that now only exist inside a book
    ext = kcc.output_ext(settings.get("kcc_opts"))
    books = library.list_books(sdir) if sdir else []
    by_vol = {}                                             # books by the vNN in their name, as the Library counts them
    for b in books:
        if (n := book_volume(b)) is not None:
            by_vol.setdefault(n, []).append(b)
    made = library.made_from(sdir) if sdir else {}
    for v in vols.values():
        v["downloaded"] = sum(1 for c in v["chapters"] if library.on_disk(local, sdir, c))
        v["in_book"] = sum(1 for c in v["chapters"] if c in held and not library.on_disk(local, sdir, c))
        sfx = library.suffix_for(v)
        if 0 < v["downloaded"] < len(v["chapters"]):   # some of its chapters aren't here (yet)
            sfx = " (incomplete)"
        v["suffix"] = sfx
        v["folder"] = v.get("flat") or library.volume_folder(settings, v["volume"], sfx)
        if not v.get("flat") and v["folder"].casefold() in rips:
            # a folder of pages of the user's own already has that name: this volume's chapter folders
            # get a folder beside it, never inside it
            v["folder"] += " (chapters)"
        v["base"] = library.out_base(settings, st["title"], st.get("authors", ""), v["volume"], sfx, sdir=sdir)
        v["outputs"] = library.find_output(sdir, v["base"]) if sdir else []
        v["whole_books"] = []               # the complete book of a volume that now counts as incomplete
        if sdir and sfx == " (incomplete)":
            v["whole_books"] = library.find_output(sdir, library.out_base(
                settings, st["title"], st.get("authors", ""), v["volume"], "", sdir=sdir))
        if not v["outputs"] and by_vol.get(v["volume"]):
            # A book of this volume under another name (made without the authors, or by hand, or with a
            # note in its name) is this volume's book: making another would only add a duplicate. The
            # app's own book for the other state of the volume ("(incomplete)" or not) is not: that one
            # is replaced when the volume is converted.
            twin = library.out_base(settings, st["title"], st.get("authors", ""), v["volume"],
                                    "" if sfx else " (incomplete)", sdir=sdir)
            theirs = set(library.find_output(sdir, twin))
            v["outputs"] = [b for b in by_vol[v["volume"]] if b not in theirs]
        v["cbz"] = v["outputs"][0] if v["outputs"] else v["base"] + ext
        v["cbz_exists"] = bool(v["outputs"])
        # its book was made from fewer chapters than are here now: a book to make again
        rec = set().union(*(made.get(b, ()) for b in v["outputs"])) if v["outputs"] else set()
        v["stale"] = bool(rec) and any(c not in rec for c in v["chapters"] if library.on_disk(local, sdir, c))
        cp = library.cover_path(sdir, v["volume"]) if sdir else None
        v["has_cover"] = bool(cp and library.is_image_file(cp))
        v["thumb"] = None
        if not v["has_cover"]:
            first = next((local[k] for k in (library.on_disk(local, sdir, c) for c in v["chapters"]) if k), None)
            v["thumb"] = library.first_page(first["path"]) if first else None
    # keyed by folder name and by the chapter's own name: a folder can't be called "Chapter 1: Title?"
    where = {k: v["volume_dir"] for k, v in local.items()}
    paths_ = {k: v["path"] for k, v in local.items()}
    for c in chapters:
        k = library.on_disk(local, sdir, c["name"]) if sdir else None
        if k and c["name"] not in where:
            where[c["name"]], paths_[c["name"]] = local[k]["volume_dir"], local[k]["path"]
    starts = [m["start"] for m in volumes.clean_mapping(mapping)]
    uncovered = [c["name"] for c in chapters if assignment.get(c["name"]) is None and c.get("number") is not None
                 and c["name"] not in flat_of and starts and c["number"] < min(starts)]       # before the first volume the list knows
    return {"assignment": assignment, "volumes": list(vols.values()),
            "series_dir": str(sdir) if sdir else "", "uncovered": uncovered, "set_aside": set_aside, "aside_volumes": aside_volumes,
            "books": books,
            "local": where, "in_books": held, "local_paths": paths_}


BOOK_VOL_RE = re.compile(r"(?<![A-Za-z0-9])v(\d{1,4})(?![0-9])", re.I)
_BOOK_NOTE = r"(?:\s*\([^()]*\))*"       # "(incomplete)", "(digital)" ... after the number


def book_volume(name):
    """The volume a book file is, from the vNN in its name. The app writes "Title vNN - Authors.ext", and a
    title can hold a vNN of its own ("Area v51 v03 - A.cbz" is volume 3): the last one that stands right
    before " - " wins, then one that ends the name, then the first anywhere."""
    stem = BOOK_RE_EXT.sub("", str(name))
    all_ = list(BOOK_VOL_RE.finditer(stem))
    for tail in (_BOOK_NOTE + r"\s+-\s", _BOOK_NOTE + r"\s*$"):
        hits = [m for m in all_ if re.match(tail, stem[m.end():])]
        if hits:
            return int(hits[-1].group(1))
    return int(all_[0].group(1)) if all_ else None


BOOK_RE_EXT = re.compile(r"\.(cbz|epub|azw3|mobi|pdf|kepub\.epub)$", re.I)


def _ranges(nums):
    """[1,2,3,5,7,8] -> 'v1–3, v5, v7–8'"""
    out, nums = [], sorted(set(nums))
    i = 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        out.append(f"v{nums[i]}" + (f"–{nums[j]}" if j > i else ""))
        i = j + 1
    return ", ".join(out)


def series_status(settings, row):
    """What's done and what's missing for one library series, for its card in the Library."""
    d = Path(row["path"])
    books = library.list_books(d)
    book_vols = {n for b in books if (n := book_volume(b)) is not None}
    incomplete_books = {n for b in books if "(incomplete)" in b and (n := book_volume(b)) is not None}
    folder_vols = set()
    chaps = library.scan_series(d)
    aside = {Path(chaps[n]["path"]).name for n in library.left_out(chaps)}     # folders of pages that are in no book
    for x in d.iterdir():
        if x.is_dir() and x.name not in aside and (n := library.volume_dir_number(x)) is not None:
            folder_vols.add(n)
    st = library.load_series_state(d) or {}
    size = sum((d / b).stat().st_size for b in books)
    out = {"books": len(books), "size": size, "book_vols": sorted(book_vols), "known": False,
           "total": None, "missing": [], "not_converted": [], "incomplete": [], "partial": [],
           "outdated": [], "uncovered": 0}

    if st.get("chapters"):
        # linked series with its chapter list saved: compare against the site's volumes (in this folder,
        # whatever title was saved before the folder was renamed)
        pl = plan(settings, {**st, "title": library.series_title(settings, d, st.get("title"))})
        out["known"] = True
        vols = [v for v in pl["volumes"] if v["chapters"]]
        out["total"] = len(vols)
        for v in vols:
            n, have = v["volume"], v["cbz_exists"] or v["volume"] in book_vols
            whole = v["downloaded"] == len(v["chapters"])
            if v.get("stale"):
                out["outdated"].append(n)
            elif have and (v["suffix"] or n in incomplete_books):
                out["incomplete"].append(n)
            elif have:
                pass
            elif v["downloaded"] == 0:
                out["missing"].append(n)
            elif not whole:
                out["partial"].append(n)
            else:
                out["not_converted"].append(n)
        # an "(incomplete)" book whose volume is now finished on the site can be rebuilt
        out["can_finish"] = [v["volume"] for v in vols if v["volume"] in incomplete_books and not v["suffix"]
                             and v["downloaded"] == len(v["chapters"])]
        out["uncovered"] = len(pl["uncovered"])
    else:
        # only what's on disk: gaps in the volume numbers, and folders not converted yet
        seen = book_vols | folder_vols
        out["total"] = max(seen) if seen else None
        out["missing"] = [n for n in range(1, max(seen) + 1) if n not in seen] if seen else []
        out["not_converted"] = sorted(folder_vols - book_vols)
        out["incomplete"] = sorted(incomplete_books)
        out["can_finish"] = []

    # a book that was made from fewer chapters than its Volume folder holds now
    in_folder = {}
    for name, c in library.scan_series(d).items():
        if c.get("volume_dir") and (m := library._VOL_RE.match(c["volume_dir"])):
            in_folder.setdefault(int(m.group(1)), set()).add(name)
    for book, names in library.made_from(d, st).items():
        if (n := book_volume(book)) is not None and in_folder.get(n, set()) - names:
            out["outdated"].append(n)
    out["outdated"] = sorted(set(out["outdated"]))

    chips = []
    def chip(kind, text, title=""):
        chips.append({"kind": kind, "text": text, "title": title})
    m, nc, inc, part = out["missing"], out["not_converted"], out["incomplete"], out["partial"]
    new = (row.get("latest") or {}).get("new") or 0
    if m:
        chip("warn", f"{len(m)} volume{'s' * (len(m) > 1)} missing", "Missing: " + _ranges(m))
    if part:
        chip("warn", f"{len(part)} partly downloaded", _ranges(part))
    if nc:
        chip("info", f"{len(nc)} not converted", "Downloaded but no book yet: " + _ranges(nc))
    if inc:
        chip("warn", f"{len(inc)} incomplete", "Books missing chapters: " + _ranges(inc)
             + (f". Can be finished now: {_ranges(out['can_finish'])}" if out["can_finish"] else ""))
    old, unc = out["outdated"], out["uncovered"]
    if old:
        chip("warn", f"{len(old)} book{'s' * (len(old) > 1)} missing newer chapters",
             "Chapters arrived after these books were made. Make them again: " + _ranges(old))
    if unc:
        chip("warn", f"{unc} chapter{'s' * (unc != 1)} not covered by the volume list",
             "They come before the first volume the list knows, so they are in no book. "
             "Add those volumes in Advanced view, under Volume map.")
    if new:
        chip("new", f"{new} new chapter{'s' * (new > 1)}", (row.get("latest") or {}).get("newest") or "")
    if row.get("loose"):
        chip("info", f"{row['loose']} chapter{'s' * (row['loose'] != 1)} not in a volume yet",
             "Downloaded chapters not in a volume folder yet" if row.get("linked") else "Chapters not in a Volume folder yet")
    if not books and not folder_vols and not row.get("chapters"):
        state = "empty"
    elif chips:
        # loose chapters of a series that is only on this computer are what it is made of, not a problem
        state = "attention" if (m or part or inc or nc or old or unc or (row.get("loose") and row.get("linked"))) else "new"
    else:
        state = "complete"
        if out["known"] and out["total"]:
            chip("ok", f"Complete, {out['total']} volume{'s' * (out['total'] != 1)}")
        else:
            chip("ok", "No gaps", "Every volume up to the last one on disk has a book")
    if row.get("linked") and not out["known"]:
        chip("info", "Not checked yet", "Use Check all in the Library to compare with the site")
    out["state"], out["chips"] = state, chips
    return out


def library_rows(settings):
    rows = library.library_overview(settings)
    for r in rows:
        try:
            r["status"] = series_status(settings, r)
        except Exception as e:  # noqa: BLE001
            r["status"] = {"state": "unknown", "chips": [{"kind": "info", "text": "status unavailable", "title": str(e)}]}
    return rows


def incomplete_note(v, local, sdir=None):
    """Why a volume is incomplete, in words ('' if it isn't)."""
    why = []
    gone = [c for c in v["chapters"] if not library.on_disk(local, sdir, c)]
    if gone:
        why.append("not downloaded: " + ", ".join(gone))
    if v.get("missing"):
        why.append("not on the site: " + ", ".join(f"Chapter {fmt_num(n)}" for n in v["missing"]))
    if v.get("trailing"):
        why.append("the volume isn't finished yet (more chapters to come)")
    return "; ".join(why)


def fmt_num(n):
    return str(int(n)) if float(n).is_integer() else str(n)


def reading_order(chapters, names):
    """The chapters `names` of one volume in the order they are read: by chapter number, whatever order the
    list has them in. One without a number stays right after the chapter it follows in the list."""
    keyed, last = [], float("-inf")
    for i, c in enumerate(c for c in chapters if c["name"] in set(names)):
        if c.get("number") is not None:
            last = float(c["number"])
        keyed.append((last, i, c["name"]))
    out = [n for _, _, n in sorted(keyed)]
    return out + [n for n in names if n not in out]


def run_pipeline(settings, st, actions, selected_vols, selected_chapters, overwrite=False):
    title = st["title"]
    sdir = library.series_dir(settings, title)

    def fn(job):
        library.library_folder(settings)            # a library that isn't there is an error, not a folder to make
        sdir.mkdir(exist_ok=True)
        library.save_series_state(sdir, st)
        chapters = st.get("chapters") or []
        src_mod = sources.get(st.get("source"))
        failed = []                            # chapters that still failed after every retry
        if "download" in actions and st.get("source") not in sources.SOURCES:
            job.log("This series isn't linked to a site, so nothing was downloaded. Link it on the series page first.")
        elif "download" in actions and st.get("source") not in settings.get("sites", ()):
            job.log(f"{src_mod.NAME} is switched off, so nothing was downloaded. Turn it on in Settings, under Sites.")
        elif "download" in actions:
            todo = [c for c in chapters if c.get("id") and
                    (not selected_chapters or c["name"] in selected_chapters)]
            have = library.scan_series(sdir)
            todo = [c for c in todo if not library.on_disk(have, sdir, c["name"])]
            held = {} if overwrite else library.books_holding(sdir)
            if held and "convert" in actions:
                # A book made while its volume was incomplete, whose folder was deleted afterwards: when more
                # of that volume is here or on its way, the chapters inside the book are fetched again, so
                # the book can be remade whole. (Without this the new chapter would never get into a book.)
                wanted_vols = set(int(x) for x in selected_vols) if selected_vols else None
                ids = {c["name"] for c in chapters if c.get("id")}
                for v in plan(settings, st)["volumes"]:
                    if wanted_vols is not None and v["volume"] not in wanted_vols:
                        continue
                    inside = [c for c in v["chapters"] if c in held and not library.on_disk(have, sdir, c)]
                    more = [c for c in v["chapters"] if c not in inside and (library.on_disk(have, sdir, c) or c in ids)]
                    if inside and more and all(c in ids for c in inside):
                        job.log(f"v{v['volume']:02d} has chapters its book doesn't: getting the "
                                f"{len(inside)} already in that book again, to remake it whole")
                        for c in inside:
                            held.pop(c, None)
            if any(c["name"] in held for c in todo):           # their folders were deleted after converting
                n = sum(1 for c in todo if c["name"] in held)
                job.log(f"{n} chapter{'' if n == 1 else 's'} already in a book: not downloaded again")
                todo = [c for c in todo if c["name"] not in held]
            permanent = set()                                   # refused for good (too large, not a web address)
            job.begin("download", len(todo), "chapters")
            job.log(f"downloading {len(todo)} chapter{'' if len(todo) == 1 else 's'} from {src_mod.NAME} into {sdir}")

            def get(c, tries, waits):
                for attempt in range(tries):
                    if job.cancelled:
                        return False
                    try:
                        r = library.download_chapter(sdir, c, src_mod, settings.get("download_threads", 4),
                                                     cancel=lambda: job.cancelled, log=job.log)
                        job.log(f"{c['name']}: {r}")
                        if r == "cancelled":
                            return False
                        if r != "exists" and float(settings.get("request_delay") or 0) > 0:
                            job.sleep(float(settings["request_delay"]))
                        return True
                    except net.Refused as e:           # asking again gets the same answer
                        job.log(f"{c['name']}: {net.explain(e)} Not tried again.")
                        permanent.add(c["name"])
                        return False
                    except Exception as e:  # noqa: BLE001
                        if job.cancelled:
                            return False
                        job.log(f"{c['name']}: attempt {attempt + 1} of {tries} failed: {net.explain(e)}")
                        if attempt + 1 < tries and not job.sleep(waits[min(attempt, len(waits) - 1)]):
                            return False
                return False

            for c in todo:
                if job.cancelled:
                    return
                if not get(c, 3, [3, 10]):
                    failed.append(c)
                job.done += 1
            again = [c for c in failed if c["name"] not in permanent]
            if again and not job.cancelled:       # second pass, after a pause, for the ones that failed
                job.log(f"trying {len(again)} failed chapter{'' if len(again) == 1 else 's'} once more in 30 seconds")
                if job.sleep(30):
                    failed[:] = [c for c in failed if c["name"] in permanent or not get(c, 2, [15])]
            if job.cancelled:
                return
        p = plan(settings, st)
        vols = {v["volume"]: v for v in p["volumes"]}
        sel = set(int(x) for x in selected_vols) if selected_vols else set(vols)
        if "organize" in actions:
            job.begin("organize", 0, "")
            job.log("grouping chapters into volume folders")
            library.organise(settings, sdir, p["assignment"], vols, log=job.log)
        problems = []                          # volumes that were asked for and didn't become a book
        skipped = []                           # volumes whose book was already there
        if "convert" in actions:
            p = plan(settings, st)
            bad = {c["name"] for c in failed}
            wanted = [v for v in p["volumes"] if v["volume"] in sel and v["chapters"]]
            targets = [v for v in wanted if v["downloaded"]]
            for v in wanted:                   # nothing of it in a folder, and its book is there: nothing to do
                if not v["downloaded"] and v["outputs"]:
                    job.log(f"Skipped v{v['volume']:02d}: book already made ({v['outputs'][0]})")
                    skipped.append(v["volume"])
            if selected_vols:                  # chosen by name, with nothing of it here and no book either
                problems += [f"v{v['volume']:02d}: none of its chapters are on this computer" for v in wanted
                             if not v["downloaded"] and not v["outputs"] and not any(c in bad for c in v["chapters"])]
            job.begin("convert", len(targets), "volumes")
            for v in targets:
                if job.cancelled:
                    return
                missed = [c for c in v["chapters"] if c in bad]
                if missed:                     # don't make a book with holes in it; a rerun fills them in
                    job.log(f"skip v{v['volume']:02d}: {', '.join(missed)} didn't download")
                    problems.append(f"v{v['volume']:02d}: {', '.join(missed)} didn't download")
                    job.done += 1
                    continue
                src = sdir / v["folder"]
                if v.get("in_book"):           # some chapters are only inside its book, others are in a folder:
                    # a book made from the folder alone would replace the one that has the rest
                    job.log(f"skip v{v['volume']:02d}: {v['in_book']} of its chapters are only inside its book, "
                            f"{v['downloaded']} newer in a folder")
                    problems.append(f"v{v['volume']:02d}: its book is missing chapters that came later " + (
                        "(run Download and Convert together to remake it whole)" if st.get("id") else
                        "(the folders of the chapters inside it were deleted, so it can't be remade whole here: "
                        "put the new chapters in another volume)"))
                    job.done += 1
                    continue
                if v.get("whole_books") and not v["outputs"] and "download" not in actions and not overwrite:
                    # The site's list gained a chapter in this volume that isn't here: the book made when the
                    # volume was whole has everything that is on this computer. Keep it.
                    made_ = library.made_from(sdir)
                    rec = set().union(*(made_.get(b, ()) for b in v["whole_books"]))
                    if not rec or all(c in rec for c in v["chapters"] if c in p["local"]):
                        n = len(v["chapters"]) - v["downloaded"]
                        why = "has every chapter that is here" if rec else \
                            "was made as a complete volume (there is no record of what is in it, so it is kept)"
                        job.log(f"Skipped v{v['volume']:02d}: its book ({v['whole_books'][0]}) {why}. "
                                f"{n} newer chapter{'' if n == 1 else 's'} of this volume {'is' if n == 1 else 'are'}n't "
                                "downloaded yet: run Download and Convert together to add them.")
                        skipped.append(v["volume"])
                        job.done += 1
                        continue
                if v["outputs"] and v.get("stale") and not overwrite:
                    job.log(f"v{v['volume']:02d}: its book was made from fewer chapters than are here now: making it again")
                elif v["outputs"] and not overwrite:
                    job.log(f"Skipped v{v['volume']:02d}: book already made ({v['outputs'][0]})")
                    skipped.append(v["volume"])
                    job.done += 1
                    continue
                if not src.is_dir():
                    job.log(f"skip v{v['volume']:02d}: folder '{v['folder']}' not found. Run Organize first.")
                    problems.append(f"v{v['volume']:02d}: its folder '{v['folder']}' wasn't found (run Organize first)")
                    job.done += 1
                    continue
                cover = library.cover_for(sdir, v["volume"], log=job.log)
                job.log(f"converting {v['folder']} -> {v['base']}")
                book_title = f"{title} v{v['volume']:02d}"
                note = incomplete_note(v, library.scan_series(sdir), sdir)
                if note:                       # says so on the e-reader too, not just in the file name
                    book_title += " (incomplete)"
                    job.log(f"v{v['volume']:02d} is incomplete: {note}")
                info = None
                if settings.get("write_comicinfo", True):
                    a = st.get("authors") or ""
                    info = {"Series": title, "Title": f"Volume {v['volume']}" + (" (incomplete)" if note else ""),
                            "Volume": str(v["volume"]), "Writer": a.split(" & ")[0],
                            "Penciller": a.split(" & ")[-1],
                            "Manga": "YesAndRightToLeft" if settings["kcc_opts"].get("righttoleft") else "Yes",
                            "Web": st.get("url") or "", "LanguageISO": "en"}
                    if note:
                        info["Notes"] = "Incomplete volume: " + note
                # in reading order: the converter goes by folder names, which isn't always that
                order = reading_order(volumes.number_prologues(chapters, st.get("mapping") or []), v["chapters"])
                laid_out, staged = library.stage_volume(src, order, sdir, log=job.log, cover=cover, title=book_title)
                try:
                    files = kcc.convert(kcc.command(settings), laid_out, sdir / v["base"], settings["kcc_opts"],
                                        title=book_title, author=st.get("authors") or None,
                                        extra=settings.get("kcc_extra_args", ""), log=job.log,
                                        cancel=lambda: job.cancelled, comicinfo=info, replace=True)
                finally:
                    if staged:
                        import shutil
                        shutil.rmtree(staged, ignore_errors=True)
                job.log("wrote " + ", ".join(f.name for f in files))
                # Only now that the new book exists: a complete volume replaces its earlier '(incomplete)'
                # build (and the other way round), and a book in another format. A conversion that fails
                # or is cancelled leaves the book you had.
                written = {f.name for f in files}
                olds = []
                for sfx in ("", " (incomplete)"):
                    other = library.out_base(settings, title, st.get("authors", ""), v["volume"], sfx, sdir=sdir)
                    olds += library.find_output(sdir, other)
                if overwrite:                  # Replace existing books: also this volume's book under another name
                    olds += v["outputs"]
                elif v.get("stale"):
                    # A book that was behind its volume and has just been made again under a new name: the
                    # old file goes, if it is one the app itself made (it has a record of it). A book of
                    # this volume you put there yourself is never removed without Replace.
                    mine = library.made_from(sdir)
                    olds += [b for b in v["outputs"] if b in mine]
                for old in dict.fromkeys(olds):
                    if old not in written and (sdir / old).is_file():
                        job.log(f"removed the older book {old}")
                        (sdir / old).unlink()
                library.note_made(sdir, sorted(written), [c for c in v["chapters"] if c in p["local"]])
                if settings.get("delete_volume_folder_after_convert") and (v.get("flat") or library.is_rip(src)):
                    job.log(f"kept the folder '{v['folder']}': it is a volume of your own, not chapters the app put there")
                elif settings.get("delete_volume_folder_after_convert"):
                    import shutil
                    # remembered first, so these chapters count as "in a book", not as new or missing
                    library.note_in_books(sdir, [c for c in v["chapters"] if c in p["local"]], files[0].name)
                    shutil.rmtree(src, ignore_errors=True)
                job.done += 1
        job.step = ""
        if failed:
            names = ", ".join(c["name"] for c in failed[:8]) + (" …" if len(failed) > 8 else "")
            raise RuntimeError(f"{len(failed)} chapter{'' if len(failed) == 1 else 's'} couldn't be downloaded: {names}. "
                               "Try again later: finished chapters are kept and only these are fetched.")
        if problems:                           # some of what was asked for didn't happen: don't call it done
            n = len(problems)
            raise RuntimeError(f"{n} volume{'' if n == 1 else 's'} {'was' if n == 1 else 'were'}n't made into "
                               f"{'a book' if n == 1 else 'books'}: " + "; ".join(problems[:6]) + (" …" if n > 6 else ""))
        job.skipped = skipped
        job.log("finished")

    labels = {"download": "Download", "organize": "Organize", "convert": "Convert"}
    what = " + ".join(labels[a] for a in actions)
    vs = sorted({int(x) for x in selected_vols or []})
    if len(vs) == 1:                           # which volumes; the steps are shown beside it as chips
        what = f"Volume {vs[0]}"
    elif vs and vs == list(range(vs[0], vs[-1] + 1)):
        what = f"Volumes {vs[0]} to {vs[-1]}"
    elif vs:
        what = "Volumes " + (", ".join(map(str, vs)) if len(vs) <= 6 else f"{vs[0]} to {vs[-1]} ({len(vs)} of them)")
    j = submit(what, fn)
    j.series, j.steps = title, list(actions)
    j.volumes = vs or None                     # None: every volume of the series
    return j


def convert_files(settings, inputs, out_dir=None, opts=None, title=None, author=None):
    """KCC on any folders / CBZ / CBR / CB7 / PDF files, like KCC's own window."""
    opts = {**settings["kcc_opts"], **(opts or {})}

    def fn(job):
        import shutil
        import tempfile
        work = Path(tempfile.mkdtemp(prefix="kanzen-in-"))
        try:
            job.begin("convert", len(inputs), "files")
            items = [Path(x) for x in inputs]
            if opts.get("filefusion") and len(items) > 1:
                items = [items]          # KCC combines everything into one book
            for it in items:
                if job.cancelled:
                    return
                group = it if isinstance(it, list) else [it]
                srcs = [kcc.prepare_input(x, work, log=job.log) for x in group]
                first = group[0]
                dest = Path(out_dir) if out_dir else first.parent
                dest.mkdir(parents=True, exist_ok=True)
                base = first.name if first.is_dir() else first.stem
                if len(srcs) > 1:
                    args = kcc.build_args(opts, title, author, settings.get("kcc_extra_args", ""))
                    kcc.run(kcc.command(settings), args + ["-o", str(dest)] + [str(x) for x in srcs],
                            log=job.log, cancel=lambda: job.cancelled)
                else:
                    files = kcc.convert(kcc.command(settings), srcs[0], dest / library.safe_name(base), opts,
                                        title=title or base, author=author, extra=settings.get("kcc_extra_args", ""),
                                        log=job.log, cancel=lambda: job.cancelled, keep=inputs)
                    OPEN_PATHS.update(str(f) for f in files)
                    job.log("wrote " + ", ".join(str(f) for f in files))
                job.done += len(group)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        job.step = ""
        job.log("finished")

    j = submit(f"Convert {len(inputs)} item{'' if len(inputs) == 1 else 's'}", fn)
    j.series, j.steps = "Convert files", ["convert"]
    j.out_dirs = sorted({str(Path(out_dir) if out_dir else Path(x).parent) for x in inputs})
    return j


def check_updates(settings, folders=None):
    """Look up every followed series on its site and count chapters you don't have yet."""
    def fn(job):
        root = Path(settings["library"])
        if not root.is_dir():
            raise RuntimeError(f"The manga folder doesn't exist: {root}. Choose it in Settings.")
        if folders:
            dirs = [root / str(f) for f in folders if _inside(root / str(f), root) and (root / str(f)).is_dir()]
        else:
            dirs = [d for d in sorted(root.iterdir()) if d.is_dir()]
        linked = [(d, st) for d in dirs if (st := library.load_series_state(d)) and st.get("id")
                  and st.get("source") in sources.SOURCES]
        off = [d.name for d, st in linked if st["source"] not in settings.get("sites", ())]
        linked = [(d, st) for d, st in linked if st["source"] in settings.get("sites", ())]
        if off:                                # their site is switched off: say so rather than pass them by
            job.log(f"Not checked, because their site is switched off in Settings: {', '.join(off[:5])}"
                    + (" …" if len(off) > 5 else ""))
        job.begin("check", len(linked), "series")
        found, unreached = 0, []
        for d, st in linked:
            if job.cancelled:
                return
            try:
                chapters = sources.usable_names(sources.get(st["source"]).chapters(st["id"]))
                local = library.scan_series(d)
                held = library.books_holding(d, st)
                new = [c["name"] for c in chapters if not library.on_disk(local, d, c["name"]) and c["name"] not in held]
                st["chapters"] = chapters
                st["latest"] = {"online": len(chapters), "new": len(new), "checked": int(time.time()),
                                "newest": chapters[-1]["name"] if chapters else ""}
                library.save_series_state(d, st)
                found += bool(new)
                job.log(f"{d.name}: {len(new)} new" + (f" (up to {chapters[-1]['name']})" if new else ""))
            except Exception as e:  # noqa: BLE001
                job.log(f"{d.name}: couldn't check. {net.explain(e)}")
                unreached.append(d.name)
            job.done += 1
        job.step = ""
        if unreached:                          # some or all of it didn't happen: don't call it done
            n, names = len(unreached), ", ".join(unreached[:5]) + (" …" if len(unreached) > 5 else "")
            raise RuntimeError(("None of the series could be checked" if n == len(linked) else
                                f"{n} of {len(linked)} series couldn't be checked") + f": {names}. "
                               "Check your internet connection or try again later.")
        job.log(f"finished: {found} series with new chapters" if linked else
                "finished: nothing was checked" if off else "finished: no series is linked to a site yet")

    j = submit("Check for new chapters", fn)
    j.series, j.steps = "Library", ["check"]
    return j


def settings_view(s=None):
    """Settings as the page sees them: what's saved, plus what the app knows about itself."""
    s = s or library.load_settings()
    return {**s, "kcc_status": kcc.status(s), "desktop": DESKTOP is not None, "platform": paths.SYSTEM,
            "data_dir": str(paths.DATA_DIR), "app_version": paths.VERSION, "app_name": paths.APP_NAME,
            "first_run": library.first_run(), "library_exists": Path(s["library"]).is_dir()}


READ_ONLY = ("kcc_status", "desktop", "platform", "data_dir", "app_version", "app_name", "first_run", "library_exists")


def count_folders(p):
    """How many series folders a folder holds; None if it isn't there (or can't be read)."""
    try:
        return sum(1 for d in Path(p).iterdir() if d.is_dir() and not d.name.startswith("."))
    except (OSError, ValueError):
        return None


def setup_info(s):
    """What the first-run setup offers: HakuNeko's folder if there is one, else a folder in Documents."""
    haku = library.hakuneko_dir()
    default = library.default_library()
    current = s["library"] if library.settings_exist() else (haku or default)
    return {"hakuneko": haku, "default": default, "current": current,
            "found": {p: count_folders(p) for p in dict.fromkeys(x for x in (current, haku, default) if x)}}


def _inside(path, root):
    try:
        return Path(path).resolve().is_relative_to(Path(root).resolve())
    except (OSError, ValueError):
        return False


def series_folder(settings, title):
    """The folder of the series with this title, for requests that read or write inside it. A title with
    nothing usable in it would name the library itself: refused."""
    d, root = library.series_dir(settings, str(title or "")), Path(settings["library"])
    try:
        same = d.resolve() == root.resolve()
    except OSError:
        same = True
    if same or not _inside(d, root):
        raise Refused(400, "That isn't a series title.")
    return d


def can_open(settings, path):
    """May the page ask the system to open or reveal this path? Only folders, books and pictures that are
    inside the library or an output folder chosen this session: never a program."""
    try:
        p = Path(path).resolve()
    except (OSError, ValueError):
        return False
    if not p.exists():
        return False
    if not any(_inside(p, r) for r in [settings["library"], *OPEN_ROOTS]) and not any(_same_file(p, x) for x in OPEN_PATHS):
        return False
    return p.is_dir() or p.suffix.lower() in OPEN_DOCS


def book_allowed(settings, path):
    """May the page read or rewrite this book's info? Books in the library or in an output folder of this
    session, books Convert files just wrote, and a file the person picked in the system's file picker."""
    try:
        p = Path(path).resolve()
    except (OSError, ValueError):
        return False
    return (any(_inside(p, r) for r in [settings["library"], *OPEN_ROOTS])
            or any(_same_file(p, x) for x in [*OPEN_PATHS, *PICKED]))


NOT_YOUR_BOOK = "Book info can be edited for books in your library, or for a file you choose with the Choose button."


def _same_file(a, b):
    try:
        return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))
    except (OSError, ValueError):
        return False


def kcc_path_problem(new, current):
    """Why the page may not set this as the external converter ('' if it may). The program named here is
    started for every conversion, so the page can't point it at just anything: it must be an existing file
    called kcc... (kcc-c2e.exe, kcc_c2e.py), and in the app window it must also be a file the person chose
    in the system's file picker during this session. Clearing it, or leaving it as it is, is always fine."""
    if not new or new == current:
        return ""
    p = Path(new)
    if not p.is_file() or not re.match(r"(?i)^kcc[\w .()+-]*$", p.name):
        return "The converter program must be an existing file whose name starts with kcc (for example kcc-c2e.exe)."
    if DESKTOP is not None and not any(_same_file(p, x) for x in PICKED):
        return "Choose the converter program with Browse."
    return ""


class Refused(Exception):
    """A request that failed the checks in Handler._guard."""
    def __init__(self, code, error):
        super().__init__(error)
        self.code, self.error = code, error


IMG_RE = re.compile(r"\.(jpe?g|png|webp|gif|avif)$", re.I)


# ------------------------------------------------------------------ HTTP
class Handler(BaseHTTPRequestHandler):
    timeout = 60          # a caller that stops sending can't hold a thread for ever

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json", cache="no-store"):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            # other sites may not embed, frame or sniff anything served here
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", CSP)
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:      # the page went away (window closed, image no longer needed)
            pass

    def _length(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise Refused(400, "bad request") from None
        if n < 0 or n > MAX_BODY:
            raise Refused(413, "too large")
        return n

    def _body(self):
        try:
            body = json.loads(self.rfile.read(self._length()) or b"{}")
        except ValueError:
            raise Refused(400, "bad request") from None
        if not isinstance(body, dict):
            raise Refused(400, "bad request")
        return body

    def _own_hosts(self):
        port = self.server.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _guard(self, u, q):
        """Refuse anything that doesn't come from this app's own page (or a second launch of the app)."""
        hosts = self._own_hosts()
        if (self.headers.get("Host") or "").strip().lower() not in hosts:
            raise Refused(403, "bad host")          # DNS rebinding: a foreign name pointed at 127.0.0.1
        origin = self.headers.get("Origin")
        if origin is not None and origin.strip().lower() not in {"http://" + h for h in hosts}:
            raise Refused(403, "bad origin")        # a request made by another site's page
        if not u.path.startswith("/api/"):
            return
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise Refused(403, "bad origin")
        if self.command == "GET" and u.path in OPEN_GETS:
            return
        token = self.headers.get(TOKEN_HEADER)
        # places that can't set a header send it in the address instead: <img> pictures, and the
        # reading position saved with sendBeacon while the window closes
        if token is None and (self.command == "GET" or u.path == "/api/progress"):
            token = q.get("tk")
        if not hmac.compare_digest((token or "").encode(), TOKEN.encode()):
            raise Refused(403, "token")

    def _static(self, u):
        f = STATIC / (u.path.lstrip("/") or "index.html")
        if not f.resolve().is_relative_to(STATIC) or not f.is_file():
            return self._send(404, b"not found", "text/plain")
        data = f.read_bytes()
        if f.name == "index.html":      # the app's name; never the token: anything on this computer can ask for "/"
            data = (data.replace(b"%APP_NAME%", paths.APP_NAME.encode())
                    .replace(b"%APP_TAGLINE%", paths.APP_TAGLINE.encode("utf-8")))
        return self._send(200, data, mimetypes.guess_type(f.name)[0] or "text/plain")

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            self._guard(u, q)
            if not u.path.startswith("/api/"):
                return self._static(u)
            s = library.load_settings()
            if u.path == "/api/version":
                return self._send(200, {"version": STARTED_VERSION, "busy": any(j.status == "running" for j in JOBS)})
            if u.path == "/api/settings":
                return self._send(200, settings_view(s))
            if u.path == "/api/setup":
                if q.get("check"):          # the setup asks about the folder being typed: is it there, how many series
                    return self._send(200, {"found": {q["check"]: count_folders(q["check"])}})
                return self._send(200, setup_info(s))
            if u.path == "/api/update":     # is a newer build waiting? (installed app only; a Mac copy is only told)
                return self._send(200, updater.check(s))
            if u.path == "/api/notices":    # the licence and third-party notices, for Settings > About
                out = {}
                for key, name in (("license", "LICENSE"), ("notices", "THIRD_PARTY_NOTICES.md")):
                    try:
                        out[key] = (paths.APP_DIR / name).read_text(encoding="utf-8")
                    except OSError:
                        out[key] = ""
                return self._send(200, out)
            if u.path == "/api/kcc/schema":
                return self._send(200, {**kcc.schema(), "defaults": kcc.DEFAULT_OPTS})
            if u.path == "/api/pages":      # reader: the pages of one downloaded chapter
                d = Path(q.get("path", ""))
                if not _inside(d, s["library"]) or not d.is_dir():
                    return self._send(404, {"error": "chapter not found"})
                pages = library.chapter_pages(d)
                out = {"pages": pages}
                if q.get("sizes"):          # so the reader can lay pages out before the pictures arrive
                    out["sizes"] = [library.image_size(p) for p in pages]
                return self._send(200, out)
            if u.path == "/api/file":       # reader: one page image
                f = Path(q.get("path", ""))
                if not _inside(f, s["library"]) or not f.is_file() or not IMG_RE.search(f.name):
                    return self._send(404, b"", "text/plain")
                return self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "image/jpeg",
                                  cache="private, max-age=3600")     # pages don't change: keeps the reader smooth
            if u.path == "/api/meta":
                p = Path(q.get("path", ""))
                if p.suffix.lower() != ".cbz" or not p.is_file():
                    return self._send(400, {"error": "Choose a CBZ file."})
                if not book_allowed(s, p):
                    return self._send(403, {"error": NOT_YOUR_BOOK})
                try:
                    return self._send(200, kcc.read_comicinfo(p))
                except (OSError, ValueError, zipfile.BadZipFile):
                    return self._send(400, {"error": "That file isn't a readable CBZ."})
            if u.path == "/api/sources":            # every site Kanzen knows, and whether it is switched on
                return self._send(200, [dict(x, on=x["key"] in s["sites"]) for x in sources.listing()])
            if u.path == "/api/search":
                return self._send(200, search_sources(q.get("q", ""), q.get("source", "all"), q.get("skip"),
                                                      on=s["sites"]))
            if u.path == "/api/resolve":
                m, sid = sources.from_url(q.get("url", ""))
                if not m:
                    return self._send(400, {"error": "That isn't a series link from a site Kanzen knows."})
                site_on(s, m.KEY)
                return self._send(200, {"source": m.KEY, "id": sid})
            if u.path == "/api/img":   # cover proxy: some sites refuse images without their Referer
                m = sources.get(q.get("source"))
                url = q.get("url", "")
                if not net.public_https(url):  # a site's page named it: https and a public host only
                    return self._send(400, b"bad url", "text/plain")
                import hashlib
                cache = paths.DATA_DIR / "covers-cache" / (hashlib.sha1(url.encode()).hexdigest() + ".img")
                if cache.is_file():           # covers are kept, so the Library opens without the internet
                    return self._send(200, cache.read_bytes(), "image/jpeg")
                if m.KEY not in s["sites"]:   # its site is switched off: only covers already kept are shown
                    return self._send(404, b"", "text/plain")
                try:
                    data = fetch(url, headers=m.PAGE_HEADERS or {"Referer": m.HOME + "/"}, timeout=20, retries=2,
                                 limit=COVER_MAX, allow=net.public_https,
                                 **({"ua": TOOL_UA} if m.KEY == "mangadex" else {}))
                except OSError:
                    data = b""
                if not library.image_ext(data[:16]):          # offline, an error page, or far too large: no picture
                    return self._send(404, b"", "text/plain")
                cache.parent.mkdir(exist_ok=True)
                tmp = cache.with_name(f"{cache.name}.{threading.get_ident()}.tmp")
                tmp.write_bytes(data)                          # whole before it gets its name
                os.replace(tmp, cache)
                return self._send(200, data, "image/jpeg")
            if u.path == "/api/cover":
                p = library.cover_path(series_folder(s, q.get("title")), int(q["volume"]))
                if not p:                      # no cover of your own: an empty answer, which a picture treats as
                    return self._send(204, b"", "text/plain")      # missing without an error in the log
                return self._send(200, p.read_bytes(), mimetypes.guess_type(p.name)[0] or "image/jpeg")
            if u.path == "/api/mdcovers":
                return self._send(200, metadata.mangadex_covers(q["md_id"]) if q.get("md_id") else {})
            if u.path == "/api/series":
                return self._send(200, self.series_payload(s, q))
            if u.path == "/api/library":
                if not library.library_confirmed(s):     # the folder is only a suggestion so far: don't read it
                    return self._send(200, [])
                return self._send(200, library_rows(s))
            if u.path == "/api/readlist":     # a series' chapters on disk + where you stopped reading
                d = Path(s["library"]) / q.get("folder", "")
                if not q.get("folder") or not _inside(d, s["library"]) or not d.is_dir():
                    return self._send(404, {"error": "series not found"})
                return self._send(200, {"folder": d.name, "chapters": library.reading_list(d),
                                        "progress": library.get_progress(d.name),
                                        "reader": library.reader_prefs(d.name),
                                        "title": (library.load_series_state(d) or {}).get("title") or d.name})
            if u.path == "/api/jobs":
                return self._send(200, [j.view() for j in reversed(JOBS[-30:])])
            if u.path == "/api/job":
                j = next((j for j in JOBS if str(j.id) == q.get("id")), None)
                return self._send(200, j.view(full=True) if j else {})
            return self._send(404, {"error": "unknown endpoint"})
        except Refused as e:
            return self._send(e.code, {"error": e.error})
        except OSError as e:                 # the internet, a site, or a file that can't be read
            return self._send(502, {"error": net.explain(e)})
        except Exception as e:
            traceback.print_exc()
            return self._send(500, {"error": str(e) or type(e).__name__})

    def _drain(self):
        """Read what a refused request sent before answering: closing on unread data resets the connection,
        and the caller would see a network error instead of the refusal."""
        try:
            left = min(int(self.headers.get("Content-Length") or 0), 1024 * 1024)
            while left > 0:
                chunk = self.rfile.read(min(left, 65536))
                if not chunk:
                    break
                left -= len(chunk)
        except (ValueError, OSError):
            pass

    def _linger(self, seconds=2.0):
        """After refusing a body without reading it (413): finish sending, then take what the caller is still
        sending for a moment before closing. Closing with unread data in the socket resets the connection,
        and the caller would get a network error instead of the answer that was just sent."""
        import socket
        self.close_connection = True
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(0.25)
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                try:
                    if not self.connection.recv(65536):
                        break                    # the caller has read the answer and closed
                except TimeoutError:
                    continue
        except OSError:
            pass

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            try:
                self._guard(u, q)
            except Refused:
                self._drain()
                raise
            if u.path == "/api/cover/upload":   # raw image bytes in the body
                data = self.rfile.read(self._length())
                if not data:
                    return self._send(400, {"error": "empty file"})
                s = library.load_settings()
                try:
                    library.set_cover(series_folder(s, q.get("title")), int(q["volume"]), data, q.get("ext", ".jpg"))
                except ValueError as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200, {"ok": True})
            body = self._body()
            s = library.load_settings()
            if u.path == "/api/settings":
                for k in READ_ONLY:
                    body.pop(k, None)
                if "kcc_path" in body:
                    body["kcc_path"] = str(body["kcc_path"] or "").strip().strip('"')
                    why = kcc_path_problem(body["kcc_path"], s.get("kcc_path") or "")
                    if why:
                        return self._send(400, {"error": why})
                body.pop("library_set", None)
                if str(body.get("library") or "").strip():      # a folder was chosen: from now on it is the library
                    body["library_set"] = True
                if body.pop("create_library", False) and body.get("library"):   # the setup may make the folder
                    try:
                        Path(str(body["library"]).strip().strip('"')).mkdir(parents=True, exist_ok=True)
                    except OSError as e:
                        return self._send(400, {"error": f"Couldn't create that folder: {e.strerror or e}"})
                s = library.update_settings(body)
                net.configure(s.get("proxy"))
                return self._send(200, settings_view(s))
            if u.path == "/api/convert_files":
                ins = [str(x) for x in body.get("paths") or [] if isinstance(x, str) and x and Path(x).exists()]
                if not ins:
                    return self._send(400, {"error": "Add folders or files to convert first."})
                if not kcc.status(s)["ok"]:
                    return self._send(400, {"error": kcc.status(s)["detail"]})
                # Where the results go, so they can be shown afterwards. A "Save to" folder was chosen for that.
                # Without one, books land next to the originals, wherever those are (a whole drive, perhaps):
                # then only that one folder itself may be opened, and the books written there, not all it holds.
                if body.get("out_dir"):
                    OPEN_ROOTS.add(str(Path(body["out_dir"]).resolve()))
                else:
                    OPEN_PATHS.update(str(Path(x).parent.resolve()) for x in ins)
                j = convert_files(s, ins, body.get("out_dir") or None, body.get("opts"),
                                  body.get("title") or None, body.get("author") or None)
                return self._send(200, {"job": j.id})
            if u.path == "/api/updates":
                j = check_updates(s, body.get("folders"))
                return self._send(200, {"job": j.id})
            if u.path == "/api/meta":
                p = Path(str(body.get("path") or ""))
                if p.suffix.lower() != ".cbz" or not p.is_file():
                    return self._send(400, {"error": "Book info can only be saved into CBZ files."})
                if not book_allowed(s, p):
                    return self._send(403, {"error": NOT_YOUR_BOOK})
                kcc.write_comicinfo(p, body.get("fields") or {})
                return self._send(200, kcc.read_comicinfo(p))
            if u.path == "/api/progress":     # remember the page you're on
                folder = body.get("folder") or ""
                if not folder or not _inside(Path(s["library"]) / folder, s["library"]):
                    return self._send(400, {"error": "bad folder"})
                read = body.get("read") if isinstance(body.get("read"), dict) else None
                return self._send(200, library.set_progress(folder, body.get("chapter") or "",
                                                            body.get("page") or 0, body.get("pages") or 0, read))
            if u.path == "/api/readerprefs":  # how the reader is set up, remembered per series
                folder = str(body.get("folder") or "")
                if folder and not _inside(Path(s["library"]) / folder, s["library"]):
                    return self._send(400, {"error": "bad folder"})
                return self._send(200, library.set_reader_prefs(folder, body.get("view") or {}))
            if u.path == "/api/focus":
                if ON_FOCUS:
                    ON_FOCUS()
                return self._send(200, {"ok": True, "desktop": ON_FOCUS is not None})
            if u.path == "/api/fullscreen":  # the app window has no browser fullscreen of its own
                if DESKTOP is None:
                    return self._send(200, {"ok": False})
                return self._send(200, {"ok": True, "fullscreen": DESKTOP.fullscreen(body.get("on"))})
            if u.path == "/api/dialog":     # native file/folder pickers (desktop app only)
                if DESKTOP is None:
                    return self._send(200, {"paths": None})
                got = DESKTOP.dialog(body.get("kind", "folder"), body.get("multiple", False),
                                     body.get("types"), body.get("start"))
                if body.get("kind") == "file":
                    PICKED.update(str(x) for x in got or [])
                return self._send(200, {"paths": got})
            if u.path == "/api/openurl":
                import webbrowser
                if str(body.get("url", "")).startswith(("https://", "http://")):
                    webbrowser.open(body["url"])
                return self._send(200, {"ok": True})
            if u.path == "/api/mapping":
                titles = [t for t in body.get("titles", []) if t]
                down, md_id = [], body.get("md_id")
                if body.get("lookup") and not md_id and titles and body.get("source", "auto") == "auto":
                    # a series that is only on this computer: find it on MangaDex by its title first, for
                    # MangaDex's own volume list and the other titles Wikipedia may know it by
                    md = metadata.mangadex_lookup(titles[0], unreachable=down)
                    if md:
                        md_id = md["id"]
                        titles += [t for t in md["english_titles"] if t not in titles]
                m, label = auto_mapping(s, titles, md_id, float(body.get("max_chapter") or 1),
                                        body.get("source", "auto"), body.get("per_volume"), unreachable=down)
                down = list(dict.fromkeys(down))
                # nothing could be looked up, so this is a stand-in: the page says so and doesn't save it
                stand_in = bool(down) and body.get("source", "auto") == "auto" and label.startswith("Fixed")
                return self._send(200, {"mapping": m, "source": label, "unreachable": down, "provisional": stand_in,
                                        "md_id": md_id})
            if u.path == "/api/plan":
                try:
                    return self._send(200, plan(s, body))
                except FileNotFoundError:   # a folder was being moved (Organize) while it was read: look again
                    time.sleep(0.3)
                    return self._send(200, plan(s, body))
            if u.path == "/api/run":
                st = body.get("state") if isinstance(body.get("state"), dict) else {}
                actions = [a for a in ("download", "organize", "convert") if a in (body.get("actions") or [])]
                if not library.safe_name(st.get("title") or ""):
                    return self._send(400, {"error": "The series needs a title first."})
                if not actions:
                    return self._send(400, {"error": "Pick at least one step."})
                if body.get("volumes") is not None and not body["volumes"]:     # [] is not "all of them"
                    return self._send(400, {"error": "Pick at least one volume."})
                if "convert" in actions and not kcc.status(s)["ok"]:
                    return self._send(400, {"error": kcc.status(s)["detail"]})
                j = run_pipeline(s, st, actions, body.get("volumes"),
                                 body.get("chapters"), bool(body.get("overwrite", False)))
                return self._send(200, {"job": j.id})
            if u.path == "/api/cover/remove":
                library.remove_cover(series_folder(s, body.get("title")), int(body["volume"]))
                return self._send(200, {"ok": True})
            if u.path == "/api/cover/mangadex":   # save MangaDex's cover for one or more volumes
                sdir = series_folder(s, body.get("title"))
                covers = metadata.mangadex_covers(body["md_id"])
                done = []
                for v in body.get("volumes") or list(covers):
                    url = covers.get(int(v))
                    cur = library.cover_path(sdir, int(v))
                    broken = cur and not library.is_image_file(cur)
                    if url and (body.get("replace") or not cur or broken):
                        library.set_cover(sdir, int(v), fetch(url, timeout=60, ua=TOOL_UA, allow=net.public_https),
                                          Path(url).suffix)
                        done.append(int(v))
                return self._send(200, {"saved": done, "available": sorted(covers)})
            if u.path == "/api/update":     # restart into the newer build
                if any(j.status in ("running", "queued") for j in JOBS):
                    return self._send(409, {"error": "Wait for downloads and conversions to finish first."})
                try:
                    new = updater.apply(s, busy=lambda: any(j.status in ("running", "queued") for j in JOBS))
                except RuntimeError as e:
                    return self._send(400, {"error": str(e)})
                self._send(200, {"ok": True, "updating_to": new})
                threading.Thread(target=stop, daemon=True).start()
                return
            if u.path == "/api/shutdown":   # a newer copy of the app is taking over
                if any(j.status in ("running", "queued") for j in JOBS):
                    return self._send(409, {"error": "busy"})
                self._send(200, {"ok": True})
                threading.Thread(target=stop, daemon=True).start()
                return
            if u.path == "/api/jobs/clear":
                JOBS[:] = [j for j in JOBS if j.active]
                return self._send(200, {"ok": True})
            if u.path == "/api/cancel":
                return self._send(200, {"ok": cancel_job(body.get("id"))})
            if u.path == "/api/open":
                if not can_open(s, body.get("path") or ""):
                    return self._send(403, {"error": "Only folders, books and pictures in your library can be opened."})
                paths.open_path(Path(body["path"]).resolve(), reveal=bool(body.get("reveal")))
                return self._send(200, {"ok": True})
            return self._send(404, {"error": "unknown endpoint"})
        except Refused as e:
            self._send(e.code, {"error": e.error})
            if e.code == 413:                # its body was never read: see _linger
                self._linger()
            return None
        except OSError as e:                 # the internet, a site, or a file that can't be read
            return self._send(502, {"error": net.explain(e)})
        except Exception as e:
            traceback.print_exc()
            return self._send(500, {"error": str(e) or type(e).__name__})

    def offline_series(self, s, folder):
        """A library series from what's on disk and what was saved last time: no internet needed."""
        sdir = Path(s["library"]) / folder
        if not _inside(sdir, s["library"]) or not sdir.is_dir():
            raise Refused(404, "That series isn't in your library.")
        saved = library.load_series_state(sdir) or {}
        linked = bool(saved.get("id")) and saved.get("source") in sources.SOURCES
        mapping, msrc = saved.get("mapping"), saved.get("mapping_source") or ""
        if not mapping:
            mapping, msrc = library.local_mapping(sdir), "your volume folders"
        title = library.series_title(s, sdir, saved.get("title"))
        return {"source": saved["source"] if linked else "local", "id": saved.get("id") if linked else None,
                "url": saved.get("url") or "", "title": title, "folder": folder, "folder_exists": True, "offline": True,
                "configured": bool(saved), "authors": saved.get("authors") or "",
                "chapters": library.merged_chapters(saved, sdir), "md": None, "md_id": saved.get("md_id"),
                "associated": [], "status": "", "year": None,
                "cover": "" if library.cover_path(sdir, 1) else saved.get("cover", ""),
                "saved": {**saved, "mapping": mapping, "mapping_source": msrc},
                "title_candidates": [title], "progress": library.get_progress(folder),
                "reader": library.reader_prefs(folder)}

    def series_payload(self, s, q):
        """Series from a site (?source=&id= or ?url=) or from a local folder (?folder=)."""
        saved = sdir = None
        if q.get("url"):
            m, sid = sources.from_url(q["url"])
            if not m:
                raise Refused(400, "That isn't a series link from a supported site.")
            q = {"source": m.KEY, "id": sid}
        if q.get("folder") and q.get("online") != "1":
            return self.offline_series(s, q["folder"])
        if q.get("folder"):
            sdir = Path(s["library"]) / q["folder"]
            if not _inside(sdir, s["library"]) or not sdir.is_dir():
                raise Refused(404, "That series isn't in your library.")
            saved = library.load_series_state(sdir) or {}
            if not saved.get("id") or saved.get("source") not in sources.SOURCES:
                chapters = library.local_chapters(sdir)
                md = metadata.mangadex_lookup(q["folder"])
                return {"source": "local", "id": None, "title": q["folder"], "folder_exists": True,
                        "authors": saved.get("authors") or suggest_authors(s, [], md),
                        "chapters": chapters, "md": md, "associated": [], "status": "",
                        "cover": saved.get("cover", ""), "saved": saved,
                        "title_candidates": [q["folder"]] + (md or {}).get("english_titles", [])}
            q = {"source": saved["source"], "id": saved["id"]}
        site_on(s, q.get("source"))
        src = sources.get(q.get("source"))
        info = src.series_info(q["id"])
        chapters = sources.usable_names(src.chapters(q["id"]))
        md = metadata.mangadex_lookup(info["title"], *info["associated"])
        title, exists = suggest_title(s, info["title"], info["associated"], md)
        if saved is None:
            saved = library.load_series_state(library.series_dir(s, title)) or {}
        elif sdir is not None:               # opened from its folder: that folder is the series, whatever it is called now
            saved = {**saved, "title": library.series_title(s, sdir, saved.get("title"))}
            exists = True
        return {"source": src.KEY, "source_name": src.NAME, "id": info["id"], "url": info["url"],
                "title": saved.get("title") or title, "folder_exists": exists,
                "authors": saved.get("authors") or suggest_authors(s, info["authors"], md, src.KEY == "mangadex"),
                "chapters": chapters, "md": md, "associated": info["associated"],
                "status": info["status"], "year": info["year"], "cover": info["cover"], "saved": saved,
                "configured": bool(saved), "md_id": (md or {}).get("id") or saved.get("md_id"),
                "progress": library.get_progress(library.series_dir(s, saved.get("title") or title).name),
                "title_candidates": list(dict.fromkeys([title, info["title"]] + (md or {}).get("english_titles", [])
                                                       + info["associated"]))}


def site_on(s, key):
    """Refuse a site the person hasn't switched on: Kanzen searches and downloads only on the sites they chose."""
    if key not in s.get("sites", ()):
        name = sources.SOURCES[key].NAME if key in sources.SOURCES else "That site"
        raise Refused(403, f"{name} is switched off. Turn it on in Settings, under Sites.")


def search_sources(query, key, skip=None, on=None):
    """Search one site, or every site at once with key='all' (errors are reported per site). `skip` leaves
    one site out of 'all': the one that was just tried by itself and didn't answer. `on` is the sites
    switched on (None: all of them); with none on there is nothing to search."""
    on = list(sources.SOURCES) if on is None else on
    if key != "all":
        site_on({"sites": on}, key)
    keys = [k for k in sources.SOURCES if k != skip and k in on] if key == "all" else [key]
    if not keys:
        if not on:
            raise Refused(403, "No download sites are switched on. Choose some in Settings, under Sites.")
        return {"results": [], "errors": []}

    def one(k):
        try:
            return [dict(r, source=k) for r in sources.get(k).search(query)], None
        except Exception as e:
            return [], f"{sources.get(k).NAME}: {net.explain(e)}"
    with ThreadPoolExecutor(len(keys)) as ex:
        res = list(ex.map(one, keys))
    if len(keys) == 1 and res[0][1]:
        raise Refused(502, res[0][1])
    return {"results": [r for rs, _ in res for r in rs], "errors": [e for _, e in res if e]}


class AppServer(ThreadingHTTPServer):
    # Never share the port: on Windows SO_REUSEADDR lets a second copy bind the same port, and the
    # older copy keeps answering with old code.
    allow_reuse_address = False

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def _running_file(port):
    return paths.DATA_DIR / f"running-{port}.json"


def _other_headers(url):
    """Headers for talking to the copy that already runs on this port: its token, which it left in the
    settings folder (readable by this user's programs only, not by web pages)."""
    h = {"Content-Type": "application/json"}
    try:
        port = urllib.parse.urlparse(url).port
        h[TOKEN_HEADER] = json.loads(_running_file(port).read_text(encoding="utf-8"))["token"]
    except (OSError, ValueError, KeyError, TypeError):
        pass                            # an older version (no token needed), or not our copy
    return h


def page_url(url, ours=True):
    """The address to open the page at: the token rides in the fragment, which is never sent to a server and
    which the page removes from the address as it loads. `ours=False` is for the copy already running on this
    port, whose token is in this user's settings folder."""
    token = TOKEN if ours else _other_headers(url).get(TOKEN_HEADER)
    return url + ("#tk=" + urllib.parse.quote(token, safe="") if token else "")


def _take_over(url):
    """Another copy owns the port. Same version: reuse it. Older: ask it to quit. Not ours: 'foreign'."""
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(url + "api/version", timeout=3) as r:
            other = json.loads(r.read())
    except Exception:  # noqa: BLE001
        return "foreign"
    if other.get("version") == STARTED_VERSION:
        return "reuse"
    try:
        req = urllib.request.Request(url + "api/shutdown", data=b"{}", method="POST", headers=_other_headers(url))
        urllib.request.urlopen(req, timeout=3).read()
    except urllib.error.HTTPError as e:
        if e.code == 409:
            return "busy"
        if e.code == 403:               # a copy using another settings folder: leave it alone
            return "foreign"
    except Exception:  # noqa: BLE001
        pass
    return "retry"


def focus_other(url):
    """Ask the copy that is already running to show its window. True if it did."""
    import urllib.request
    try:
        req = urllib.request.Request(url + "api/focus", data=b"{}", method="POST", headers=_other_headers(url))
        with urllib.request.urlopen(req, timeout=3) as r:
            return bool(json.loads(r.read()).get("desktop"))
    except Exception:  # noqa: BLE001
        return False


def start(port=8765):
    """Bind the local server and serve in the background.

    Returns (status, url): 'started', 'reuse' (same version already running), or 'busy' (an older copy is
    in the middle of a job). Another program on the port makes us pick a free port instead.
    """
    global SERVER
    url = f"http://127.0.0.1:{port}/"
    for attempt in range(12):
        try:
            SERVER = AppServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            what = _take_over(url) if attempt == 0 else "retry"
            if what in ("reuse", "busy"):
                return what, url
            if what == "foreign":
                port = 0
                url = None
                continue
            time.sleep(0.5)
    else:
        raise RuntimeError(f"port {port} stays in use")
    url = f"http://127.0.0.1:{SERVER.server_address[1]}/"
    try:                                # lets a second launch prove it is this app (see _other_headers)
        f = _running_file(SERVER.server_address[1])
        f.write_text(json.dumps({"token": TOKEN, "pid": os.getpid()}), encoding="utf-8")
    except OSError:
        pass
    s = library.load_settings()
    net.configure(s.get("proxy"))
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=SERVER.serve_forever, daemon=True).start()
    threading.Thread(target=kcc.sweep_temp, daemon=True).start()     # work folders a crash left behind
    return "started", url


def forget_running():
    if SERVER:
        try:
            _running_file(SERVER.server_address[1]).unlink()
        except OSError:
            pass


def stop():
    for j in JOBS:
        j.cancelled = True
    kcc.kill_all()                      # a conversion left running would go on unseen after the app closes
    if SERVER:
        forget_running()
        SERVER.shutdown()
    if ON_SHUTDOWN:
        ON_SHUTDOWN()
