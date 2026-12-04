"""MangaDex via its official public API (backup source; licensed series may have few chapters)."""
import re

from ..net import fetch_json, TOOL_UA

KEY = "mangadex"
NAME = "MangaDex"
HOME = "https://mangadex.org"
API = "https://api.mangadex.org"
PAGE_HEADERS = {}
RATINGS = ["safe", "suggestive", "erotica"]


def parse_url(url):
    m = re.search(r"mangadex\.org/title/([0-9a-f-]{36})", url)
    return m.group(1) if m else None


def series_url(sid):
    return f"{HOME}/title/{sid}"


def _title(a):
    t = a["title"]
    en = t.get("en") or next((v for alt in a.get("altTitles", []) for k, v in alt.items() if k == "en"), None)
    return en or next(iter(t.values()), "")


def _cover(m):
    for r in m.get("relationships", []):
        if r["type"] == "cover_art" and r.get("attributes"):
            return f"https://uploads.mangadex.org/covers/{m['id']}/{r['attributes']['fileName']}.256.jpg"
    return ""


def _people(m):
    return list(dict.fromkeys(r["attributes"]["name"] for r in m.get("relationships", [])
                              if r["type"] in ("author", "artist") and r.get("attributes")))


def search(query, limit=24):
    d = fetch_json(f"{API}/manga", ua=TOOL_UA, params={
        "title": query, "limit": limit, "includes[]": ["cover_art", "author", "artist"],
        "contentRating[]": RATINGS, "order[relevance]": "desc"})
    out = []
    for m in d.get("data", []):
        a = m["attributes"]
        out.append({"id": m["id"], "url": series_url(m["id"]), "title": _title(a), "cover": _cover(m),
                    "year": str(a.get("year") or ""), "status": a.get("status", ""), "type": "Manga",
                    "authors": _people(m), "source": KEY})
    return out


def series_info(sid):
    m = fetch_json(f"{API}/manga/{sid}", ua=TOOL_UA,
                   params={"includes[]": ["cover_art", "author", "artist"]})["data"]
    a = m["attributes"]
    alts = [v for alt in a.get("altTitles", []) for k, v in alt.items() if k in ("en", "ja-ro")]
    return {"id": sid, "url": series_url(sid), "title": _title(a), "associated": alts[:4],
            "status": a.get("status", ""), "year": str(a.get("year") or ""),
            "authors": _people(m), "cover": _cover(m)}


def chapters(sid):
    out, seen, offset = [], set(), 0
    while True:
        d = fetch_json(f"{API}/manga/{sid}/feed", ua=TOOL_UA, params={
            "translatedLanguage[]": ["en"], "order[chapter]": "asc", "limit": 500, "offset": offset,
            "contentRating[]": RATINGS, "includeExternalUrl": 0})
        for c in d.get("data", []):
            a = c["attributes"]
            if a.get("pages", 0) == 0:
                continue
            num = a.get("chapter")
            name = f"Chapter {num}" if num else (a.get("title") or "Oneshot")
            if name in seen:      # several groups upload the same chapter: keep the first
                continue
            seen.add(name)
            out.append({"id": c["id"], "name": name, "date": a.get("publishAt", ""),
                        "number": float(num) if num and re.fullmatch(r"\d+(\.\d+)?", num) else None})
        offset += 500
        if offset >= d.get("total", 0):
            break
    return out


def chapter_pages(cid):
    d = fetch_json(f"{API}/at-home/server/{cid}", ua=TOOL_UA)
    ch = d["chapter"]
    return [f"{d['baseUrl']}/data/{ch['hash']}/{f}" for f in ch["data"]]
