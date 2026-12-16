"""Fetch the covers the concept page shows, using Kanzen's own Weeb Central search.

The covers are other people's artwork, so they are not in git. Run this once to see the page with real
covers; without them it draws simple coloured art instead. Run it from the repository's top folder with
KANZEN_DATA pointed at a throwaway folder, so it never touches your real Kanzen data:

    KANZEN_DATA="$(mktemp -d)" python design/concept/fetch_covers.py

It writes design/concept/covers/*.jpg and covers/covers.js, which the page loads if it is there.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from kanzen import net                       # noqa: E402
from kanzen.sources import weebcentral       # noqa: E402

SKIP = {"Give My Regards to Black Jack"}     # its cover is free to reuse and already inside the page


def titles():
    html = (HERE / "kanzen-concept.html").read_text(encoding="utf-8")
    return [t for t in re.findall(r'\{t: "([^"]+)"', html) if t not in SKIP]


def main():
    out = HERE / "covers"
    out.mkdir(exist_ok=True)
    found = {}
    for title in titles():
        hits = weebcentral.search(title, limit=8)
        hit = next((h for h in hits if h["title"].lower() == title.lower()), hits[0] if hits else None)
        if not hit or not hit["cover"]:
            print("no cover:", title)
            continue
        name = re.sub(r"[^A-Za-z0-9]", "", hit["id"]) + ".jpg"
        dest = out / name
        if not dest.exists():
            net.download(hit["cover"], dest, 5 * 1024 * 1024)
        found[title] = "covers/" + name
        print("ok:", title)
    (out / "covers.js").write_text("window.KANZEN_COVERS = " + json.dumps(found, indent=1, ensure_ascii=False) + ";\n",
                                   encoding="utf-8")
    print(len(found), "covers in", out)


if __name__ == "__main__":
    main()
