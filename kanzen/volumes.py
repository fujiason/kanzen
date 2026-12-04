"""Volume -> chapter mapping.

A mapping is a list of {"volume": int, "start": float, "end": float|None}, sorted by volume.
Sources: Wikipedia "List of ... chapters" pages, MangaDex aggregate, or a fixed N per volume.
"""
import math
import re

from .net import fetch_json, TOOL_UA

WIKI = "https://en.wikipedia.org/w/api.php"


# ---------------------------------------------------------------- Wikipedia
def _wiki(**p):
    p["format"] = "json"
    return fetch_json(WIKI, params=p, ua=TOOL_UA)


def _wikitext(page):
    d = _wiki(action="parse", page=page, prop="wikitext", redirects=1)
    return d.get("parse", {}).get("wikitext", {}).get("*", "")


def _split_template(text, start):
    """Given text[start:] beginning with '{{', return (args, end_index) splitting on top-level pipes."""
    depth_t = depth_l = 0
    i, n = start, len(text)
    args, cur = [], []
    while i < n:
        two = text[i:i + 2]
        if two == "{{":
            depth_t += 1
            if depth_t > 1:
                cur.append(two)
            i += 2
            continue
        if two == "}}":
            depth_t -= 1
            if depth_t == 0:
                args.append("".join(cur))
                return args, i + 2
            cur.append(two)
            i += 2
            continue
        if two == "[[":
            depth_l += 1
        elif two == "]]":
            depth_l -= 1
        c = text[i]
        if c == "|" and depth_t == 1 and depth_l == 0:
            args.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    return args, n


_RANGE = re.compile(r"Chapters?\s*(\d+(?:\.\d+)?)\s*(?:–|—|-|&ndash;|&mdash;|to|\{\{ndash\}\})\s*(\d+(?:\.\d+)?)", re.I)
_SINGLE = re.compile(r"Chapter\s+(\d+(?:\.\d+)?)\b", re.I)


def _parse_volume_block(block):
    """-> (start, end, count) any of which may be None."""
    i = block.find("ChapterList")
    if i < 0:
        return None, None, None
    area = block[i:]
    cut = re.search(r"\n\s*\|\s*(Summary|LicensedRelDate|OriginalRelDate|RelDate|ISBN|LineColor)\s*=", area)
    if cut:
        area = area[:cut.start()]
    area_nocomment = re.sub(r"<!--.*?-->", "", area, flags=re.S)

    ranges = _RANGE.findall(area_nocomment)
    if ranges:
        s = min(float(a) for a, _ in ranges)
        e = max(float(b) for _, b in ranges)
        return s, e, None

    starts, count, numbered = [], 0, False
    for m in re.finditer(r"\{\{\s*(?:Numbered list|ordered list)", area_nocomment, re.I):
        args, _ = _split_template(area_nocomment, m.start())
        items = []
        for a in args[1:]:
            sm = re.match(r"\s*start\s*=\s*(\d+)", a)
            if sm:
                starts.append(int(sm.group(1)))
            elif re.match(r"\s*\w+\s*=", a) and not a.strip().startswith("{{"):
                continue
            elif a.strip():
                items.append(a)
        count += len(items)
        numbered = True
    for m in re.finditer(r'<ol[^>]*start\s*=\s*"?(\d+)', area_nocomment, re.I):
        starts.append(int(m.group(1)))
        numbered = True
    vals = [float(v) for v in re.findall(r'<li[^>]*value\s*=\s*"?(\d+(?:\.\d+)?)', area_nocomment, re.I)]
    if vals:
        return min(vals), max(vals), len(vals)
    if not numbered:
        count = len(re.findall(r"(?m)^\s*[#*]\s*\S", area_nocomment))
        if not count:
            count = len(re.findall(r"<li\b", area_nocomment, re.I))
    else:
        count += len(re.findall(r"<li\b", area_nocomment, re.I))
    if not count:
        singles = _SINGLE.findall(area_nocomment)
        if singles:
            return float(singles[0]), float(singles[-1]), None
        return None, None, None
    s = float(min(starts)) if starts else None
    return s, (s + count - 1 if s is not None else None), count


