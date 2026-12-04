#!/bin/bash
# Builds Kanzen for macOS:  dist/Kanzen.app  and  dist/Kanzen-mac.dmg
# Needs Python 3.13 (python.org installer or Homebrew). Run on the kind of Mac you target
# (Apple Silicon builds run on M1+ Macs; build on an Intel Mac for Intel).
set -euo pipefail
cd "$(dirname "$0")"
DIST="${KANZEN_DIST:-$PWD/dist}"
BENV="$HOME/.kanzen/buildenv"
PY="${PYTHON:-python3}"
[ -x "$BENV/bin/python" ] || "$PY" -m venv "$BENV"
"$BENV/bin/python" -m pip install --disable-pip-version-check -q -r requirements-build.txt
"$BENV/bin/python" packaging/make_icons.py
"$BENV/bin/python" -m PyInstaller --noconfirm --clean --distpath "$DIST" --workpath "${TMPDIR:-/tmp}/kanzen-build" packaging/Kanzen.spec
# ad-hoc signature so Gatekeeper accepts the bundle after "Open" (no Apple developer account needed)
codesign --force --deep --sign - "$DIST/Kanzen.app" || true
rm -f "$DIST/Kanzen-mac.dmg"
STAGE="$(mktemp -d)"
cp -R "$DIST/Kanzen.app" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname Kanzen -srcfolder "$STAGE" -ov -format UDZO "$DIST/Kanzen-mac.dmg"
rm -rf "$STAGE"
echo "Done: $DIST/Kanzen.app and $DIST/Kanzen-mac.dmg"
