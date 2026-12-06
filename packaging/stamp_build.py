"""Writes build.json next to the built program, so an installed copy can tell when a newer build exists,
and puts the licence files next to it: the app's own, the GPL and AGPL texts, and each bundled library's.

    python packaging/stamp_build.py <dist folder>     write <dist>/<app>/build.json
    python packaging/stamp_build.py --version         print the app version (from kanzen/paths.py)

A build meant for other people (made on GitHub, or with KANZEN_RELEASE=1) leaves out the build folder's path:
it would be a path on the builder's computer, and such a build has no folder to update itself from.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def version():
    return re.search(r'^VERSION = "([^"]+)"', (ROOT / "kanzen" / "paths.py").read_text(encoding="utf-8"), re.M)[1]


def app_name():
    return re.search(r'^APP_NAME = "([^"]+)"', (ROOT / "kanzen" / "paths.py").read_text(encoding="utf-8"), re.M)[1]


def commit():
    try:
        h = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        return h + ("+changes" if h and dirty else "")
    except OSError:
        return ""


# In requirements-lock.txt but not inside the build: they only run while building.
# (setuptools is not one of them: PyInstaller packs parts of it into every build.)
BUILD_ONLY = {"altgraph", "pefile", "pyinstaller-hooks-contrib", "pywin32-ctypes"}
LICENCE_FILE = re.compile(r"(^|/)(licen[cs]e|copying|notice|authors)[^/]*$", re.I)


def locked_packages():
    names = []
    for line in (ROOT / "requirements-lock.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*([A-Za-z0-9_.-]+)==", line)
        if m and m[1].lower().replace("_", "-") not in BUILD_ONLY:
            names.append(m[1])
    return names


def copy_package_licences(out):
    """Each bundled library's licence files, from the build environment, into <out>/LICENSES/packages/<name>-<version>.
    PyInstaller leaves package metadata out of a build, so they wouldn't be in it otherwise."""
    from importlib import metadata
    dest = Path(out) / "LICENSES" / "packages"
    copied, missing = [], []
    for name in locked_packages():
        try:
            d = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            missing.append(name)
            continue
        folder = dest / f"{d.metadata['Name']}-{d.version}"
        folder.mkdir(parents=True, exist_ok=True)
        found = 0
        for f in d.files or []:
            if ".dist-info/" in f.as_posix() and LICENCE_FILE.search(f.as_posix()) and Path(d.locate_file(f)).is_file():
                shutil.copy2(d.locate_file(f), folder / f.name)
                found += 1
        if not found:                       # no licence file in the package: say what its metadata says
            lines = [f"{d.metadata['Name']} {d.version}"]
            lines += [f"{k}: {v}" for k in ("License-Expression", "License", "Home-page") for v in [d.metadata.get(k)] if v]
            lines += [v for v in d.metadata.get_all("Classifier") or [] if v.startswith("License")]
            lines += [v for v in d.metadata.get_all("Project-URL") or []]
            (folder / "LICENSE-from-metadata.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        copied.append(folder.name)
    py = Path(sys.base_prefix) / "LICENSE.txt"          # the Python runtime's own licence
    if py.is_file():
        folder = dest / f"Python-{sys.version.split()[0]}"
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(py, folder / "LICENSE.txt")
        copied.append(folder.name)
    return copied, missing


if __name__ == "__main__":
    if sys.argv[1:] == ["--version"]:
        print(version())
        sys.exit()
    dist = Path(sys.argv[1]).resolve()
    release = bool(os.environ.get("KANZEN_RELEASE") or os.environ.get("GITHUB_ACTIONS"))
    info = {"version": version(), "build": datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S"), "commit": commit()}
    if not release:
        info["dist"] = str(dist)
    out = dist / app_name()
    bundle = dist / (app_name() + ".app") / "Contents" / "Resources"
    if bundle.is_dir():                     # a Mac build: the .app is what ships, and its files live in here
        out = bundle
    (out / "build.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):         # next to the program, where people look
        shutil.copy2(ROOT / name, out / (name + ".txt" if "." not in name else name))
    shutil.copytree(ROOT / "LICENSES", out / "LICENSES", dirs_exist_ok=True)
    copied, missing = copy_package_licences(out)
    print(f"licences: {len(copied)} packages" + (f"; not installed here: {', '.join(missing)}" if missing else ""))
    print("build.json:", info)
