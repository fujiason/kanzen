"""Series metadata: English titles + creators (MangaDex), name-order normalisation."""
import re

from .net import fetch_json, TOOL_UA

MD = "https://api.mangadex.org"


def western_name(name, family_first=False):
    """A creator's name given name first, when which word is the family name is known.

    'SHIRAHAMA Kamome' -> 'Kamome Shirahama'  (weebcentral: ALLCAPS = family name)
    'Hoshi Kanata'     -> 'Kanata Hoshi'      only with family_first (MangaDex writes names family-first)
    'Aya Lindqvist'    -> 'Aya Lindqvist'     otherwise: nothing says which is which, so it is left alone
    Names that are not exactly two words are left alone.
    """
    parts = name.split()
    if len(parts) != 2:
        return name.strip()
    a, b = parts
    if a.isupper() and not b.isupper():
        return f"{b} {a.capitalize()}"
    if b.isupper() and not a.isupper():
        return f"{a} {b.capitalize()}"
    return f"{b} {a}" if family_first else f"{a} {b}"


def join_authors(names):
    names = [n for n in dict.fromkeys(n.strip() for n in names) if n]
    return " & ".join(names)


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def mangadex_lookup(*titles, unreachable=None):
    """Find the best MangaDex match for any of the given titles. `unreachable` (a list, if given) gets
    "MangaDex" when it couldn't be asked: no answer is not "it isn't there"."""
    wanted = {_norm(t) for t in titles if t}
    best = None
    for t in [t for t in titles if t][:3]:
        try:
            d = fetch_json(f"{MD}/manga", ua=TOOL_UA, params={
                "title": t, "limit": 10, "includes[]": ["author", "artist"],
                "contentRating[]": ["safe", "suggestive", "erotica"]})
        except Exception as e:  # noqa: BLE001
            if isinstance(e, OSError) and unreachable is not None and "MangaDex" not in unreachable:
                unreachable.append("MangaDex")
            continue
        for m in d.get("data", []):
            a = m["attributes"]
            names = list(a["title"].values()) + [v for alt in a["altTitles"] for v in alt.values()]
            if any(_norm(n) in wanted for n in names):
                best = m
                break
        if best:
            break
    if not best:
        return None
    a = best["attributes"]
    en = [v for alt in a["altTitles"] for k, v in alt.items() if k == "en"]
    if "en" in a["title"]:
        en.insert(0, a["title"]["en"])
    authors = [r["attributes"]["name"] for r in best["relationships"]
               if r["type"] == "author" and r.get("attributes")]
    artists = [r["attributes"]["name"] for r in best["relationships"]
               if r["type"] == "artist" and r.get("attributes")]
    return {"id": best["id"], "english_titles": list(dict.fromkeys(en)),
            "authors": authors, "artists": artists,
            "last_volume": a.get("lastVolume") or "", "status": a.get("status", "")}


def mangadex_covers(md_id):
    """{volume(int): full-size cover URL}. Prefers English-edition covers, then Japanese, then any."""
    d = fetch_json(f"{MD}/cover", ua=TOOL_UA, params={"manga[]": [md_id], "limit": 100,
                                                       "order[volume]": "asc"})
    rank = {"en": 0, "ja": 1}
    best = {}
    for c in d.get("data", []):
        a = c["attributes"]
        try:
            v = int(float(a.get("volume") or ""))
        except ValueError:
            continue
        r = rank.get(a.get("locale"), 2)
        if v not in best or r < best[v][0]:
            best[v] = (r, f"https://uploads.mangadex.org/covers/{md_id}/{a['fileName']}")
    return {v: u for v, (_, u) in sorted(best.items())}


def mangadex_volumes(md_id):
    """{volume(int): [chapter floats]} from MangaDex aggregate (often sparse for licensed titles)."""
    d = fetch_json(f"{MD}/manga/{md_id}/aggregate", ua=TOOL_UA,
                   params={"translatedLanguage[]": ["en"]})
    vols = {}
    for vk, v in (d.get("volumes") or {}).items():
        try:
            vn = int(float(vk))
        except ValueError:
            continue
        chs = []
        for ck in v.get("chapters", {}):
            try:
                chs.append(float(ck))
            except ValueError:
                pass
        if chs:
            vols[vn] = sorted(chs)
    return vols
