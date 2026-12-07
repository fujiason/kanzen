#!/bin/bash
# Builds Kanzen for Linux (x86_64 or arm64, whichever this computer is) into <dist> = ./dist:
#   <dist>/Kanzen/Kanzen                        the app (a folder; run Kanzen inside it), with build.json and icon.png
#   <dist>/Kanzen-<version>-linux-<arch>.tar.gz  the same folder, packed to hand to other people
# The window uses WebKitGTK through PyGObject. The build needs these system packages first
# (Debian/Ubuntu names; Fedora's are in the README):
#   python3.13 python3.13-venv python3.13-dev build-essential libgirepository-2.0-dev libcairo2-dev pkg-config
#   gir1.2-webkit2-4.1 gir1.2-girepository-3.0
# Optional, for converting .cbr and .cb7 files: libarchive-tools (bsdtar).
# A build runs on Linux versions with the same or a newer glibc than the one it was built on, so build on the
# oldest one you want it to run on.
# Set PYTHON to use another Python 3.13, KANZEN_DIST to build somewhere else, KANZEN_BUILDENV to keep the
# build's Python environment somewhere else. Library versions come from requirements-lock.txt.
# Set KANZEN_RELEASE=1 for a build you'll give to other people: it leaves this computer's paths out of build.json.
set -euo pipefail
cd "$(dirname "$0")"
DIST="${KANZEN_DIST:-$PWD/dist}"
BENV="${KANZEN_BUILDENV:-$HOME/.kanzen/buildenv-linux}"
PY="${PYTHON:-python3.13}"
[ -x "$BENV/bin/python" ] || { echo "Creating the build environment in $BENV ..."; "$PY" -m venv "$BENV"; }
"$BENV/bin/python" -m pip install --disable-pip-version-check -q -r requirements-build.txt -c requirements-lock.txt
# PyGObject is how pywebview reaches GTK and WebKitGTK on Linux; it is only needed here, so it isn't in the lock file
"$BENV/bin/python" -m pip install --disable-pip-version-check -q "PyGObject>=3.50,<4"
"$BENV/bin/python" -c "import gi; gi.require_version('Gtk', '3.0'); gi.require_version('WebKit2', '4.1')" || {
  echo "GTK or WebKitGTK is missing: install the system packages listed at the top of build_linux.sh."; exit 1; }
"$BENV/bin/python" packaging/make_icons.py
# PyInstaller imports kanzen, which makes its settings folder: give it a throwaway one, not this user's
THROWAWAY="$(mktemp -d)"
trap 'rm -rf "$THROWAWAY"' EXIT
KANZEN_DATA="$THROWAWAY" "$BENV/bin/python" -m PyInstaller --noconfirm --clean --distpath "$DIST" --workpath "${TMPDIR:-/tmp}/kanzen-build" packaging/Kanzen.spec
"$BENV/bin/python" packaging/stamp_build.py "$DIST"
cp packaging/build/icon.png "$DIST/Kanzen/icon.png"       # for a menu entry (see the README)
VER="$("$BENV/bin/python" packaging/stamp_build.py --version)"
ARCH="$(uname -m)"
TGZ="$DIST/Kanzen-$VER-linux-$ARCH.tar.gz"
rm -f "$TGZ"
tar -C "$DIST" -czf "$TGZ" Kanzen
echo "Done: $DIST/Kanzen/Kanzen and $TGZ  (version $VER)"