def parse_wikitext(text):
    """-> {volume: (start, end, count)} for every Graphic novel list entry."""
    vols = {}
    blocks = re.split(r"\{\{\s*Graphic novel list\s*\|?", text, flags=re.I)[1:]
    for b in blocks:
        m = re.search(r"VolumeNumber\s*=\s*(\d+)", b)
        if not m:
            continue
        v = int(m.group(1))
        s, e, c = _parse_volume_block(b)
        if v not in vols or (vols[v] == (None, None, None)):
            vols[v] = (s, e, c)
    return vols


def _resolve(raw):
    """Fill in missing starts/ends sequentially. raw: {vol: (start, end, count)}"""
    out, prev_end = [], 0.0
    for v in sorted(raw):
        s, e, c = raw[v]
        if s is None and c:
            s = math.floor(prev_end) + 1
        if e is None and s is not None and c:
            e = s + c - 1
        if s is None:
            break  # cannot continue sequential numbering past an unknown volume
        out.append({"volume": v, "start": float(s), "end": float(e) if e is not None else None})
        if e is not None:
            prev_end = e
    return out


def wikipedia_candidates(title):
    found = []
    try:            # an answer that makes no sense means "nothing found"; no answer at all is the caller's to report
        r = _wiki(action="query", list="search", srsearch=f'{title} chapters', srlimit=10)
        hits = [x["title"] for x in r["query"]["search"]]
    except (KeyError, ValueError, TypeError):
        hits = []
    key = re.sub(r"[^a-z0-9]", "", title.lower())[:12]

    def related(t):
        return key and key in re.sub(r"[^a-z0-9]", "", t.lower())
    for t in hits:
        if related(t):
            found.append(t)
    # index pages like "Lists of One Piece chapters" -> follow their sub-lists
    extra = []
    for t in found:
        if t.lower().startswith("lists of"):
            try:
                d = _wiki(action="query", titles=t, prop="links", pllimit=100, redirects=1)
                for p in d["query"]["pages"].values():
                    for l in p.get("links", []):
                        if re.match(r"(?i)^list of .*chapters", l["title"]) and related(l["title"]):
                            extra.append(l["title"])
            except (KeyError, ValueError, TypeError, AttributeError):
                pass
    pages = list(dict.fromkeys(found + extra))
    pages.sort(key=lambda t: (not t.lower().startswith("list of"), t))
    return pages


def from_wikipedia(*titles):
    """Try candidate pages; merge multi-page lists. -> (mapping, [pages used])"""
    def norm(s):
        return re.sub(r"[^a-z0-9]", "", re.sub(r"\(.*?\)", "", s.lower()))

    expanded = []
    for t in [t for t in titles if t]:
        expanded.append(t)
        short = re.split(r"\s*[:\-–]\s+", t)[0]  # "Frieren: Beyond Journey's End" -> "Frieren"
        if short and short != t:
            expanded.append(short)
    for title in list(dict.fromkeys(expanded)):
        pages = wikipedia_candidates(title)[:10]
        exact = [p for p in pages if norm(p) == norm(f"List of {title} chapters")]
        # A dedicated "List of <title> chapters" page (possibly split in parts) wins and
        # its parts are merged; otherwise use the first single page that has chapter data
        # (never merge unrelated pages such as spin-offs).
        groups = [exact] if exact else [[p] for p in pages]
        for group in groups:
            merged, used = {}, []
            for page in group:
                try:
                    vols = parse_wikitext(_wikitext(page))
                except OSError:              # Wikipedia can't be reached: that is not "no list found"
                    raise
                except Exception:
                    continue
                useful = {v: x for v, x in vols.items() if x != (None, None, None)}
                if useful:
                    for v, x in useful.items():
                        merged.setdefault(v, x)
                    used.append(page)
            mapping = _resolve(merged)
            if mapping:
                return mapping, used
    return [], []


