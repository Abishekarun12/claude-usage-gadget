#!/bin/bash
# Builds the macOS app (Apple Silicon, M1 and newer):
#   dist/Claude Usage Gadget.app
#   dist/ClaudeUsageGadget-mac.dmg      open it and drag the app to Applications
#
# Run on an Apple Silicon Mac from the repo root:   bash packaging/mac/build.sh
# Needs Python 3.12 (python.org or Homebrew) and Homebrew (for the cairo library).
set -euo pipefail
cd "$(dirname "$0")/../.."

APP="Claude Usage Gadget"
VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' claude_usage_gadget.py | head -1)"
PY="${PYTHON:-python3}"
echo "Building $APP $VERSION for macOS (arm64)"

if [ "$(uname -m)" != "arm64" ]; then
  echo "This build is for Apple Silicon; run it on an M-series Mac." >&2
  exit 1
fi

# pycairo needs the cairo library
command -v brew >/dev/null && brew list cairo >/dev/null 2>&1 || brew install cairo pkg-config
"$PY" -m pip install --upgrade pip
"$PY" -m pip install -r packaging/mac/requirements.txt

rm -rf build dist
"$PY" -m PyInstaller --noconfirm --clean --windowed \
  --name "$APP" \
  --icon packaging/mac/app.icns \
  --osx-bundle-identifier io.github.claudeusagegadget \
  --target-arch arm64 \
  --hidden-import look_mac --hidden-import paths --hidden-import hookclient --hidden-import hooks_setup \
  --exclude-module gi --exclude-module look --exclude-module look_win --exclude-module tkinter \
  windows_app.py

PLIST="dist/$APP.app/Contents/Info.plist"
# menu-bar app: no Dock icon
plutil -replace LSUIElement -bool true "$PLIST"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$PLIST"
plutil -replace CFBundleVersion -string "$VERSION" "$PLIST"
plutil -replace NSHumanReadableCopyright -string "© 2026 Abishek Arunachalam. MIT licence." "$PLIST"
# asked once, the first time the app opens Terminal or changes the wallpaper
plutil -replace NSAppleEventsUsageDescription -string \
  "Claude Usage Gadget opens Terminal to continue your Claude Code chats and changes the wallpaper when you switch between Personal and Office." "$PLIST"
plutil -replace LSMinimumSystemVersion -string "12.0" "$PLIST"

# changing Info.plist breaks the signature: sign again (ad-hoc, as Apple Silicon requires)
codesign --force --deep --sign - "dist/$APP.app"
codesign --verify --deep --strict "dist/$APP.app"

# smoke test: the app must start and load every module
"dist/$APP.app/Contents/MacOS/$APP" --version

# DMG: the app plus a shortcut to Applications to drag it onto
rm -rf build/dmg && mkdir -p build/dmg
cp -R "dist/$APP.app" build/dmg/
ln -s /Applications build/dmg/Applications
hdiutil create -volname "$APP $VERSION" -srcfolder build/dmg -ov -format UDZO \
  dist/ClaudeUsageGadget-mac.dmg

ls -lh dist/ClaudeUsageGadget-mac.dmg
