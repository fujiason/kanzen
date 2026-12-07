# The interface: where things are

Kanzen's interface is one page, `kanzen/static/index.html`, served by the app on 127.0.0.1 to its own window.
There is no build step: the page loads plain CSS and JavaScript files in the order below.

**To change one screen, read this page, then only that screen's `.js` and `.css` files.** Every colour and
font size is in `css/tokens.css`; nothing else writes one (`tests/test_ui_structure.py` checks it).

## Files

Styles load in this order (later files win when two rules match the same thing):

| File | What it styles |
|---|---|
| `vendor/pico.min.css` | Pico CSS, the base look (MIT). Not edited. |
| `css/tokens.css` | Every colour, font size, space, radius and shadow, for both themes. Loaded first. |
| `css/base.css` | What every screen shares: Pico adjustments, buttons, the shell (rail, content), the blurred cover behind the Library and series pages (`.backdrop`), page headers, toasts, the update bar. |
| `css/activity.css` | The Activity panel. |
| `css/search.css` | Search. |
| `css/library.css` | Library: the hero, book covers and the list view. |
| `css/series.css` | A series' page: header, run bar, volume cards, chapter and book tables. |
| `css/convert.css` | Convert files. |
| `css/settings.css` | Settings. |
| `css/setup.css` | The first-run setup. |
| `css/reader.css` | The reader. |
| `css/narrow.css` | The Activity panel sliding over, and narrow windows. Loaded last, so it overrides the screens. |

Scripts load in this order:

| File | What it does |
|---|---|
| `js/theme.js` | Sets dark or light before anything is drawn (in the page's head). |
| `js/core.js` | Shared helpers: `$`, `esc`, `api`, `icon`, `store`, and the page's token handling. |
| `js/reader.js` | The reader. |
| `js/shell.js` | The rail, tabs, settings cache, theme, advanced view, the desktop helpers. |
| `js/search.js` | Search. |
| `js/series.js` | A series' page: its header and what it shows. |
| `js/series-volumes.js` | A series' page: the volume cards. |
| `js/series-chapters.js` | A series' page: the chapters and books tables. |
| `js/series-run.js` | A series' page: the run bar, and opening the reader. |
| `js/activity.js` | The Activity panel. |
| `js/library.js` | Library: the hero, covers, list view, filters, sort. |
| `js/converter-options.js` | The converter's options, built from KCC's own option list. |
| `js/settings.js` | Settings. |
| `js/convert.js` | Convert files. |
| `js/book-info.js` | Book info (ComicInfo.xml in a CBZ). |
| `js/updates.js` | The update bar and Settings > About. |
| `js/setup.js` | The first-run setup. |
| `js/start.js` | Loads the settings and draws the first screen. Loaded last. |

The markup for every screen is in `index.html`, one `<section>` per screen. The icons are `<symbol>`s at its top.

## Tokens

`css/tokens.css` has three kinds:

- **Theme colours**, set for `:root[data-theme=dark]` and `:root[data-theme=light]`: `--accent`, `--ok`,
  `--warn`, `--bad`, surfaces (`--soft`, `--soft2`, `--hover`, `--active`, `--line`, `--rail`), and Pico's
  own `--pico-*` colours. Use these first: they follow the theme.
- **Fixed shades**, the same in both themes, named after their value: `--white`, `--black-abb` (black at
  alpha `bb`), `--gray-c8` (`#c8c8c8`), `--white-a1a`. They are used on covers, the reader and the toast.
  The reader is always dark and has its own: `--rd-bg`, `--rd-bar`, `--rd-line`.
- **Sizes**: font sizes `--fs-11` … `--fs-48` (named in pixels), spaces `--s1` … `--s6`, radii `--r-s`,
  `--r-m`, `--r-l`, `--r-book` (covers) and `--r-pill` (buttons), button heights `--h-btn`, `--h-sm`, and `--shadow`.
- **The look**: `--serif` for page and series titles, `--book-shadow` and `--spine` for covers, `--hero-h`,
  `--hero-fade` and `--hero-veil` for the blurred cover at the top of a page.

The font sizes and fixed shades are the ones the app uses today, so nothing looked different when they were
moved here. A redesign should bring them down to a short scale and theme names, here and only here.

## The look

A streaming app's home screen crossed with a bookshop app, kept to what Kanzen does:

- **One big thing at the top.** The Library opens on the series you're reading (or the newest one): its
  title large in the serif, its cover as a book on the right, and the same cover blurred across the top of
  the window. A series' page opens the same way. Nothing else is added to fill the space.
- **Covers are books**, not cards: a small radius, a shadow and a spine, with the title and author under them.
- **One filled button per screen** (Read). Everything else is a quiet pill.
- **Activity slides in** from the right when you open it, so the pages get the whole window.

## Rules

- **A colour or font size goes in `tokens.css`** and is used as `var(--…)`. A new shade gets a token; it's
  never written into a screen's file, a script or a `style=""`.
- **One screen, one `.js` and one `.css`.** A new screen adds both, a `<section>` in `index.html`, its
  `<link>` and `<script>` (before `js/start.js`), and a line in the tables above. The tests check that every
  file is loaded once and listed here.
- **The scripts share one scope.** They are plain scripts, not modules: a name declared at the top of one
  file is visible to the files after it, and declaring it twice stops the page. Code that runs as a file
  loads may only use what earlier files define.
- **Text from sites goes through `esc()`** before it's put into HTML (`innerHTML`). The page's security rules
  (no inline scripts, nothing from other sites) are in `kanzen/server.py` (`CSP`) and tested.

## Checking a change

- `python -m pytest -q tests` runs everything, including the checks above.
- To look at the page without touching your own settings or library, start the app with `KANZEN_DATA`
  pointed at an empty folder and choose a test library in the setup.