# ---------------------------------------------------------------- other sources
def from_mangadex(vols):
    """vols {vol: [chapters]} -> mapping"""
    return [{"volume": v, "start": min(c), "end": max(c)} for v, c in sorted(vols.items()) if c]


def fixed(per_volume, max_chapter, first=1):
    per_volume = max(1, int(per_volume or 1))            # 0 would never reach the last chapter
    max_chapter = min(float(max_chapter or 1), 100000.0)
    out, v, s = [], 1, float(first)
    while s <= max_chapter:
        out.append({"volume": v, "start": s, "end": s + per_volume - 1})
        v += 1
        s += per_volume
    return out


def clip(mapping, last_chapter):
    """A made-up volume list (5 chapters each) for a series that has no site: it stops at the last chapter
    there is, so the last volume isn't "missing" chapters nobody ever had."""
    out = []
    for m in mapping or []:
        try:
            start = float(m["start"])
            end = None if m.get("end") is None else float(m["end"])
        except (KeyError, TypeError, ValueError):
            return mapping
        if start > last_chapter:
            continue
        out.append({**m, "end": float(math.floor(last_chapter))} if end is None or end > last_chapter else m)
    return out


def coverage(mapping):
    """How many chapters a mapping claims to describe (for picking the best source)."""
    if not mapping:
        return 0
    last = mapping[-1]
    return (last["end"] or last["start"]) - mapping[0]["start"] + 1


# ---------------------------------------------------------------- assignment
def _volume_number(v):
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return None
    return n if 0 <= n < 100000 else None


def clean_mapping(mapping):
    """A volume map edited by hand can have empty or non-numeric boxes: keep only the rows that make sense."""
    out, seen = [], set()
    for m in mapping or []:
        if not isinstance(m, dict):
            continue
        v = _volume_number(m.get("volume"))
        try:
            start = float(m.get("start"))
            end = float(m["end"]) if m.get("end") not in (None, "") else None
        except (TypeError, ValueError):
            continue
        if v is None or v in seen or start != start or (end is not None and end != end):
            continue
        if end is not None and end < start:
            end = start
        seen.add(v)
        out.append({"volume": v, "start": start, "end": end})
    return out


_PROLOGUE = re.compile(r"^prologue\s+(\d{1,3})$", re.I)


def number_prologues(chapters, mapping):
    """Chapters with "Prologue N" given the numbers a volume list uses for them.

    MangaDex counts a series' prologues as chapters 0.01, 0.02 ... (Berserk: volumes 1 to 3 are chapters
    0.01-0.16), while a chapter named "Prologue 5" has no number of its own, so it would fall outside every
    volume. Only when the list has chapters between 0 and 1: Prologue N becomes N/100 (N/10 if the list
    counts in tenths). Returns the same list when there is nothing to do, else a new one."""
    below = [x for m in clean_mapping(mapping) for x in (m["start"], m["end"]) if x is not None and 0 < x < 1]
    found = {i: int(m.group(1)) for i, c in enumerate(chapters)
             if c.get("number") is None and (m := _PROLOGUE.match(str(c.get("name", "")).strip()))}
    if not below or not found:
        return chapters
    tenths = all(abs(x * 10 - round(x * 10)) < 1e-6 for x in below) and max(found.values()) <= 9
    scale = 10 if tenths else 100
    return [{**c, "number": round(found[i] / scale, 3)} if i in found else c for i, c in enumerate(chapters)]


def _ints(a, b):
    return list(range(int(math.ceil(a)), int(math.floor(b)) + 1))


