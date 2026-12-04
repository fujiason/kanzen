"""Scraper for weebcentral.com (search, series info, chapter list, page images)."""
import html
import re

from ..net import fetch_text

KEY = "weebcentral"
NAME = "Weeb Central"
HOME = "https://weebcentral.com"
BASE = HOME
HX = {"HX-Request": "true", "Referer": BASE + "/"}
PAGE_HEADERS = {"Referer": BASE + "/"}


def parse_url(url):
    """https://weebcentral.com/series/<ULID>/<slug> (or a /chapters/ link is not enough) -> id"""
    if "weebcentral.com" not in url:
        return None
    return _series_id(url)


def series_url(sid):
    return f"{BASE}/series/{sid}"


def _clean(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def _series_id(url):
    m = re.search(r"/series/([0-9A-Z]{26})", url)
    return m.group(1) if m else None


def search(query, limit=24):
    h = fetch_text(BASE + "/search/data", headers=HX, params={
        "author": "", "text": query, "sort": "Best Match", "order": "Descending",
        "official": "Any", "anime": "Any", "adult": "Any", "display_mode": "Full Display"})
    out = []
    for part in h.split('<article class="bg-base-300 flex gap-4 p-4">')[1:]:
        m = re.search(r'href="(https://weebcentral\.com/series/[^"]+)"', part)
        if not m:
            continue
        url = m.group(1)
        sid = _series_id(url)
        title = re.search(r'alt="(.*?) cover"', part)
        cover = re.search(r'src="(https://[^"]+/cover/fallback/[^"]+)"', part)

        def field(name):
            f = re.search(r"<strong>%s:</strong>\s*<span>(.*?)</span>" % name, part, re.S)
            return _clean(f.group(1)) if f else ""
        authors = [_clean(a) for a in re.findall(r'search\?author=[^"]*"[^>]*>(.*?)</a>', part)]
        out.append({
            "id": sid, "url": url,
            "title": _clean(title.group(1)) if title else sid,
            "cover": cover.group(1) if cover else "",
            "year": field("Year"), "status": field("Status"), "type": field("Type"),
            "authors": authors,
            "official": "Official" in part, "source": KEY,
        })
        if len(out) >= limit:
            break
    return out


def series_info(sid):
    h = fetch_text(f"{BASE}/series/{sid}", headers={"Referer": BASE + "/"})
    title = re.search(r'<h1 class="hidden md:block[^"]*">(.*?)</h1>', h, re.S)
    assoc = re.search(r"<strong>Associated Name\(s\)</strong>\s*<ul[^>]*>(.*?)</ul>", h, re.S)
    status = re.search(r"included_status=[^\"]*\"[^>]*>(.*?)</a>", h)
    year = re.search(r"<strong>Released: </strong>\s*<span>(.*?)</span>", h)
    authors = [_clean(a) for a in re.findall(r'search\?author=[^"]*"[^>]*>(.*?)</a>', h)]
    cover = re.search(r'property="og:image" content="([^"]+)"', h)
    return {
        "id": sid,
        "url": f"{BASE}/series/{sid}",
        "title": _clean(title.group(1)) if title else sid,
        "associated": [_clean(x) for x in re.findall(r"<li>(.*?)</li>", assoc.group(1), re.S)] if assoc else [],
        "status": _clean(status.group(1)) if status else "",
        "year": _clean(year.group(1)) if year else "",
        "authors": list(dict.fromkeys(authors)),
        "cover": cover.group(1) if cover else "",
    }


_NUM = re.compile(r"(\d+(?:\.\d+)?)")


_BARE = re.compile(r"(?i)^\s*(?:#|ch(?:apter)?\.?|ep(?:isode)?\.?|no\.?)?\s*(\d+)(\.\d+)?\s*$")


def normalize_chapter_name(name):
    """'# 12', '#12', 'Ch. 12', '012', 'Episode 12' -> 'Chapter 12' (HakuNeko naming). Other names unchanged."""
    m = _BARE.match(name or "")
    if not m:
        return name
    return f"Chapter {int(m.group(1))}{m.group(2) or ''}"


def parse_chapter_number(name):
    """'Chapter 90.5' -> 90.5 ; 'Prologue 3' -> None (special); 'Vol.2 Chapter 12' -> 12."""
    n = name.strip()
    if re.match(r"(?i)^(prologue|extra|special|side ?story|omake|oneshot|bonus)", n):
        return None
    m = re.search(r"(?i)(?:chapter|ch\.?|episode|ep\.?)\s*(\d+(?:\.\d+)?)", n)
    if m:
        return float(m.group(1))
    nums = _NUM.findall(n)
    return float(nums[-1]) if nums else None


def chapters(sid):
    """Return chapters oldest -> newest: [{id, name, number}]"""
    h = fetch_text(f"{BASE}/series/{sid}/full-chapter-list", headers=HX)
    out = []
    for block in re.split(r'<div class="flex items-center"', h)[1:]:
        cid = re.search(r'href="(?:https://weebcentral\.com)?/chapters/([0-9A-Z]{26})"', block)
        if not cid:
            continue
        spans = re.findall(r'<span class="">(.*?)</span>', block, re.S)
        name = normalize_chapter_name(_clean(spans[0])) if spans else cid.group(1)
        date = re.search(r'datetime="([^"]+)"', block)
        out.append({"id": cid.group(1), "name": name, "number": parse_chapter_number(name),
                    "date": date.group(1) if date else ""})
    out.reverse()
    # de-duplicate same chapter name (multiple scanlation uploads): keep first (oldest)
    seen, uniq = set(), []
    for c in out:
        if c["name"] in seen:
            continue
        seen.add(c["name"])
        uniq.append(c)
    return uniq


def chapter_pages(cid):
    h = fetch_text(f"{BASE}/chapters/{cid}/images", headers=HX, params={
        "is_prev": "False", "current_page": "1", "reading_style": "long_strip"})
    imgs = re.findall(r'<img[^>]+src="(https?://[^"]+)"', h)
    return [u for u in dict.fromkeys(imgs) if "/static/" not in u and "/cover/" not in u]
