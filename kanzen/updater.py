"""Self-update for the installed Windows app. There are two kinds of build, and each updates its own way.

A build you made yourself (build_windows.bat) writes build.json next to the program with the folder it was
built into. The installed copy (a copy of that folder) checks the build folder for a newer stamp;
"Restart and update" copies the new build beside the installed one and swaps it in when the copy is complete.

A build from GitHub (a release or the nightly) carries no build folder. It asks GitHub's public API whether a
newer release exists: the latest stable release, or the "nightly" pre-release, as chosen in Settings.
"Restart and update" downloads that release's installer, checks it against the release's SHA256SUMS file,
runs it silently once this app has closed, and opens the app again.

If anything goes wrong the version that was installed stays, opens again, and says what happened.

On a Mac nothing is downloaded or run. A build from GitHub looks for a newer release the same way, and the
page offers "Download", which opens the release's page in the browser; the person installs it from the .dmg.
On Linux nothing is downloaded or run either; there are no Linux releases on GitHub yet, so it doesn't look.
"""
import urllib.parse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import net, paths

EXE_DIR = Path(sys.executable).resolve().parent if paths.FROZEN else None
EXE_NAME = paths.APP_NAME + ".exe"
LOG = paths.DATA_DIR / "last-update.log"
FAILED = paths.DATA_DIR / "last-update.failed"      # written by the helper when an update didn't go through

REPO_API = "https://api.github.com/repos/fujiason/kanzen"
CHANNELS = ("stable", "nightly", "off")
CHECK_EVERY = 6 * 3600                               # seconds between looks at GitHub
# a release has exactly one installer with a name like these, and a SHA256SUMS
INSTALLER_RE = re.compile(r"^Kanzen-Setup-(\d+\.\d+\.\d+|nightly-\d{8}-[0-9a-f]{7})\.exe$")
# the Mac build in the same release: only looked for, never downloaded (a Mac copy is told, not updated)
MAC_DMG_RE = re.compile(r"^Kanzen-(\d+\.\d+\.\d+|nightly-\d{8}-[0-9a-f]{7})-mac\.dmg$")
RELEASES_PAGE = "https://github.com/fujiason/kanzen/releases"
SUMS = "SHA256SUMS"
MAX_INSTALLER = 400 * 1024 * 1024
DOWNLOAD_TIME = 20 * 60                              # seconds an installer download may take in all
INSTALLER_ARGS = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"]
# Where a release's files may come from: listed under this project's own releases, and served from there or
# from the two hosts GitHub sends release downloads on to. Anything else in GitHub's answer is not followed.
DOWNLOAD_PREFIX = "https://github.com/fujiason/kanzen/releases/download/"
DOWNLOAD_SCHEME = "https"
DOWNLOAD_HOSTS = frozenset({"github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com"})


def download_host_ok(url):
    """May a release file be fetched from (or redirected to) this address?"""
    try:
        u = urllib.parse.urlsplit(str(url))
        return u.scheme == DOWNLOAD_SCHEME and (u.hostname or "") in DOWNLOAD_HOSTS and not u.username
    except ValueError:
        return False


def asset_url_ok(url):
    return str(url).startswith(DOWNLOAD_PREFIX) and download_host_ok(url)

# Both helpers start by leaving the folder they were started in. They inherit it from the app, and the app
# started from its shortcut sits in its own install folder: a folder some program is "in" can't be renamed.
_PRELUDE = r"""
Start-Transcript -Path $Log -Force | Out-Null
Set-Location -LiteralPath $env:TEMP
[Environment]::CurrentDirectory = $env:TEMP
$Target = $Target.TrimEnd('\')
function Open-App { if (-not $NoStart) { Start-Process -FilePath (Join-Path $Target $Exe) -WorkingDirectory $Target } }
if ($AppPid) { try { Wait-Process -Id $AppPid -Timeout 60 -ErrorAction SilentlyContinue } catch {} }
"""

