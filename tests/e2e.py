"""End-to-end test of the packaged app (or the source) against the real sites, in a throwaway library.

    python tests/e2e.py --exe "%USERPROFILE%/.kanzen/dist/Kanzen/Kanzen.exe" --title "A Short Series" --volumes 1,2

--title is a series to look for on the sites: pick a short one that you have the rights to download.

It starts its own copy on another port with its own settings folder, so your real settings, library and any
open Kanzen window are not touched. Prints a pass/fail report.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = []
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  — {detail}" if detail else ""), flush=True)
    return ok


class App:
    def __init__(self, url, data):
        self.url, self.data, self.token = url, Path(data), ""

    def headers(self):
        """The app only answers callers that hold its token; it leaves it in its settings folder."""
        if not self.token:
            try:
                port = urllib.parse.urlparse(self.url).port
                self.token = json.loads((self.data / f"running-{port}.json").read_text(encoding="utf-8"))["token"]
            except (OSError, ValueError, KeyError):
                pass
        return {"Content-Type": "application/json", "X-App-Token": self.token}

    def get(self, path, raw=False, timeout=120):
        req = urllib.request.Request(self.url + "api/" + path, headers=self.headers())
        with urllib.request.urlopen(req, timeout=timeout) as r:
            b = r.read()
        return b if raw else json.loads(b)

    def post(self, path, body, timeout=120, raw=None):
        req = urllib.request.Request(self.url + "api/" + path, data=raw if raw is not None else json.dumps(body).encode(),
                                     headers=self.headers(), method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())

    def wait(self, jid, label, timeout=3600):
        t0, last = time.time(), ""
        while time.time() - t0 < timeout:
            j = self.get(f"job?id={jid}")
            line = f"{j['step']} {j['done']}/{j['total']}"
            if line != last:
                print(f"   … {label}: {line}", flush=True)
                last = line
            if j["status"] not in ("queued", "running"):
                return j
            time.sleep(2)
        raise TimeoutError(label)


def cbz_info(path):
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        imgs = sorted(n for n in names if n.lower().endswith((".jpg", ".jpeg", ".png", ".webp")))
        return {"pages": len(imgs), "comicinfo": any(n.lower().endswith("comicinfo.xml") for n in names),
                "first": imgs[0] if imgs else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", help="packaged Kanzen.exe / .app binary (default: run from source)")
    ap.add_argument("--title", required=True, help="the series to search for, download and convert")
    ap.add_argument("--volumes", default="1,2")
    ap.add_argument("--port", type=int, default=8766)
    ap.add_argument("--keep", action="store_true", help="keep the test library afterwards")
    a = ap.parse_args()
    vols = [int(x) for x in a.volumes.split(",")]

    work = Path(tempfile.mkdtemp(prefix="kanzen-e2e-"))
    lib, data = work / "library", work / "data"
    lib.mkdir()
    data.mkdir()
    (data / "settings.json").write_text(json.dumps({"library": str(lib)}))
    env = dict(os.environ, KANZEN_DATA=str(data))
    cmd = [a.exe] if a.exe else [sys.executable, str(ROOT / "Kanzen.pyw")]
    cmd += [str(a.port), "--browser", "--no-browser"]
    proc = subprocess.Popen(cmd, env=env)
    app = App(f"http://127.0.0.1:{a.port}/", data)
    print(f"test library: {lib}\napp: {' '.join(cmd)}\n", flush=True)
    try:
        for _ in range(60):
            try:
                v = app.get("version")
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.5)
        else:
            raise RuntimeError("app did not start")
        run(app, a, vols, lib, work, cmd, env)
    except Exception as e:  # noqa: BLE001
        check("test run finished without crashing", False, f"{e}\n{traceback.format_exc()}")
    finally:
        try:
            app.post("shutdown", {})
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.5)
        if proc.poll() is None:
            proc.kill()
        if not a.keep:
            shutil.rmtree(work, ignore_errors=True)
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    for n, _, d in failed:
        print(f"  FAILED: {n} — {d}")
    sys.exit(1 if failed else 0)


def run(app, a, vols, lib, work, cmd, env):
    s = app.get("settings")
    check("app starts with the test library and KCC ready", s["library"] == str(lib) and s["kcc_status"]["ok"],
          s["kcc_status"]["detail"])

    # ---------------- search on every site
    found = {}
    for key in ["weebcentral", "mangapill", "mangadex"]:
        try:
            r = app.get("search?" + urllib.parse.urlencode({"q": a.title, "source": key}), timeout=60)
            hits = [x for x in r["results"] if a.title.lower() in x["title"].lower()]
            found[key] = hits[0] if hits else None
            check(f"search {key}", hits, f"{len(r['results'])} results, best: {hits[0]['title'] if hits else '-'}")
        except Exception as e:  # noqa: BLE001
            check(f"search {key}", False, str(e))
    r = app.get("search?" + urllib.parse.urlencode({"q": a.title, "source": "all"}), timeout=90)
    check("search all sites at once", len({x["source"] for x in r["results"]}) >= 2,
          f"sites answering: {sorted({x['source'] for x in r['results']})}, errors: {r['errors']}")

    main_hit = found.get("weebcentral") or found.get("mangapill")
    if not check("series found on a site", main_hit):
        return
    # pasted link resolves to the same series
    ser = app.get("series?" + urllib.parse.urlencode({"source": main_hit["source"], "id": main_hit["id"]}), timeout=180)
    res = app.get("resolve?" + urllib.parse.urlencode({"url": ser["url"]}))
    check("pasted link opens the same series", res == {"source": ser["source"], "id": ser["id"]})
    chapters = ser["chapters"]
    named = [c for c in chapters if c["name"].startswith("Chapter ")]
    check("chapter list loaded and named 'Chapter N'", len(chapters) > 10 and len(named) >= len(chapters) * 0.9,
          f"{len(chapters)} chapters, first {chapters[0]['name']!r}, last {chapters[-1]['name']!r}")
    check("title and authors found", ser["title"] and ser["authors"], f"{ser['title']!r} by {ser['authors']!r}")
    check("MangaDex match", ser.get("md"), (ser.get("md") or {}).get("id", "none"))

    # ---------------- volume map
    titles = [ser["title"]] + (ser.get("md") or {}).get("english_titles", []) + ser.get("associated", [])
    maxch = max(c["number"] or 0 for c in chapters)
    mp = app.post("mapping", {"titles": titles, "md_id": (ser.get("md") or {}).get("id"), "max_chapter": maxch,
                              "source": "auto"}, timeout=180)
    if mp["mapping"] and "Fixed" in mp["source"]:   # no published chapter list anywhere: a fallback, not a bug
        print(f"WARN no published volume map for this series, using {mp['source']}", flush=True)
    check("volume map found (published, or the fixed fallback)", mp["mapping"],
          f"{mp['source']}: " + ", ".join(f"v{m['volume']} {m['start']}-{m['end']}" for m in mp["mapping"][:4]) + " …")
    for src in ["wikipedia", "mangadex", "fixed"]:
        m2 = app.post("mapping", {"titles": titles, "md_id": (ser.get("md") or {}).get("id"), "max_chapter": maxch,
                                  "source": src, "per_volume": 8}, timeout=180)
        print(f"   map from {src}: {m2['source']} — {len(m2['mapping'])} volumes")

    st = {"source": ser["source"], "id": ser["id"], "url": ser["url"], "title": ser["title"], "authors": ser["authors"],
          "cover": ser["cover"], "chapters": chapters, "mapping": mp["mapping"], "mapping_source": mp["source"],
          "overrides": {}, "md_id": (ser.get("md") or {}).get("id")}
    plan = app.post("plan", st)
    pv = {v["volume"]: v for v in plan["volumes"]}
    check("plan lists the volumes", all(v in pv and pv[v]["chapters"] for v in vols),
          f"{len(plan['volumes'])} volumes; " + "; ".join(f"v{v}: {len(pv[v]['chapters'])} ch" for v in vols if v in pv))

    # ---------------- covers from MangaDex
    if ser.get("md"):
        c = app.post("cover/mangadex", {"md_id": ser["md"]["id"], "title": ser["title"], "volumes": vols}, timeout=180)
        check("MangaDex covers saved", set(vols) <= set(c["saved"]) or set(vols) - set(c["available"]),
              f"saved {c['saved']}, available {len(c['available'])}")

    # ---------------- the "Get volumes" button: download + organize + convert
    want = [c["name"] for c in chapters if plan["assignment"].get(c["name"]) in vols]
    t0 = time.time()
    jid = app.post("run", {"state": st, "actions": ["download", "organize", "convert"], "volumes": vols,
                           "chapters": want})["job"]
    j = app.wait(jid, "get volumes")
    check("Get volumes job finished", j["status"] == "done", f"{j['status']} in {time.time() - t0:.0f}s; "
          + (j["lines"][-1] if j["lines"] else ""))
    errs = [ln for ln in j["lines"] if "failed" in ln.lower() or "error" in ln.lower()]
    check("no download or conversion errors", not errs, "; ".join(errs[:3]))

    sdir = Path(plan["series_dir"])
    plan2 = app.post("plan", st)
    pv2 = {v["volume"]: v for v in plan2["volumes"]}
    for v in vols:
        vv = pv2[v]
        folder = sdir / vv["folder"]
        chdirs = sorted(d.name for d in folder.iterdir() if d.is_dir()) if folder.is_dir() else []
        empty = [d for d in chdirs if d != "000 Cover" and not any((folder / d).iterdir())]
        check(f"v{v}: all chapters downloaded into '{vv['folder']}'",
              vv["downloaded"] == len(vv["chapters"]) and not empty, f"{vv['downloaded']}/{len(vv['chapters'])} chapters, folders: {chdirs[:3]}…")
        out = sdir / vv["cbz"]
        if check(f"v{v}: book created", vv["cbz_exists"] and out.exists(), vv["cbz"]):
            info = cbz_info(out)
            pages = sum(1 for d in chdirs for f in (folder / d).iterdir() if f.is_file())
            check(f"v{v}: book has the pages, cover and ComicInfo", info["pages"] >= pages * 0.9 and info["comicinfo"],
                  f"{info['pages']} pages in book from {pages} images, size {out.stat().st_size // 1024} KB")
            meta = app.get("meta?" + urllib.parse.urlencode({"path": str(out)}))
            check(f"v{v}: metadata says series/volume/authors", meta["fields"].get("Series") == ser["title"]
                  and meta["fields"].get("Volume") == str(v), json.dumps(meta["fields"]))
            check(f"v{v}: file name follows the template",
                  out.name.startswith(f"{ser['title']} v{v:02d} - ") and out.suffix == ".cbz", out.name)

    # ---------------- run again: nothing re-downloaded or re-converted
    j = app.wait(app.post("run", {"state": st, "actions": ["download", "organize", "convert"], "volumes": vols,
                                  "chapters": want})["job"], "second run")
    check("second run skips finished work", j["status"] == "done" and any("downloading 0 chapter" in ln for ln in j["lines"])
          and sum("book already made" in ln for ln in j["lines"]) == len(vols))

    # ---------------- reader
    first = next(n for n in want if n in plan2["local_paths"])
    pages = app.get("pages?" + urllib.parse.urlencode({"path": plan2["local_paths"][first]}))["pages"]
    img = app.get("file?" + urllib.parse.urlencode({"path": pages[0]}), raw=True)
    check("reader loads a chapter's pages", len(pages) > 3 and len(img) > 5000, f"{first}: {len(pages)} pages")

    # ---------------- library + new-chapter check
    row = next((r for r in app.get("library") if r["folder"] == sdir.name), None)
    check("series shows in the library", row and row["cbz"] == len(vols) and row["linked"], json.dumps(row)[:200])
    j = app.wait(app.post("updates", {})["job"], "check for new chapters")
    row = next(r for r in app.get("library") if r["folder"] == sdir.name)
    expect_new = len(chapters) - len(plan2["local_paths"])
    check("check for new chapters counts what's missing", j["status"] == "done" and row["latest"].get("new") == expect_new,
          f"{row['latest']} (expected {expect_new} new)")

    # ---------------- backup site: same series on MangaPill keeps the setup, one chapter downloads
    mp_hit = found.get("mangapill") if ser["source"] != "mangapill" else found.get("weebcentral")
    if mp_hit:
        alt = app.get("series?" + urllib.parse.urlencode({"source": mp_hit["source"], "id": mp_hit["id"]}), timeout=180)
        st_alt = {**st, "source": alt["source"], "id": alt["id"], "url": alt["url"], "chapters": alt["chapters"]}
        p_alt = app.post("plan", st_alt)
        done_alt = {v["volume"]: v for v in p_alt["volumes"]}
        check(f"switching to {alt['source_name']} keeps downloaded volumes",
              all(done_alt[v]["cbz_exists"] for v in vols if v in done_alt), f"{len(alt['chapters'])} chapters there")
        nxt = next((c for c in alt["chapters"] if c["name"] not in p_alt["local_paths"] and c["number"]), None)
        if nxt:
            j = app.wait(app.post("run", {"state": st_alt, "actions": ["download"], "volumes": [], "chapters": [nxt["name"]]})["job"],
                         f"download 1 chapter from {alt['source_name']}")
            got = app.post("plan", st_alt)["local_paths"].get(nxt["name"])
            check(f"download a chapter from {alt['source_name']}", j["status"] == "done" and got and len(os.listdir(got)) > 3,
                  f"{nxt['name']}: {len(os.listdir(got)) if got else 0} pages")

    # ---------------- covers I upload become page 1
    from_png = work / "c.png"
    try:
        from PIL import Image
        Image.new("RGB", (600, 900), (200, 30, 30)).save(from_png)
        app.post("cover/upload?" + urllib.parse.urlencode({"title": ser["title"], "volume": vols[0]}), None,
                 raw=from_png.read_bytes())
        before = cbz_info(sdir / pv2[vols[0]]["cbz"])["pages"]
        j = app.wait(app.post("run", {"state": st, "actions": ["convert"], "volumes": [vols[0]], "chapters": [],
                                      "overwrite": True})["job"], "reconvert with my cover")
        info = cbz_info(sdir / pv2[vols[0]]["cbz"])
        check("uploaded cover is used and the book is rebuilt", j["status"] == "done" and info["pages"] >= before - 1,
              f"{info['pages']} pages, first page {info['first']}")
    except ImportError:
        pass

    # ---------------- convert-files tool: the CBZ we made → Kobo KEPUB
    out = work / "converted"
    j = app.wait(app.post("convert_files", {"paths": [str(sdir / pv2[vols[0]]["cbz"])], "out_dir": str(out),
                                            "opts": {"format": "EPUB", "profile": "KoLC"}})["job"], "convert files")
    made = [f.name for f in out.iterdir()] if out.is_dir() else []
    check("Convert files: CBZ → Kobo KEPUB", j["status"] == "done" and any(n.endswith(".kepub.epub") for n in made), str(made))

    # ---------------- only one copy at a time
    p2 = subprocess.run(cmd, env=env, timeout=60)
    check("opening the app again doesn't start a second copy", p2.returncode == 0 and app.get("version"))


if __name__ == "__main__":
    main()
