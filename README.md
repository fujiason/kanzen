# Kanzen

A manga library manager, e-reader converter and reader for Windows and macOS, in one app.

**Pick a series, pick your e-reader, click once: Kanzen turns it into a shelf of properly named, Kindle-ready volumes, and you can read them offline in the app too.**

<p align="center"><img src="docs/demo.gif" alt="Searching for a series, choosing volumes, and getting finished Kindle books in the library" width="820"></p>

- **Library**: every series in your manga folder, with what's complete, what's missing and what's new.
- **Convert**: chapters are grouped into volumes and converted for your e-reader with the built-in
  [Kindle Comic Converter](https://github.com/ciromattia/kcc), then named `Title v03 - Author.cbz`.
- **Read**: a fast offline reader with long-strip, single-page and two-page modes that remembers where you stopped.

One click runs the whole chain: **get the chapters → group them into volumes → convert → name the files**.

What might come later: [Roadmap](docs/ROADMAP.md).

> **Use it for content you have the rights to.** Kanzen is a tool for managing and converting your
> own library. What you download, convert and keep with it is your responsibility: follow the law where you
> live and the terms of the sites you use, and support creators by buying their books. This project is not
> affiliated with any site, publisher or device maker.

```mermaid
flowchart LR
  A[Search a site<br/>or open a folder] --> B[Get chapters]
  B --> C[Group into volumes<br/>Wikipedia · MangaDex · fixed size]
  C --> D[Convert with KCC<br/>for your e-reader]
  D --> E["Title v03 - Author.cbz<br/>(incomplete) if chapters are missing"]
  E --> F[Library and reader]
```

## Download and install

Kanzen runs on Windows 10 and 11, 64-bit, and on Macs with Apple silicon (M1 or later) running macOS 14
Sonoma or later. For a Mac, see [On a Mac](#on-a-mac) below.

1. Open the [Releases page](https://github.com/fujiason/kanzen/releases).
   - **Latest** is the stable version. Take this one.
   - **nightly** (marked *Pre-release*) is rebuilt from the newest code every night. It has the newest
     fixes and is less tested.
2. Download the `Kanzen-Setup-….exe` file and run it. It installs for your user only and needs no
   administrator rights.
3. Open **Kanzen** from the Start menu.

Good to know:

- **"Windows protected your PC"**: the installer isn't code-signed, so SmartScreen may call it an
  unrecognized app. Click **More info**, then **Run anyway**. Do that only for a file you downloaded from the
  Releases page above.
- **Checking the download (optional)**: each release has a `SHA256SUMS` file. In PowerShell,
  `Get-FileHash` followed by the file's name must show the same value (capital or small letters don't matter).
- **Stable and nightly are one install.** Installing one replaces the other. Your settings and your library
  stay as they are.
- **Windows 10**: the app window uses Microsoft Edge WebView2. Windows 11 has it; on Windows 10 install the
  [WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) if the window stays empty.
- **Uninstalling** from Settings > Apps removes the program. Your settings (`%APPDATA%\Kanzen`) and your
  library are left alone.

### On a Mac

1. On the [Releases page](https://github.com/fujiason/kanzen/releases), download `Kanzen-….-mac.dmg`
   (the nightly's is named `Kanzen-nightly-…-mac.dmg`).
2. Open it and drag **Kanzen** onto **Applications**.
3. Open Kanzen from Applications. The first time, macOS says it can't check the app, because it isn't signed
   with an Apple developer certificate. Click **Done**, then open **System Settings > Privacy & Security**,
   scroll down to the message about Kanzen and click **Open Anyway**. Do that only for a file you downloaded
   from the Releases page above.

Good to know:

- **Checking the download (optional)**: in Terminal, `shasum -a 256` followed by the file's name must show
  the same value as the file's line in `SHA256SUMS`.
- **Adding books**: use **Add files** or **Add folder**. Dropping files onto the window doesn't work on a Mac yet.
- **Uninstalling**: drag Kanzen from Applications to the Trash. Your settings and your library are left alone.

### Updates

The app looks on GitHub when it starts and every few hours. When there is a newer version, a bar offers
**Restart and update**: it downloads the installer, checks it against the release's `SHA256SUMS`, installs it
and opens the app again. Nothing is installed without that click, nothing happens while a download or
conversion is running, and your settings and library are not touched.

**Settings > About > Updates** chooses what it looks for: *Stable releases* (the default), *Nightly builds*,
or *Off*.

**On a Mac** the app doesn't update itself. The bar says when a new version is out, and **Download** opens
its Releases page; install it from the `.dmg` as above, over the one you have.

To hear about new versions from GitHub as well: on the repository page, **Watch → Custom → Releases**.

## Using it

The first time you open the app, a short setup asks for your manga folder, your e-reader and how to name
files. You can skip it, and run it again from **Settings**.

The app opens in **simple view**:

| Page | What you do |
|---|---|
| **Search** | Type a title, or paste a series link from a supported source. |
| **Series** | Volumes appear as covers, with the ones you don't have already selected. **Get N volumes** downloads the missing chapters, groups them into `Volume N` folders and converts them. Finished volumes show ✓. Hover a volume and click the picture button to use your own cover. **Back** at the top returns to the Library or Search. |
| **Library** | Everything in your manga folder. Filter by title, status (including missing volumes and not converted) or author, sort (including recently added), switch between covers and a list, and set the cover size. The filter is kept between visits, and `/` jumps to it. **Check all** looks up every linked series for new chapters, and **Refresh** reads the folder again. |
| **Reader** | Opens from the Library or a series, without the internet. See below. |
| **Convert files** | Drop folders or CBZ / CBR / CB7 / PDF files onto the window and convert them for your e-reader. |
| **Settings** | Your manga folder and e-reader (device, format, reading direction). |

Switch on **Advanced view** (bottom left) for everything else:

- **Volume map**: where each volume's chapters come from (a Wikipedia chapter list, MangaDex, or a fixed number per volume). Edit the ranges, paste a list, or move single chapters to another volume.
- **Steps**: Download → Organize → Convert, together or one at a time.
- **Covers from MangaDex**, linking a series to another source, and the title and author fields.
- **All KCC 10.1 options**, read from KCC itself: Kindle, Kobo and reMarkable profiles; CBZ, EPUB/KEPUB, MOBI/AZW3, KFX and PDF; cropping, spreads, colour, image format and the rest.
- **Book info editor**: the `ComicInfo.xml` inside a CBZ (series, volume, authors, summary). New CBZ files get it automatically.
- **Naming templates**, the "(incomplete)" volume, download speed, a proxy, and the theme.

MOBI/AZW3 output needs KindleGen, which comes with Amazon's free *Kindle Previewer 3*. The app finds it by itself. Every other format works without extra software.

### The reader

| | |
|---|---|
| **Modes** | Long strip, single page, or two-page spreads (right-to-left aware, with a cover offset). The reading direction has its own button. |
| **Fit** | Fit width, fit height or original size, plus zoom. Drag a zoomed page to move it. |
| **Look** | Background colour, brightness and warmth. |
| **Auto-scroll** | In long strip, with adjustable speed. It pauses while the pointer is over the toolbar and when you press a key. |
| **Flow** | The next pages and the next chapter are loaded ahead; the end of a chapter runs into the next one. |
| **Navigation** | A thin progress bar, a chapter list panel (with **Read up to here** and **Mark all unread**), a grid of every page in the chapter, and toolbars that hide while you read. In one page and two pages the mouse wheel scrolls a tall page but only turns pages if you switch that on, so a trackpad doesn't skip pages. |
| **Memory** | Your place and your reader settings are saved per series. |

Keys: `←` `→` turn pages (following the reading direction), `Space` / `Shift+Space` and `PageDown` / `PageUp` move on and back, `Home` / `End` jump, `[` `]` change chapter, `G` shows every page, `D` switches the reading direction, `F` is fullscreen, `A` toggles auto-scroll, `?` shows every shortcut, `Esc` closes.

### Sources

Search and downloads use connectors for Weeb Central, MangaPill and MangaDex (`kanzen/sources`). Volume lists come from Wikipedia and MangaDex. A connector is one small file, so adding or removing one is easy. The Library, the reader and Convert files work without any of them, on folders and files you already have.

## Where things are

- **Settings**: `%APPDATA%\Kanzen\` on Windows, `~/Library/Application Support/Kanzen/` on a Mac
  (`settings.json`, your reading positions, cached covers). In Finder, **Go > Go to Folder** and paste the path.
- **Library**: the folder you choose in the setup. If HakuNeko is installed, its download folder is suggested. Each series folder holds `Chapter N` folders, `Volume N` folders, the finished books and a `series.json` with that series' settings.
- Only one copy runs at a time. Opening the app again brings the open window forward.
- Earlier private versions had another name. On its first start Kanzen copies their settings, reading positions and covers into `%APPDATA%\Kanzen\` and leaves the old folder as it was.

## Privacy and safety

- No account, no telemetry. The app only talks to the sources you search, Wikipedia, MangaDex, and GitHub to check for updates (turn that off in Settings > About > Updates).
- The interface is a page served on `127.0.0.1` to the app's own window. Each launch makes a random token that every request must carry (the app hands it to its own window; the page itself doesn't contain it), and requests from other sites or host names are refused, so web pages in your browser can't control the app.
- Reading never uses the internet.

## Building

Needs Windows and Python 3.13 for the Windows app, or a Mac with Apple silicon and Python 3.13 for the Mac app.

`build_windows.bat` builds the app into `%USERPROFILE%\.kanzen\dist\Kanzen\` (set `KANZEN_DIST` to build somewhere else). With [Inno Setup 6](https://jrsoftware.org/isinfo.php) installed it also makes `Kanzen-Setup-<version>.exe`, the installer people download. That installer is the normal way to install Kanzen. The libraries in a build are the versions pinned in `requirements-lock.txt`.

Set `KANZEN_RELEASE=1` for a build you give to other people. It leaves the path of your build folder out of `build.json` (it is shown in Settings > About), and such a build updates itself from GitHub Releases, not from a folder on your computer.

**On GitHub.** Every pull request runs the tests (`test.yml`). A nightly build of `main` is published as the `nightly` pre-release (`nightly.yml`), and pushing a tag such as `v1.0.0` that matches `VERSION` builds the installer and the Mac `.dmg` and attaches them to a Release (`release.yml`). The nightly and the
release builds run the tests on Windows and on macOS. See `docs/MAINTAINING.md`.

**For development only: installing your own build without the installer.** `packaging\install_windows.ps1` copies a local build into place with a Start menu entry and an entry in Settings > Apps:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\install_windows.ps1
```

Add `-Desktop` for a desktop shortcut, or `-Uninstall` to remove it. Each local build writes `build.json` next to the program, and a copy installed this way checks your build folder and offers **Restart and update** when there is a newer build in it. It doesn't look on GitHub.

### From source and contributing

`Start Kanzen.bat` sets up a Python environment and opens the app. Add `--browser` to use your web browser instead of a window. By hand, with Python 3.13:

```
git clone https://github.com/fujiason/kanzen
cd kanzen
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt -r requirements-dev.txt -c requirements-lock.txt
python Kanzen.pyw
python -m pytest -q tests
```

In PowerShell, activate with `.venv\Scripts\Activate.ps1`.

The tests run offline, on their own settings folder and a throwaway library, so they don't touch yours. On Windows, three tests in `tests/test_rename.py` create a throwaway key under `HKEY_CURRENT_USER\Software` and delete it again; `python -m pytest -q tests -m "not registry"` leaves them out. Set `KANZEN_DATA` to a folder to run the app itself on separate settings.

`tests/e2e.py` runs a full download and conversion against the real sources in a throwaway library; keep it to a short series and a couple of volumes.

**On a Mac**, `build_mac.sh` builds `dist/Kanzen.app` and `dist/Kanzen-<version>-mac.dmg`. Use Python 3.13
from [python.org](https://www.python.org/downloads/macos/): Homebrew's Python makes an app that only opens on
the macOS it was built on, and the build stops if that happens. The app is signed ad hoc (no Apple developer
certificate), so Gatekeeper asks once, as described in [On a Mac](#on-a-mac). To run from source on a Mac,
use `python3.13 -m venv .venv`, `source .venv/bin/activate`, then the same commands as above.

See [CONTRIBUTING.md](CONTRIBUTING.md) for how changes are reviewed.

## How it's built

Kanzen is a one-person project built and maintained with [Claude Code](https://claude.com/claude-code).
The app was written in conversation with Claude, then hardened before release by rounds of independent AI
reviewers (security, backend, UI and accessibility, packaging and licences, test coverage) until a full
round came back clean. Each finding needed a reproduction, a fix and a test.

The same idea keeps it running with little upkeep:

```mermaid
flowchart LR
  I[Issue or idea] --> P[Pull request<br/>from anyone, or from a daily Claude session]
  P --> T[Tests on Windows<br/>no secrets]
  T --> R[AI review<br/>read-only, path rules,<br/>prompt-injection guard]
  R -->|volume grouping, page scripts,<br/>tests, docs| A[AI may approve]
  R -->|server, sources, updater,<br/>CI, README and the rest| M[Owner only]
  A --> H[Owner reads and merges]
  M --> H
  H --> N[Nightly build] --> S[Stable release]
```

- **Every pull request** runs the tests, then gets a written review from Claude using the reviewer guides
  in [`.claude/agents`](.claude/agents) (adapted from [ECC](https://github.com/affaan-m/ECC)). The review
  never runs the PR's code, and the model has no tool that could read a secret.
- **The AI can approve, never merge.** Only changes to volume grouping, the page's scripts and styles,
  tests and docs can be AI-approved; the server, library, converter, sources, updater, CI and README are
  always left to the owner. Merging is always a person.
- **A daily Claude session** triages new issues and opens at most one small, tested fix as a PR.
- **Builds come from CI only**: a nightly pre-release of `main`, and stable releases from version tags,
  each with checksums that the in-app updater verifies.

The details are in [docs/MAINTAINING.md](docs/MAINTAINING.md) and
[`.github/workflows`](.github/workflows).

Ideas for later (not promises) are in [docs/ROADMAP.md](docs/ROADMAP.md).

## Licence

Kanzen's own source code is under the [MIT licence](LICENSE).

The repository also holds Kindle Comic Converter 10.1.0 in `vendor/kcc` (ISC, with two files under GPL-3.0-or-later) and Pico CSS (MIT). The reviewer guides in `.claude/agents` are adapted from [ECC](https://github.com/affaan-m/ECC) (MIT).

**The packaged Windows build is distributed, as a whole, under the GNU GPL version 3 or later, and under the GNU AGPL version 3** because it contains PyMuPDF. Its complete source is this repository plus the libraries named in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md); the full licence texts are in [LICENSES](LICENSES) and inside every build.
