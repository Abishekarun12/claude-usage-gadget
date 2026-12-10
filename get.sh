#!/usr/bin/env bash
# One-line installer for Claude Usage Gadget — developed by Abishek Arunachalam
#   curl -fsSL https://raw.githubusercontent.com/Abishekarun12/claude-usage-gadget/main/get.sh | bash
# Downloads the latest release, checks its SHA-256 checksum, then runs install.sh.
set -euo pipefail
REPO="Abishekarun12/claude-usage-gadget"
BASE="${CUG_BASE:-https://github.com/$REPO/releases/latest/download}"

if [ "$(id -u)" -eq 0 ]; then
  echo "Run this as your normal user (not with sudo); it asks for your password when needed."
  exit 1
fi
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
cd "$TMP"
echo "==> Downloading the latest Claude Usage Gadget…"
curl -fsSL -o claude-usage-gadget.zip "$BASE/claude-usage-gadget.zip"
curl -fsSL -o SHA256SUMS "$BASE/SHA256SUMS"
echo "==> Checking the download…"
sha256sum -c --ignore-missing SHA256SUMS
if command -v unzip >/dev/null; then
  unzip -q claude-usage-gadget.zip
else
  python3 -m zipfile -e claude-usage-gadget.zip .
fi
cd claude-usage-gadget
if [ -r /dev/tty ] && { : </dev/tty; } 2>/dev/null; then
  bash ./install.sh "$@" </dev/tty      # keep the terminal for sudo prompts (curl | bash)
else
  bash ./install.sh "$@"
fi