_SCRIPT = r"""
param([int]$AppPid, [string]$Source, [string]$Target, [string]$Log, [string]$Exe, [string]$Failed, [switch]$NoStart)
""" + _PRELUDE + r"""
$leaf = Split-Path $Target -Leaf
$stage = "$Target.new"
$old = "$Target.old"
function Stop-Update([string]$Why) {
    Write-Host "UPDATE FAILED: $Why"
    Set-Content -LiteralPath $Failed -Value $Why -Encoding UTF8
    if (Test-Path -LiteralPath $stage) { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
    Open-App
    Stop-Transcript | Out-Null
    exit 1
}
$prefix = $Target + '\'
Get-Process ([IO.Path]::GetFileNameWithoutExtension($Exe)) -ErrorAction SilentlyContinue |
    Where-Object { $_.Path -and $_.Path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) } |
    Stop-Process -Force
Start-Sleep -Milliseconds 500
foreach ($d in @($stage, $old)) { if (Test-Path -LiteralPath $d) { Remove-Item -LiteralPath $d -Recurse -Force } }
robocopy $Source $stage /E /R:5 /W:1 /NFL /NDL /NJH /NJS /NP | Out-Null
$code = $LASTEXITCODE
Write-Host "robocopy exit $code"
if ($code -ge 8 -or -not (Test-Path -LiteralPath (Join-Path $stage $Exe))) {
    Stop-Update "The new version couldn't be copied (code $code). The version you had is still installed."
}
$moved = $false
for ($i = 0; $i -lt 10 -and -not $moved; $i++) {
    try { Rename-Item -LiteralPath $Target -NewName "$leaf.old" -ErrorAction Stop; $moved = $true }
    catch { Start-Sleep -Milliseconds 500 }
}
if (-not $moved) { Stop-Update "The installed version is in use and couldn't be replaced. Close every $leaf window and try again." }
try { Rename-Item -LiteralPath $stage -NewName $leaf -ErrorAction Stop }
catch {
    Rename-Item -LiteralPath $old -NewName $leaf
    Stop-Update "The new version couldn't be put in place. The version you had is still installed."
}
Remove-Item -LiteralPath $old -Recurse -Force -ErrorAction SilentlyContinue
if (Test-Path -LiteralPath $Failed) { Remove-Item -LiteralPath $Failed -Force }
Write-Host "UPDATE OK"
Open-App
Stop-Transcript | Out-Null
"""

# Runs a downloaded, checked installer. Inno Setup installs over the copy that is there (same place, same
# shortcuts) and touches nothing else: settings and the library stay as they are.
_INSTALL_SCRIPT = r"""
param([int]$AppPid, [string]$Installer, [string]$Target, [string]$Log, [string]$Exe, [string]$Failed, [switch]$NoStart)
""" + _PRELUDE + r"""
$code = -1
try {
    # /DIR: into the folder this copy runs from, wherever an earlier install put it
    $p = Start-Process -FilePath $Installer -ArgumentList @(%ARGS%, ('/DIR="' + $Target + '"')) -Wait -PassThru
    $code = $p.ExitCode
} catch { Write-Host "couldn't start the installer: $($_.Exception.Message)" }
Write-Host "installer exit $code"
Remove-Item -LiteralPath (Split-Path $Installer) -Recurse -Force -ErrorAction SilentlyContinue
if ($code -ne 0) {
    Set-Content -LiteralPath $Failed -Value "The installer stopped before it finished (code $code). The version you had is still installed." -Encoding UTF8
    Open-App
    Stop-Transcript | Out-Null
    exit 1
}
if (Test-Path -LiteralPath $Failed) { Remove-Item -LiteralPath $Failed -Force }
Write-Host "UPDATE OK"
Open-App
Stop-Transcript | Out-Null
""".replace("%ARGS%", ", ".join(f"'{a}'" for a in INSTALLER_ARGS))


