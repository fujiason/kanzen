#!/bin/bash
# Builds Kanzen for macOS (Apple Silicon) into <dist> = ./dist:
#   <dist>/Kanzen.app                      the app, ad-hoc signed (no Apple developer account), with build.json
#   <dist>/Kanzen-<version>-mac.dmg        the disk image people download (set KANZEN_DMG to name it otherwise)
# Needs Python 3.13 from python.org: Homebrew's Python is made only for the macOS it was installed on, so an
# app built with it won't open on older Macs (packaging/check_mac_app.py stops the build if that happens).
# Set PYTHON to use another Python 3.13, KANZEN_DIST to build somewhere else, KANZEN_BUILDENV to keep the
# build's Python environment somewhere else. Library versions come from requirements-lock.txt.
# Set KANZEN_RELEASE=1 for a build you'll give to other people: it leaves this computer's paths out of build.json.
set -euo pipefail
cd "$(dirname "$0")"
DIST="${KANZEN_DIST:-$PWD/dist}"
BENV="${KANZEN_BUILDENV:-$HOME/.kanzen/buildenv}"
ORG_PY=/Library/Frameworks/Python.framework/Versions/3.13/bin/python3.13
if [ -n "${PYTHON:-}" ]; then PY="$PYTHON"; elif [ -x "$ORG_PY" ]; then PY="$ORG_PY"; else PY=python3.13; fi
[ -x "$BENV/bin/python" ] || { echo "Creating the build environment in $BENV ..."; "$PY" -m venv "$BENV"; }
"$BENV/bin/python" -m pip install --disable-pip-version-check -q -r requirements-build.txt -c requirements-lock.txt
"$BENV/bin/python" packaging/make_icons.py
# PyInstaller imports kanzen, which makes its settings folder: give it a throwaway one, not this user's
THROWAWAY="$(mktemp -d)"
trap 'rm -rf "$THROWAWAY"' EXIT
KANZEN_DATA="$THROWAWAY" "$BENV/bin/python" -m PyInstaller --noconfirm --clean --distpath "$DIST" --workpath "${TMPDIR:-/tmp}/kanzen-build" packaging/Kanzen.spec
"$BENV/bin/python" packaging/stamp_build.py "$DIST"
"$BENV/bin/python" packaging/check_mac_app.py "$DIST/Kanzen.app"
VER="$("$BENV/bin/python" packaging/stamp_build.py --version)"
# ad-hoc signature, made after build.json and the licences are in, so the whole bundle is sealed
codesign --force --deep --sign - "$DIST/Kanzen.app"
codesign --verify --deep --strict "$DIST/Kanzen.app"
DMG="$DIST/${KANZEN_DMG:-Kanzen-$VER-mac.dmg}"
rm -f "$DMG"
STAGE="$(mktemp -d)"
cp -R "$DIST/Kanzen.app" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname Kanzen -srcfolder "$STAGE" -ov -format UDZO "$DMG"
rm -rf "$STAGE"
echo "Done: $DIST/Kanzen.app and $DMG  (version $VER)"
