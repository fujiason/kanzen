"""Manga sources. Each module provides:

KEY, NAME, HOME, PAGE_HEADERS, parse_url(url), series_url(id),
search(q), series_info(id), chapters(id), chapter_pages(chapter_id)

To add a site later, drop a module here with those names and list it in SOURCES.
"""
from . import mangadex, mangapill, weebcentral
from .weebcentral import parse_chapter_number, normalize_chapter_name  # noqa: F401  (shared helper)

SOURCES = {m.KEY: m for m in (weebcentral, mangapill, mangadex)}
DEFAULT = "weebcentral"


def get(key):
    return SOURCES.get(key or DEFAULT) or SOURCES[DEFAULT]


def from_url(url):
    """Pasted link -> (source module, series id) or (None, None)."""
    url = (url or "").strip()
    for m in SOURCES.values():
        sid = m.parse_url(url)
        if sid:
            return m, sid
    return None, None


def usable_names(chapters):
    """A site's chapter list with names that work as folder names. A title made only of characters Windows
    can't use ("...", "?") would name no folder at all, and two titles that differ only in such characters
    would share one: those get a name of their own ("Chapter 12", "Untitled 1", "Name (2)"). Every other
    name is left exactly as the site gave it. A chapter the site calls "Volume 2" or "Volume 1 Extra" would
    get a folder the app reads as a volume folder (every folder named "Volume N..." is one, whatever is
    inside): it becomes "Chapter Volume 1 Extra"."""
    from ..library import _VOL_RE, safe_name
    seen, untitled, out = set(), 0, []
    for c in chapters:
        name, folder = c["name"], safe_name(c["name"])
        if _VOL_RE.match(folder):
            name = "Chapter " + name
        if not folder:
            n = c.get("number")
            if n is not None:
                name = f"Chapter {int(n) if float(n).is_integer() else n}"
            else:
                untitled += 1
                name = f"Untitled {untitled}"
        base, k = name, 1
        while safe_name(name).lower() in seen:
            k += 1
            name = f"{base} ({k})"
            if safe_name(name).lower() == safe_name(base).lower():     # so long that the "(2)" was cut off again
                base = base[:max(1, len(base) - 10)]
        seen.add(safe_name(name).lower())
        out.append(c if name == c["name"] else {**c, "name": name})
    return out


def listing():
    return [{"key": m.KEY, "name": m.NAME, "home": m.HOME} for m in SOURCES.values()]
