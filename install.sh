#!/usr/bin/env bash
# Installer for Claude Usage Gadget (Linux). Run as your normal user, NOT with sudo.
set -euo pipefail

APP_ID="claude-usage-gadget"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="$HOME/.local/share/$APP_ID"
BIN_DIR="$HOME/.local/bin"
APPS_DIR="$HOME/.local/share/applications"
AUTOSTART_DIR="$HOME/.config/autostart"

UPDATE=0
[ "${1:-}" = "--update" ] && UPDATE=1   # used by the in-app updater: no sudo, no prompts
NEW_VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$SRC_DIR/claude_usage_gadget.py" | head -1)"

say()  { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!! \033[0m %s\n' "$*"; }

if [ "$(id -u)" -eq 0 ]; then
  echo "Please run this as your normal user (it will ask for sudo only to install packages)."
  exit 1
fi

# ---------------------------------------------------------------- packages
echo "Claude Usage Gadget $NEW_VERSION — developed by Abishek Arunachalam"
if [ "$UPDATE" = "1" ]; then
  say "Updating to $NEW_VERSION (system packages are already installed)"
else
say "Installing system packages (GTK, AppIndicator, notifications)…"
if command -v apt-get >/dev/null; then
  PKGS="python3 librsvg2-common python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-3.0 gir1.2-notify-0.7 libnotify-bin"
  if apt-cache show gir1.2-ayatanaappindicator3-0.1 >/dev/null 2>&1; then
    PKGS="$PKGS gir1.2-ayatanaappindicator3-0.1"
  else
    PKGS="$PKGS gir1.2-appindicator3-0.1"
  fi
  if command -v gnome-shell >/dev/null; then
    PKGS="$PKGS gnome-shell-extension-appindicator"
  fi
  sudo apt-get update -qq || true
  # Don't abort if apt fails because of some OTHER broken package on the system
  # (e.g. a half-configured NVIDIA/kernel module). We verify what we need below.
  # shellcheck disable=SC2086
  sudo apt-get install -y $PKGS || warn "apt reported errors (possibly from unrelated packages) — checking what the gadget needs…"
elif command -v dnf >/dev/null; then
  sudo dnf install -y python3-gobject python3-cairo gtk3 libnotify libayatana-appindicator-gtk3 \
    gnome-shell-extension-appindicator || sudo dnf install -y python3-gobject python3-cairo gtk3 libnotify libappindicator-gtk3
elif command -v pacman >/dev/null; then
  sudo pacman -S --needed --noconfirm python-gobject python-cairo gtk3 libnotify libayatana-appindicator \
    gnome-shell-extension-appindicator || true
elif command -v zypper >/dev/null; then
  sudo zypper install -y python3-gobject python3-gobject-cairo python3-cairo python3-gobject-Gdk typelib-1_0-Gtk-3_0 libnotify-tools \
    typelib-1_0-AyatanaAppIndicator3-0_1 gnome-shell-extension-appindicator || true
else
  warn "Unknown package manager. Install manually: PyGObject, GTK 3, libnotify, (Ayatana)AppIndicator3."
fi

fi  # end of package install (skipped with --update)

# ---------------------------------------------------------------- verify
say "Checking required libraries…"
if ! python3 - <<'PY'
import sys, gi
missing = []
for mod, ver in (("Gtk", "3.0"), ("Notify", "0.7")):
    try:
        gi.require_version(mod, ver); __import__("gi.repository." + mod)
    except Exception:
        missing.append(mod)
ind = False
for name in ("AyatanaAppIndicator3", "AppIndicator3"):
    try:
        gi.require_version(name, "0.1"); __import__("gi.repository." + name); ind = True; break
    except Exception:
        pass
if not ind:
    print("   (no AppIndicator library — a fallback window/icon will be used)")
try:
    import cairo; gi.require_foreign("cairo")
except Exception:
    missing.append("python3-gi-cairo (needed for the desktop gadget)")
if missing:
    print("   missing:", ", ".join(missing)); sys.exit(1)
print("   GTK, notifications" + (" and tray indicator" if ind else "") + ": OK")
PY
then
  echo "Required libraries are missing. Fix apt errors above (e.g. 'sudo apt -f install'), then re-run ./install.sh"
  if [ "$UPDATE" = "1" ]; then
    mkdir -p "$HOME/.cache/$APP_ID"
    printf '{"from": "%s", "to": "%s", "error": "missing libraries: run ./install.sh in a terminal"}\n' \
      "${CUG_UPDATE_FROM:-}" "$NEW_VERSION" > "$HOME/.cache/$APP_ID/update-result.json"
  fi
  exit 1
fi

# ---------------------------------------------------------------- files
say "Installing the gadget to $INSTALL_DIR"
mkdir -p "$INSTALL_DIR" "$BIN_DIR" "$APPS_DIR" "$AUTOSTART_DIR"
install -m 755 "$SRC_DIR/claude_usage_gadget.py" "$INSTALL_DIR/claude_usage_gadget.py"
install -m 644 "$SRC_DIR/desktop_gadget.py" "$INSTALL_DIR/desktop_gadget.py"
install -m 644 "$SRC_DIR/accounts.py" "$INSTALL_DIR/accounts.py"
install -m 644 "$SRC_DIR/look.py" "$INSTALL_DIR/look.py"
install -m 644 "$SRC_DIR/sessions.py" "$INSTALL_DIR/sessions.py"
install -m 644 "$SRC_DIR/updater.py" "$INSTALL_DIR/updater.py"
install -m 644 "$SRC_DIR/paths.py" "$INSTALL_DIR/paths.py"
install -m 644 "$SRC_DIR/models.py" "$INSTALL_DIR/models.py"
install -m 644 "$SRC_DIR/bridge.py" "$INSTALL_DIR/bridge.py"
install -m 644 "$SRC_DIR/live.py" "$INSTALL_DIR/live.py"
install -m 644 "$SRC_DIR/hooks_setup.py" "$INSTALL_DIR/hooks_setup.py"
install -m 644 "$SRC_DIR/hookclient.py" "$INSTALL_DIR/hookclient.py"
# stop an older running copy so the new version starts cleanly
pkill -f "$INSTALL_DIR/claude_usage_gadget.py" 2>/dev/null || true
pkill -f "$BIN_DIR/$APP_ID" 2>/dev/null || true
sleep 1
ln -sf "$INSTALL_DIR/claude_usage_gadget.py" "$BIN_DIR/$APP_ID"

# app icon
cat > "$INSTALL_DIR/icon.svg" <<'SVG'
<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 24 24">
  <circle cx="12" cy="12" r="9" fill="none" stroke="#888" stroke-opacity=".45" stroke-width="3.2"/>
  <circle cx="12" cy="12" r="9" fill="none" stroke="#d97757" stroke-width="3.2" stroke-linecap="round"
          stroke-dasharray="37.7 56.5" transform="rotate(-90 12 12)"/>
  <circle cx="12" cy="12" r="3" fill="#d97757"/>
</svg>
SVG

DESKTOP="[Desktop Entry]
Type=Application
Name=Claude Usage
Comment=Shows your Claude usage limits and notifies you at 50/75/90/100%
Exec=$BIN_DIR/$APP_ID
Icon=$INSTALL_DIR/icon.svg
Terminal=false
Categories=Utility;
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=10"

echo "$DESKTOP" > "$APPS_DIR/$APP_ID.desktop"
echo "$DESKTOP" > "$AUTOSTART_DIR/$APP_ID.desktop"
say "Added to the app menu and set to start automatically at login"

# ---------------------------------------------------------------- GNOME tray support
if command -v gnome-extensions >/dev/null; then
  for ext in ubuntu-appindicators@ubuntu.com appindicatorsupport@rgcjonas.gmail.com; do
    if gnome-extensions list 2>/dev/null | grep -q "^$ext\$"; then
      gnome-extensions enable "$ext" 2>/dev/null && say "Enabled GNOME tray extension ($ext)" && break
    fi
  done
  if ! gnome-extensions list --enabled 2>/dev/null | grep -Eq 'appindicator'; then
    warn "GNOME needs the 'AppIndicator and KStatusNotifierItem Support' extension to show tray icons."
    warn "If the icon doesn't appear: log out and back in, then run:"
    warn "  gnome-extensions enable ubuntu-appindicators@ubuntu.com   (Ubuntu)"
    warn "  gnome-extensions enable appindicatorsupport@rgcjonas.gmail.com   (other distros)"
  fi
fi

# ---------------------------------------------------------------- GNOME top-bar button
EXT_UUID="claude-usage@claude-usage-gadget"
EXT_NEEDS_RELOGIN=0
if command -v gnome-shell >/dev/null && [ -d "$SRC_DIR/gnome-extension/$EXT_UUID" ]; then
  EXT_DIR="$HOME/.local/share/gnome-shell/extensions/$EXT_UUID"
  say "Installing the top-bar button (GNOME Shell extension)"
  OLD_EXT_SUM="$(cat "$EXT_DIR"/* 2>/dev/null | sha256sum | cut -d' ' -f1)"
  mkdir -p "$EXT_DIR"
  cp -r "$SRC_DIR/gnome-extension/$EXT_UUID/." "$EXT_DIR/"
  NEW_EXT_SUM="$(cat "$EXT_DIR"/* 2>/dev/null | sha256sum | cut -d' ' -f1)"
  gsettings set org.gnome.shell disable-user-extensions false 2>/dev/null || true
  # add to the enabled list (takes effect now if GNOME already knows it, else after re-login)
  python3 - "$EXT_UUID" <<'PY' || true
import ast, subprocess, sys
uuid = sys.argv[1]
out = subprocess.run(["gsettings", "get", "org.gnome.shell", "enabled-extensions"],
                     capture_output=True, text=True).stdout.strip().replace("@as ", "")
items = ast.literal_eval(out) if out else []
if uuid not in items:
    items.append(uuid)
    subprocess.run(["gsettings", "set", "org.gnome.shell", "enabled-extensions", str(items)])
PY
  gnome-extensions enable "$EXT_UUID" 2>/dev/null || true
  # GNOME only (re)loads extension code at login, so a new or changed button
  # needs one log out / log in on Wayland.
  if [ "$OLD_EXT_SUM" != "$NEW_EXT_SUM" ] || [ "$UPDATE" = "0" ]; then
    EXT_NEEDS_RELOGIN=1
  fi
fi

case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) warn "$BIN_DIR is not in your PATH. Add it, or run the gadget as $BIN_DIR/$APP_ID" ;;
esac

# ---------------------------------------------------------------- auth check
if [ -f "$HOME/.claude/.credentials.json" ] || [ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]; then
  say "Found your Claude Code login — the gadget will use it automatically."
else
  warn "No Claude Code login found. Either run 'claude' and log in, or set a claude.ai cookie:"
  warn "  $APP_ID --set-cookie     (or tray menu → Set claude.ai cookie…)"
fi

if [ "$UPDATE" = "1" ]; then
  mkdir -p "$HOME/.cache/$APP_ID"
  printf '{"from": "%s", "to": "%s", "relogin": %s}\n' "${CUG_UPDATE_FROM:-}" "$NEW_VERSION" \
    "$([ "$EXT_NEEDS_RELOGIN" = "1" ] && echo true || echo false)" > "$HOME/.cache/$APP_ID/update-result.json"
fi

say "Starting the gadget…"
nohup "$BIN_DIR/$APP_ID" >/dev/null 2>&1 &
disown || true
say "Done! The gadget appears in the top-right of your screen; drag it where you like."
if [ "$EXT_NEEDS_RELOGIN" = "1" ]; then
  echo
  warn "IMPORTANT: log out and back in once now. GNOME only loads the top-bar button"
  warn "(click icon → meter) at login. Until then you'll still see the old text menu."
  warn "After logging back in, check it with:  gnome-extensions info $EXT_UUID"
fi
say "If something looks wrong, run:  $APP_ID --diagnose"