def read_build(folder):
    try:
        return json.loads((Path(folder) / "build.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def build_dir():
    """Where build.json is: next to the program on Windows, in Kanzen.app/Contents/Resources on a Mac."""
    if not EXE_DIR:
        return None
    return EXE_DIR.parent / "Resources" if paths.SYSTEM == "Darwin" else EXE_DIR


def current():
    d = build_dir()
    return read_build(d) if d else None


def notify_only():
    """A copy that is told about a new version but never downloads or installs one itself: a Mac or Linux.
    Only the Windows app installs updates."""
    return paths.SYSTEM != "Windows"


def source_dir(cur=None):
    cur = cur or current()
    return Path(cur["dist"]) / paths.APP_NAME if cur and cur.get("dist") else None


_failure = None


def last_failure():
    """Why the last update didn't go through ('' if it did, or there was none). Read once per run: the note
    the helper left is removed, so the page tells you once."""
    global _failure
    if _failure is None:
        try:
            _failure = FAILED.read_text(encoding="utf-8-sig").strip() or "The update didn't finish."
            FAILED.unlink()
        except OSError:
            _failure = ""
    return _failure


# ------------------------------------------------------------------ releases on GitHub
def channel_of(settings):
    c = str((settings or {}).get("updates") or "stable").lower()
    return c if c in CHANNELS else "stable"


def version_tuple(v):
    """'v1.2.3' -> (1, 2, 3); None for anything that isn't a plain version. Zeros at the end don't count,
    so 1.2 and 1.2.0 are the same version."""
    m = re.fullmatch(r"v?(\d+(?:\.\d+)*)", str(v or "").strip())
    if not m:
        return None
    t = [int(x) for x in m[1].split(".")]
    while len(t) > 1 and t[-1] == 0:
        t.pop()
    return tuple(t)


def _stamp(iso):
    """GitHub's '2026-12-04T04:30:12Z' as a build stamp, '20261204043012' (both are UTC)."""
    digits = re.sub(r"\D", "", str(iso or ""))[:14]
    return digits if len(digits) == 14 else ""


def find_release(channel, cur):
    """The release this copy should move to, or None if it is up to date (or the release isn't one this app
    can install: it must carry exactly one installer and a SHA256SUMS file). On a Mac (notify_only) the
    release must carry exactly one Mac .dmg instead, and the answer has only the release's page to open.
    Raises OSError when GitHub can't be asked (offline, rate limit), ValueError when its answer makes no sense."""
    url = REPO_API + ("/releases/tags/nightly" if channel == "nightly" else "/releases/latest")
    rel = net.fetch_json(url, ua=net.TOOL_UA, headers={"Accept": "application/vnd.github+json"}, timeout=15, retries=1)
    if not isinstance(rel, dict) or rel.get("draft"):
        return None
    assets = [a for a in rel.get("assets") or [] if isinstance(a, dict) and isinstance(a.get("name"), str)
              and asset_url_ok(a.get("browser_download_url"))]
    mac = notify_only()
    installers = [a for a in assets if (MAC_DMG_RE if mac else INSTALLER_RE).match(a["name"])]
    sums = [a for a in assets if a["name"] == SUMS]
    if len(installers) != 1 or len(sums) != 1:
        return None
    published = _stamp(rel.get("published_at"))
    cur = cur or {}
    if channel == "nightly":
        # a nightly is built from a commit of main: newer means another commit, published after this build
        ours = str(cur.get("commit") or "").split("+")[0]
        target = str(rel.get("target_commitish") or "")
        if not published or published <= str(cur.get("build") or ""):
            return None
        if ours and target.lower().startswith(ours.lower()):
            return None
        version = "nightly " + (target[:7] if re.fullmatch(r"[0-9a-fA-F]{7,40}", target) else published[:8])
    else:
        new, mine = version_tuple(rel.get("tag_name")), version_tuple(cur.get("version") or paths.VERSION)
        if rel.get("prerelease") or not new or not mine or new <= mine:
            return None
        version = str(rel.get("tag_name")).strip().lstrip("v")
    if mac:                                     # nothing to download here: the person gets it from the page
        page = str(rel.get("html_url") or "")
        return {"kind": channel, "version": version, "build": published, "notify_only": True,
                "page": page if page.startswith(RELEASES_PAGE + "/") else RELEASES_PAGE}
    a = installers[0]
    return {"kind": channel, "version": version, "build": published, "page": str(rel.get("html_url") or ""),
            "installer": {"name": a["name"], "url": a["browser_download_url"], "size": int(a.get("size") or 0)},
            "sums": sums[0]["browser_download_url"]}


_rel = {"at": 0.0, "channel": None, "found": None, "error": "", "busy": False}
_rel_lock = threading.Lock()
_rel_done = threading.Condition(_rel_lock)          # told when a look at GitHub has finished


def refresh(channel, cur):
    """Ask GitHub now and remember the answer. Quiet about failures: the next look is in a few hours."""
    found, error = None, ""
    try:
        found = find_release(channel, cur)
    except Exception as e:  # noqa: BLE001  (offline, rate-limited, an answer that isn't JSON: all "not now")
        error = net.explain(e)
    with _rel_lock:
        if error and _rel["channel"] == channel:
            found = _rel["found"]               # keep what the last good look found
        _rel.update(at=time.time(), channel=channel, found=found, error=error, busy=False)
        _rel_done.notify_all()
    return found


def _release_state(channel, cur, wait=False):
    with _rel_lock:
        stale = _rel["channel"] != channel or time.time() - _rel["at"] > CHECK_EVERY
        start = stale and not _rel["busy"]
        if start:
            _rel["busy"] = True
        if wait and not start and _rel["busy"]:     # a look is under way: its answer is the one to use
            _rel_done.wait_for(lambda: not _rel["busy"], timeout=40)
        known = _rel["found"] if _rel["channel"] == channel else None
    if start and wait:
        return refresh(channel, cur)
    if start:
        threading.Thread(target=refresh, args=(channel, cur), daemon=True).start()
    return known


def check(settings=None, wait=False):
    """-> {"enabled", "kind", "current", "available", ...}. Updates only apply to an installed copy.

    kind "local": a build of your own, updated from its build folder. kind "release": a build from GitHub,
    updated from GitHub's releases unless Settings says Off. The first look at GitHub happens in the
    background (`wait` makes it happen now): the page asks again and finds the answer."""
    cur = current()
    src = source_dir(cur)
    out = {"enabled": False, "kind": None, "channel": channel_of(settings), "current": cur, "available": None,
           "source": str(src) if src else None, "failed": last_failure(), "log": str(LOG),
           "notify_only": notify_only()}
    if not cur or not EXE_DIR:
        return out
    if not src:                                 # a build from GitHub
        out["kind"] = "release"
        if out["channel"] != "off" and paths.SYSTEM in ("Windows", "Darwin"):
            out["enabled"] = True
            out["available"] = _release_state(out["channel"], cur, wait)
        return out
    out["kind"] = "local"
    if notify_only():                           # a Mac or Linux build of your own: rebuild it to update it
        return out
    try:
        if not src.is_dir() or src.resolve() == EXE_DIR:
            return out
    except OSError:
        return out
    out["enabled"] = True
    new = read_build(src)
    if new and new.get("build", "") > cur.get("build", "") and (src / EXE_NAME).is_file():
        out["available"] = {**new, "kind": "local"}
    return out


def may_replace(folder):
    """Is this a folder the updater may swap out whole? Only one that is the app's own: named after the app,
    or directly inside this user's Programs folder. A copy unpacked into Downloads or a shared folder isn't."""
    folder = Path(folder)
    if folder.name.lower() == paths.APP_NAME.lower():
        return True
    programs = os.environ.get("LOCALAPPDATA")
    try:
        return bool(programs) and folder.resolve().parent == (Path(programs) / "Programs").resolve()
    except OSError:
        return False


def checksum_for(sums_text, name):
    """The SHA-256 that a SHA256SUMS file gives for `name` (lines of '<64 hex>  <name>'), or None."""
    for line in str(sums_text).replace("\ufeff", "").splitlines():
        m = re.fullmatch(r"\s*([0-9a-fA-F]{64})\s+\*?(.+?)\s*", line)
        if m and m[2] == name:                      # the name itself, not a file of that name in some folder
            return m[1].lower()
    return None


def download_installer(found):
    """Download the release's installer into a temp folder of its own and check it against the release's
    SHA256SUMS. Returns its path. Anything that doesn't add up raises RuntimeError and leaves nothing behind."""
    name = str(found["installer"]["name"])
    if not INSTALLER_RE.match(name) or not asset_url_ok(found["installer"]["url"]) or not asset_url_ok(found["sums"]):
        raise RuntimeError("That release has no installer this app knows how to run.")
    if found["installer"].get("size", 0) > MAX_INSTALLER:
        raise RuntimeError("That release's installer is far larger than it should be. Not downloaded.")
    folder = Path(tempfile.mkdtemp(prefix="kanzen-update-"))
    try:
        want = checksum_for(net.fetch_text(found["sums"], ua=net.TOOL_UA, limit=1024 * 1024, retries=2,
                                           allow=download_host_ok), name)
        if not want:
            raise RuntimeError(f"The release's checksum file doesn't list {name}, so the download can't be "
                               "checked. Not installed.")
        got = net.download(found["installer"]["url"], folder / name, limit=MAX_INSTALLER, ua=net.TOOL_UA,
                           allow=download_host_ok, deadline=DOWNLOAD_TIME)
        if got != want:
            raise RuntimeError("The download doesn't match the release's checksum. Not installed. "
                               "Try again later, or download the installer from the Releases page.")
        return folder / name
    except RuntimeError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    except Exception as e:  # noqa: BLE001
        shutil.rmtree(folder, ignore_errors=True)
        raise RuntimeError("The update couldn't be downloaded. " + net.explain(e)) from e


def _start_helper(script_text, args):
    # in a new folder only this user can have made: a fixed name in %TEMP% could be waiting there already
    for old in Path(tempfile.gettempdir()).glob("kanzen-helper-*"):
        try:
            if time.time() - old.stat().st_mtime > 86400:
                shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
    script = Path(tempfile.mkdtemp(prefix="kanzen-helper-")) / "update.ps1"
    script.write_text(script_text, encoding="utf-8")
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
           "-File", str(script), "-AppPid", str(os.getpid()), *args,
           "-Target", str(EXE_DIR), "-Log", str(LOG), "-Exe", EXE_NAME, "-Failed", str(FAILED)]
    # A hidden console of its own and its own process group, so it outlives this app.
    # (Not DETACHED_PROCESS: PowerShell exits at once without a console.)
    # Started in the temp folder, never in the app's own: see _PRELUDE.
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    cwd = tempfile.gettempdir()
    try:
        subprocess.Popen(cmd, creationflags=flags | 0x01000000, close_fds=True, cwd=cwd)   # also leave any job object
    except OSError:
        subprocess.Popen(cmd, creationflags=flags, close_fds=True, cwd=cwd)                # breakaway not allowed here


_applying = threading.Lock()
_handed_over = 0.0                                  # when the helper was started: the app is about to close


def updating():
    """Is an update being downloaded or installed right now? Nothing new should start meanwhile."""
    return _applying.locked() or time.time() - _handed_over < 120


def apply(settings=None, busy=None):
    """Start the helper that waits for this app to close, puts the new version in, and reopens the app.
    For a GitHub build the installer is downloaded and checked first, so this can take a minute.
    One at a time: a second call while one is under way is refused. `busy()` is asked again after the
    download, in case a job started meanwhile."""
    global _handed_over
    if notify_only():
        raise RuntimeError("On a Mac, download the new version from the Releases page and open the .dmg.")
    if updating() or not _applying.acquire(blocking=False):
        raise RuntimeError("An update is already being installed.")
    try:
        info = check(settings, wait=True)
        new = info["available"]
        if not new:
            raise RuntimeError("no update available")
        if info["kind"] == "release":
            installer = download_installer(new)
            if busy and busy():
                shutil.rmtree(installer.parent, ignore_errors=True)
                raise RuntimeError("A download or conversion started meanwhile. Update when it has finished.")
            _start_helper(_INSTALL_SCRIPT, ["-Installer", str(installer)])
        else:
            if not may_replace(EXE_DIR):
                raise RuntimeError(f"This copy runs from {EXE_DIR}, which isn't a folder of its own, so it can't "
                                   "update itself. Install it with the installer or packaging\\install_windows.ps1.")
            _start_helper(_SCRIPT, ["-Source", info["source"]])
        _handed_over = time.time()
        return new
    finally:
        _applying.release()
