"""The page's own scripts and styles, in the order index.html loads them, for tests that read them as text.

The page is split into a file per screen (kanzen/static/js and css; see docs/UI.md). A test that asks
"does the app do X" reads them all together, so it doesn't depend on which screen's file holds X."""
import re

from kanzen import paths

STATIC = paths.STATIC
HTML = STATIC / "index.html"
SHARED = ("js/theme.js", "js/core.js", "js/reader.js")      # loaded before the screens; the reader is its own thing


def scripts():
    """Every script the page loads, as written in index.html (js/theme.js first)."""
    return re.findall(r'<script src="([\w./-]+)"></script>', HTML.read_text(encoding="utf-8"))


def styles():
    """Every style file of the app's own (not vendor/), in the order the page loads them."""
    return [s for s in re.findall(r'<link rel="stylesheet" href="([\w./-]+)">', HTML.read_text(encoding="utf-8"))
            if not s.startswith("vendor/")]


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


def app_js():
    """The screens' scripts together: what app.js was before it was split."""
    return "\n".join(read(n) for n in scripts() if n not in SHARED)


def app_css():
    """The app's styles together, tokens first."""
    return "\n".join(read(n) for n in styles())
