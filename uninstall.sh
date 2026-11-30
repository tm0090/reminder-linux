#!/usr/bin/env bash
#
# Reminders uninstaller
# Usage: bash uninstall.sh [--purge]
#   --purge  also delete your saved reminders list
#
set -uo pipefail

APP="reminders"
BIN="$HOME/.local/bin/$APP"
APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
UNIT_DIR="$HOME/.config/systemd/user"
DATA_DIR="$HOME/.local/share/reminders"
PURGE=0

case "${1:-}" in
  "") ;;
  --purge) PURGE=1 ;;
  -h|--help) echo "Usage: bash uninstall.sh [--purge]"; exit 0 ;;
  *) echo "Unknown option: $1" >&2; exit 1 ;;
esac

echo "==> Stopping and removing reminder timers"
if command -v systemctl >/dev/null 2>&1; then
  for t in "$UNIT_DIR"/reminderapp-*.timer; do
    [ -e "$t" ] || continue
    systemctl --user disable --now "$(basename "$t")" >/dev/null 2>&1 || true
  done
  systemctl --user stop 'reminderapp-snooze-*' >/dev/null 2>&1 || true
fi
rm -f "$UNIT_DIR"/reminderapp-*.timer "$UNIT_DIR"/reminderapp-*.service
command -v systemctl >/dev/null 2>&1 && systemctl --user daemon-reload >/dev/null 2>&1

echo "==> Removing program and menu entry"
rm -f "$BIN" "$APPS_DIR/local.reminders.desktop" "$APPS_DIR/reminders.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS_DIR" >/dev/null 2>&1

if [ "$PURGE" -eq 1 ]; then
  rm -rf "$DATA_DIR"
  echo "==> Deleted your saved reminders"
else
  echo "==> Kept your saved reminders in $DATA_DIR (use --purge to delete them)"
fi
echo "Done."
