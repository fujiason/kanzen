"""Checks a built Kanzen.app before it is packed into a .dmg (run by build_mac.sh):

    python packaging/check_mac_app.py dist/Kanzen.app

Fails when a program or library inside needs a newer macOS than Info.plist promises (LSMinimumSystemVersion),
or isn't built for arm64. Both happen quietly when the build's Python comes from Homebrew: its libraries are
made for the macOS they were installed on, so the app would refuse to open on older Macs.
"""
import plistlib
import re
import subprocess
import sys
from pathlib import Path


def version_tuple(v):
    return tuple(int(x) for x in v.split("."))


def minos(f):
    """The lowest macOS this Mach-O file runs on (per architecture), or None for a file that isn't one."""
    r = subprocess.run(["vtool", "-show-build", str(f)], capture_output=True, text=True)
    if r.returncode:
        return None
    return re.findall(r"^\s*minos\s+([\d.]+)", r.stdout, re.M)


def problems(app):
    app = Path(app)
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    floor = version_tuple(info["LSMinimumSystemVersion"])
    found = []
    for f in sorted(p for p in app.rglob("*") if p.is_file() and not p.is_symlink()):
        with open(f, "rb") as fh:
            magic = fh.read(4)
        if magic not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):     # not 64-bit Mach-O or a universal (fat) file
            continue
        need = minos(f)
        if need and max(version_tuple(v) for v in need) > floor:
            found.append(f"{f.relative_to(app)} needs macOS {max(need, key=version_tuple)}")
        archs = subprocess.run(["lipo", "-archs", str(f)], capture_output=True, text=True).stdout.split()
        if archs and "arm64" not in archs:
            found.append(f"{f.relative_to(app)} has no arm64 code ({' '.join(archs)})")
    return info["LSMinimumSystemVersion"], found


if __name__ == "__main__":
    floor, found = problems(sys.argv[1])
    if found:
        print(f"The app says it runs on macOS {floor}, but:")
        print("\n".join("  " + x for x in found))
        print("Build with Python from python.org (it is made for older macOS), not Homebrew's.")
        sys.exit(1)
    print(f"Every program and library in the app runs on macOS {floor} and on arm64.")