def assign(chapters, mapping, overrides=None, trailing=True):
    """chapters: [{name, number}] in reading order.

    Returns (assignment {name: volume|None}, volumes {vol: {...status}}).

    Where a numbered chapter goes:
      * into the volume whose range it is in;
      * just before the first volume's first chapter (chapter 0, a 0.5 prologue: within one volume's length
        of it): into the first volume. Further back than that the map simply doesn't cover the chapter
        (a map that only knows volume 10, chapters 91-100, says nothing about chapters 1-90): nowhere;
      * in a gap between two volumes (the map says 1-3 and 5-6, the chapter is 4 or 3.5): into the volume
        before the gap. The map's own range is what "missing" and "complete" are judged by, so such a
        chapter is an extra in that volume, not a hole in it;
      * past the last volume: into one extra trailing volume if `trailing`, else nowhere (None).
    The map is read in the order of its first chapters, whatever order its rows are in.
    """
    overrides = overrides or {}
    mp = sorted(clean_mapping(mapping), key=lambda m: (m["start"], m["volume"]))
    res = {}

    def vol_for(n):
        if not mp:
            return None
        if n < mp[0]["start"]:
            first = mp[0]
            end = first["end"] if first["end"] is not None else (mp[1]["start"] - 1 if len(mp) > 1 else None)
            length = max(1.0, end - first["start"] + 1) if end is not None else 10.0
            return first["volume"] if first["start"] - n <= length else None
        cand = 0
        for i, m in enumerate(mp):
            if n >= m["start"]:
                cand = i
        m = mp[cand]
        nxt = mp[cand + 1]["start"] if cand + 1 < len(mp) else None
        if nxt is not None:
            return m["volume"] if n < nxt else None
        if m["end"] is not None and n >= math.floor(m["end"]) + 1:
            return None
        return m["volume"]

    for c in chapters:
        if _volume_number(overrides.get(c["name"])) is not None:
            res[c["name"]] = _volume_number(overrides[c["name"]])
        elif c["number"] is not None:
            res[c["name"]] = vol_for(c["number"])
        else:
            res[c["name"]] = None
    # specials (Prologue, Extra...) follow the next numbered chapter in reading order
    nxt = None
    for c in reversed(chapters):
        if res.get(c["name"]) is not None:
            nxt = res[c["name"]]
        elif c["number"] is None and c["name"] not in overrides:
            res[c["name"]] = nxt

    last_vol = max(m["volume"] for m in mp) if mp else 0
    trailing_vol = None
    if trailing:
        after = mp[0]["start"] if mp else float("-inf")           # chapters the map starts after aren't "new"
        leftovers = [c for c in chapters if res.get(c["name"]) is None and c["number"] is not None and c["number"] >= after]
        if leftovers:
            trailing_vol = last_vol + 1
            for c in leftovers:
                res[c["name"]] = trailing_vol

    # status per volume
    present = {}
    for c in chapters:
        v = res.get(c["name"])
        if v is not None:
            present.setdefault(v, []).append(c)
    vols = {}
    for i, m in enumerate(mp):
        nxt = mp[i + 1]["start"] if i + 1 < len(mp) else None
        end = m["end"] if m["end"] is not None else (nxt - 1 if nxt is not None else None)
        have = {c["number"] for c in present.get(m["volume"], []) if c["number"] is not None}
        missing = [x for x in _ints(m["start"], end) if float(x) not in have] if end is not None else []
        vols[m["volume"]] = {"volume": m["volume"], "start": m["start"], "end": end,
                             "chapters": [c["name"] for c in present.get(m["volume"], [])],
                             "missing": missing, "complete": bool(present.get(m["volume"])) and not missing
                             and end is not None}
    if trailing_vol:
        vols[trailing_vol] = {"volume": trailing_vol, "start": None, "end": None,
                              "chapters": [c["name"] for c in present.get(trailing_vol, [])],
                              "missing": [], "complete": False, "trailing": True}
    for v, cs in present.items():
        if v not in vols:  # from overrides only
            vols[v] = {"volume": v, "start": None, "end": None, "chapters": [c["name"] for c in cs],
                       "missing": [], "complete": True}
    return res, dict(sorted(vols.items()))
