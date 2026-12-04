"""Scraper for mangapill.com (backup source)."""
import html
import re

from ..net import fetch_text
from .weebcentral import parse_chapter_number, normalize_chapter_name

KEY = "mangapill"
NAME = "MangaPill"
HOME = "https://mangapill.com"
PAGE_HEADERS = {"Referer": HOME + "/"}   # their image CDN answers 403 without it


def _clean(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def parse_url(url):
    m = re.search(r"mangapill\.com/manga/(\d+/[^/?#]+)", url)
    return m.group(1) if m else None


def series_url(sid):
    return f"{HOME}/manga/{sid}"


def search(query, limit=24):
    h = fetch_text(HOME + "/search", params={"q": query}, headers=PAGE_HEADERS)
    out, seen = [], set()
    for m in re.finditer(r'<a href="/manga/(\d+/[^"]+)" class="relative block">(.*?)</a>\s*<div class="flex flex-col justify-end">(.*?)</div>\s*</div>',
                         h, re.S):
        sid = m.group(1)
        if sid in seen:
            continue
        seen.add(sid)
        cover = re.search(r'data-src="([^"]+)"', m.group(2))
        names = re.findall(r'<div class="[^"]*(?:font-black|text-secondary)[^"]*">(.*?)</div>', m.group(3), re.S)
        tags = [_clean(t) for t in re.findall(r'<div class="text-xs leading-5[^"]*">(.*?)</div>', m.group(3), re.S)]
        title = _clean(names[1]) if len(names) > 1 and _clean(names[1]) else _clean(names[0]) if names else sid
        out.append({"id": sid, "url": series_url(sid), "title": title,
                    "alt": _clean(names[0]) if names else "", "cover": cover.group(1) if cover else "",
                    "year": next((t for t in tags if t.isdigit()), ""),
                    "status": next((t for t in tags if t in ("publishing", "finished", "on hiatus", "discontinued")), ""),
                    "type": tags[0] if tags else "", "authors": [], "source": KEY})
        if len(out) >= limit:
            break
    return out


def series_info(sid):
    h = fetch_text(series_url(sid), headers=PAGE_HEADERS)
    title = re.search(r"<h1[^>]*>(.*?)</h1>\s*(?:<div class=\"text-sm text-secondary\">(.*?)</div>)?", h, re.S)
    jp = _clean(title.group(1)) if title else sid
    en = _clean(title.group(2)) if title and title.group(2) else ""

    def field(name):
        f = re.search(r'<label class="text-secondary">%s</label>\s*<div>(.*?)</div>' % name, h, re.S)
        return _clean(f.group(1)) if f else ""
    cover = re.search(r'property="og:image" content="([^"]+)"', h)
    return {"id": sid, "url": series_url(sid), "title": en or jp,
            "associated": [jp] if en else [], "status": field("Status"), "year": field("Year"),
            "authors": [], "cover": cover.group(1) if cover else ""}


def chapters(sid):
    h = fetch_text(series_url(sid), headers=PAGE_HEADERS)
    out, seen = [], set()
    for cid, name in re.findall(r'<a[^>]+href="/chapters/([^"]+)"[^>]*>(.*?)</a>', h, re.S):
        name = normalize_chapter_name(_clean(name))
        if name in seen:
            continue
        seen.add(name)
        out.append({"id": cid, "name": name, "number": parse_chapter_number(name), "date": ""})
    out.reverse()  # site lists newest first
    return out


def chapter_pages(cid):
    h = fetch_text(f"{HOME}/chapters/{cid}", headers=PAGE_HEADERS)
    return list(dict.fromkeys(re.findall(r'<img class="js-page"[^>]+data-src="([^"]+)"', h)))
