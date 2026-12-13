"""The page's files stay organised: one file per screen, every colour and font size written once in tokens.css,
and docs/UI.md lists every file. See docs/UI.md."""
import re

import page_files
from page_files import STATIC

ROOT = STATIC.parent.parent
COLOUR = re.compile(r"#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\(")
FONT_PX = re.compile(r"\bfont(?:-size)?\s*:\s*[\d.]+px")


def declarations(css):
    """The property:value text inside every rule, comments left out (selectors like #chapTable aren't values)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [d for body in re.findall(r"\{([^{}]*)\}", css) for d in body.split(";") if ":" in d]


def test_colours_and_font_sizes_are_only_written_in_tokens_css():
    assert page_files.styles()[0] == "css/tokens.css"            # first, so every other file can use them
    found = []
    for name in page_files.styles()[1:]:
        for d in declarations(page_files.read(name)):
            if COLOUR.search(d) or FONT_PX.search(d):
                found.append(f"{name}: {d.strip()}")
    assert not found, "Put these in css/tokens.css and use var(--…):\n" + "\n".join(found)


def test_scripts_and_html_write_no_colours_of_their_own():
    for name in page_files.scripts():
        assert not re.search(r"#[0-9a-fA-F]{6}\b|\brgba?\(", page_files.read(name)), name
    assert not re.search(r'style="[^"]*(#[0-9a-fA-F]{3,8}\b|rgba?\()', page_files.HTML.read_text(encoding="utf-8"))


def test_the_tokens_test_would_catch_a_colour():
    assert any(COLOUR.search(d) for d in declarations(".a{color:#fff}"))
    assert any(FONT_PX.search(d) for d in declarations(".a{font:12px var(--mono)}"))
    assert not any(COLOUR.search(d) for d in declarations("#chapTable td{color:var(--white)} /* #fff */"))


def test_every_page_file_is_loaded_once_and_each_says_what_it_is():
    on_disk = sorted(p.relative_to(STATIC).as_posix() for d in ("js", "css") for p in (STATIC / d).iterdir())
    loaded = page_files.scripts() + page_files.styles()
    assert sorted(loaded) == on_disk and len(loaded) == len(set(loaded))       # no file left out, none loaded twice
    for name in page_files.scripts():
        text = page_files.read(name)
        first = text.split("\n", 2)[:2] if not name.endswith("theme.js") else ["", ""]
        assert name.endswith(("theme.js", "core.js", "reader.js")) or (first[0] == '"use strict";' and first[1].startswith("/* ")), name
    for name in page_files.styles():
        assert page_files.read(name).startswith("/* "), name


def test_docs_ui_lists_every_page_file():
    doc = (ROOT / "docs" / "UI.md").read_text(encoding="utf-8")
    missing = [n for n in page_files.scripts() + page_files.styles() if f"`{n}`" not in doc]
    assert not missing, f"docs/UI.md doesn't list {missing}"


def test_activity_can_be_minimized_and_remembers_it():
    html = page_files.HTML.read_text(encoding="utf-8")
    assert 'id="activityMin"' in html and 'id="activityMinCount"' in html
    shell, activity = page_files.read("js/shell.js"), page_files.read("js/activity.js")
    assert 'store.get("activity-min"' in shell and 'store.set("activity-min"' in shell
    assert "activityMinCount" in activity
    css = page_files.read("css/activity.css")
    assert "body.activity-min" in css
    assert ".activity-head #activityMinCount{display:none}" in css        # the count shows only while minimized
