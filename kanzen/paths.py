"""Where things live, both when running from source and inside the packaged app (PyInstaller)."""
import os
import platform
import sys
from pathlib import Path

VERSION = "1.1.0"
# The product name, in one place: the window title, the page, message boxes, the settings folder and the
# program's file name all come from here.
APP_NAME = "Kanzen"
OLD_NAME = "MangaPipeline"     # earlier private versions used this name: only used to bring their settings along
APP_TAGLINE = "library · convert · read"
DATA_FOLDER = APP_NAME              # the per-user settings folder (lower-cased on Linux)
FROZEN = getattr(sys, "frozen", False)
SYSTEM = platform.system()          # 'Windows', 'Darwin', 'Linux'

PKG_DIR = Path(__file__).resolve().parent          # .../kanzen
APP_DIR = PKG_DIR.parent                            # source root, or the bundle's resource folder
STATIC = PKG_DIR / "static"
KCC_DIR = APP_DIR / "vendor" / "kcc"                # KCC 10.1.0 source (ISC; two of its files are GPL-3.0-or-later)
ENTRY = APP_DIR / "Kanzen.pyw"               # source entry point (used to start KCC when not frozen)


def _data_dir():
    if SYSTEM == "Windows":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / DATA_FOLDER
    if SYSTEM == "Darwin":
        return Path.home() / "Library" / "Application Support" / DATA_FOLDER
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / DATA_FOLDER.lower()


CARRIED_OVER = ("reading.json", "reader.json", "covers-cache", "webview", "settings.json")   # settings last


def bring_old_data(new, old):
    """The first start under the new name: copy the old app's reading positions, cached covers, window storage
    and settings into the new settings folder. The old folder is left exactly as it was, and nothing already
    in the new one is replaced. Settings go last and mark it done, so a copy that was cut short is finished
    on the next start. Returns the names copied."""
    import shutil
    new, old = Path(new), Path(old)
    if (new / "settings.json").exists() or not old.is_dir():
        return []
    done = []
    for name in CARRIED_OVER:
        src, dst = old / name, new / name
        part = new / (name + ".copying")               # copied aside first: a half copy never looks finished
        if dst.exists() or not src.exists():
            continue
        try:
            new.mkdir(parents=True, exist_ok=True)
            if part.is_dir():
                shutil.rmtree(part)
            if src.is_dir():
                shutil.copytree(src, part)
            else:
                shutil.copy2(src, part)
            part.rename(dst)
            done.append(name)
        except (OSError, shutil.Error):                 # a locked or unreadable piece: go on without it
            if part.is_dir():
                shutil.rmtree(part, ignore_errors=True)
            else:
                part.unlink(missing_ok=True)
    return done


def _old_data_dir():
    d = _data_dir()
    return d.with_name(OLD_NAME.lower() if d.name.islower() else OLD_NAME)


# settings.json and other per-user state; KANZEN_DATA points a test run at its own folder
if os.environ.get("KANZEN_DATA"):
    DATA_DIR = Path(os.environ["KANZEN_DATA"])
else:
    DATA_DIR = _data_dir()
    bring_old_data(DATA_DIR, _old_data_dir())
DATA_DIR.mkdir(parents=True, exist_ok=True)


def use_kcc():
    """Make the vendored kindlecomicconverter package importable."""
    if KCC_DIR.is_dir() and str(KCC_DIR) not in sys.path:
        sys.path.insert(0, str(KCC_DIR))


def tool_paths():
    """Folders where KCC's optional helpers live (KindleGen from Kindle Previewer, 7-Zip).

    KCC runs them by bare name, so every folder here is searched for programs. Only folders that exist, and on
    Windows only ones other accounts on this computer can't write to: Program Files and this user's own profile.
    (Never a folder at the top of the drive, which any signed-in user may create.)
    """
    if SYSTEM == "Windows":
        env = os.environ.get
        la, up = env("LOCALAPPDATA", ""), env("USERPROFILE", "")
        found = [(la, r"Amazon\KC2"), (la, r"Amazon\Kindle Previewer 3\lib\fc\bin"),
                 (up, r"Kindle Previewer 3\lib\fc\bin"),
                 (env("ProgramFiles", ""), "7-Zip"), (env("ProgramFiles(x86)", ""), "7-Zip"),
                 (env("ProgramW6432", ""), "7-Zip")]
        out = []
        for base, rest in found:
            d = os.path.join(base, rest)
            if base and os.path.isabs(base) and os.path.isdir(d) and d not in out:
                out.append(d)
        return out
    if SYSTEM == "Darwin":
        dirs = ["/Applications/Kindle Comic Creator/Kindle Comic Creator.app/Contents/MacOS",
                "/Applications/Kindle Previewer 3.app/Contents/lib/fc/bin/",
                "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]
    else:
        dirs = [str(Path.home() / ".local" / "bin"), "/usr/local/bin", "/usr/bin", "/bin"]
    return [d for d in dirs if os.path.isdir(d)]


def extend_path():
    os.environ["PATH"] = os.pathsep.join([p for p in [os.environ.get("PATH", "")] + tool_paths() if p])


def open_path(p, reveal=False):
    """Open a file/folder with the system (Explorer / Finder / the Linux desktop's file manager), or show it
    selected (on Linux: its folder is opened, since there's no common way to select a file)."""
    import subprocess
    p = str(p)
    if SYSTEM == "Windows":
        if reveal:
            # one quoted argument: Explorer splits an unquoted path at commas
            subprocess.Popen(f'explorer /select,"{p}"')
        else:
            os.startfile(p)  # noqa: S606
    elif SYSTEM == "Darwin":
        subprocess.Popen(["open", "-R", p] if reveal else ["open", p])
    else:
        subprocess.Popen(["xdg-open", str(Path(p).parent) if reveal else p])


def notify(msg, title=APP_NAME):
    """A plain message box (used before the window exists). On Linux, zenity or kdialog shows it when one is
    installed (most desktops have one); otherwise the message only goes to the terminal."""
    print(msg)
    try:
        if SYSTEM == "Windows":
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, msg, title, 0x40)
        elif SYSTEM == "Darwin":
            import subprocess
            subprocess.run(["osascript", "-e", f'display dialog {json_str(msg)} with title {json_str(title)} '
                                               'buttons {"OK"} default button 1'], check=False)
        else:
            import shutil
            import subprocess
            if shutil.which("zenity"):
                subprocess.run(["zenity", "--info", "--title", title, "--text", msg, "--no-markup"], check=False)
            elif shutil.which("kdialog"):
                subprocess.run(["kdialog", "--title", title, "--msgbox", msg], check=False)
    except Exception:
        pass


def json_str(s):
    import json
    return json.dumps(s)
