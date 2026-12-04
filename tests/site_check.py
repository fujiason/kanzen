"""Small live check of the three manga sources, for the daily site-check workflow (not a pytest test).

    python tests/site_check.py [--json report.json]

For each source: search -> series info -> chapter list -> page list of one chapter -> download the first
page image. Makes about 6 requests per source, downloads one image, writes nothing to any library.
Exit code 0 when every source works, 1 otherwise. tests/e2e.py is the full (heavy) end-to-end run.
"""
import argparse
import json
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from kanzen import sources  # noqa: E402
from kanzen.net import fetch  # noqa: E402

# Long-running, widely carried series, so a miss means the site broke, not that a title was removed.
# Change these if a site drops one. MangaDex hosts no English chapters for many licensed series (Spy x
# Family has none), so its query must be one with hosted chapters; the first 5 hits are tried.
QUERIES = {"weebcentral": "One Piece", "mangapill": "One Piece", "mangadex": "Blue Lock"}
MIN_IMAGE_BYTES = 2000


def check(key, query):
    m = sources.SOURCES[key]
    steps = []

    def step(name, ok, detail=""):
        steps.append({"step": name, "ok": bool(ok), "detail": str(detail)[:300]})
        if not ok:
            raise AssertionError(f"{name}: {detail}")

    hits = m.search(query)
    step("search", hits, f"{len(hits)} results for {query!r}")
    for hit in hits[:5]:                       # the first hit may be a side story without chapters
        chapters = m.chapters(hit["id"])
        if chapters:
            break
    else:
        step("chapter list", False, f"no chapters in the first {min(5, len(hits))} results")
    info = m.series_info(hit["id"])
    step("series info", info.get("title"), info.get("title"))
    step("chapter list", chapters, f"{len(chapters)} chapters for {hit['id']}")
    pages = m.chapter_pages(chapters[-1]["id"])
    step("chapter pages", pages, f"{len(pages)} pages in {chapters[-1]['name']!r}")
    img = fetch(pages[0], headers=getattr(m, "PAGE_HEADERS", None), retries=2)
    step("page image", len(img) >= MIN_IMAGE_BYTES, f"{len(img)} bytes")
    return steps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="write the report here")
    a = ap.parse_args()
    report = {}
    for key, query in QUERIES.items():
        t0 = time.time()
        try:
            steps, error = check(key, query), ""
        except Exception as e:  # noqa: BLE001  (any failure is the finding)
            steps, error = [], f"{type(e).__name__}: {e}"
            traceback.print_exc()
        ok = not error
        report[key] = {"name": sources.SOURCES[key].NAME, "ok": ok, "error": error[:500],
                       "seconds": round(time.time() - t0, 1), "steps": steps}
        print(("OK   " if ok else "FAIL ") + key + (f"  {error}" if error else ""), flush=True)
    if a.json:
        Path(a.json).write_text(json.dumps(report, indent=1), encoding="utf-8")
    sys.exit(0 if all(r["ok"] for r in report.values()) else 1)


if __name__ == "__main__":
    main()
