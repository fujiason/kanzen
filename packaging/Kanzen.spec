# PyInstaller build recipe for Kanzen (Windows .exe folder, macOS .app, Linux folder).
# Run through build_windows.bat / build_mac.sh / build_linux.sh, or:  pyinstaller packaging/Kanzen.spec
import os
import sys

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
KCC = os.path.join(ROOT, "vendor", "kcc")
sys.path[:0] = [ROOT, KCC]
ICONS = os.path.join(SPECPATH, "build")
MAC = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")
import re
_PATHS = open(os.path.join(ROOT, "kanzen", "paths.py"), encoding="utf-8").read()
VERSION = re.search(r'^VERSION = "([^"]+)"', _PATHS, re.M)[1]
APP_NAME = re.search(r'^APP_NAME = "([^"]+)"', _PATHS, re.M)[1]      # the program's file name follows the app's name

# KCC's converter modules (its Qt window, KCC_gui/KCC_ui*, is not used)
kcc_modules = [m for m in collect_submodules("kindlecomicconverter") if not m.rsplit(".", 1)[-1].startswith("KCC_")]

a = Analysis(
    [os.path.join(ROOT, "Kanzen.pyw")],
    pathex=[ROOT, KCC],
    datas=[
        (os.path.join(ROOT, "kanzen", "static"), os.path.join("kanzen", "static")),
        (os.path.join(KCC, "LICENSE.txt"), os.path.join("vendor", "kcc")),
        (os.path.join(ROOT, "LICENSE"), "."),                     # shown in Settings > About
        (os.path.join(ROOT, "THIRD_PARTY_NOTICES.md"), "."),
        (os.path.join(ROOT, "LICENSES"), "LICENSES"),             # full GPL-3.0 and AGPL-3.0 texts
    ],
    hiddenimports=kcc_modules + collect_submodules("kanzen") + ["natsort", "slugify", "distro", "psutil"]
    + (["_cffi_backend"] if MAC or LINUX else []),   # mozjpeg-lossless-optimization needs it; PyInstaller misses it there
    excludes=["PySide6", "PyQt5", "PyQt6", "tkinter", "raven", "kindlecomicconverter.KCC_gui",
              "kindlecomicconverter.KCC_ui", "kindlecomicconverter.KCC_ui_editor", "kindlecomicconverter.KCC_rc"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name=APP_NAME,
    console=False,                      # a windowed app; KCC's output goes to a log file instead
    icon=None if LINUX else os.path.join(ICONS, "icon.icns" if MAC else "icon.ico"),   # Linux: the .desktop file has it
    argv_emulation=False,
    target_arch="arm64" if MAC else None,      # Apple Silicon Macs (M1 and later)
)
coll = COLLECT(exe, a.binaries, a.datas, name=APP_NAME)
if MAC:
    app = BUNDLE(
        coll,
        name=APP_NAME + ".app",
        icon=os.path.join(ICONS, "icon.icns"),
        bundle_identifier="io.github.fujiason.kanzen",
        version=VERSION,
        info_plist={
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleShortVersionString": VERSION,
            "CFBundleVersion": VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "14.0",       # NumPy's arm64 wheels need macOS 14 (Sonoma)
            "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
        },
    )
