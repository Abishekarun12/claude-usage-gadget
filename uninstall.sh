#!/usr/bin/env bash
# Removes Claude Usage Gadget. Add --purge to also delete your settings (incl. saved cookie).
set -eu
APP_ID="claude-usage-gadget"
# take the gadget's hooks out of Claude Code's settings (~/.claude/settings.json) first
if [ -f "$HOME/.local/share/$APP_ID/claude_usage_gadget.py" ]; then
  python3 "$HOME/.local/share/$APP_ID/claude_usage_gadget.py" --claude-live off >/dev/null 2>&1 || true
fi
pkill -f "$HOME/.local/share/$APP_ID/claude_usage_gadget.py" 2>/dev/null || true
pkill -f "$HOME/.local/bin/$APP_ID" 2>/dev/null || true
rm -f  "$HOME/.local/bin/$APP_ID" \
       "$HOME/.local/share/applications/$APP_ID.desktop" \
       "$HOME/.config/autostart/$APP_ID.desktop"
rm -rf "$HOME/.local/share/$APP_ID" "$HOME/.cache/$APP_ID" "$HOME/.local/state/$APP_ID"
EXT_UUID="claude-usage@claude-usage-gadget"
gnome-extensions disable "$EXT_UUID" 2>/dev/null || true
rm -rf "$HOME/.local/share/gnome-shell/extensions/$EXT_UUID"
if [ "${1:-}" = "--purge" ]; then
  rm -rf "$HOME/.config/$APP_ID"
  rm -rf "${XDG_DATA_HOME:-$HOME/.local/share}/claude-usage-gadget"   # saved Personal/Office logins
  echo "Removed the gadget, its settings and the saved Personal/Office logins."
else
  echo "Removed the gadget. Settings kept in ~/.config/$APP_ID and saved Personal/Office logins kept (use --purge to delete them)."
fi
