#!/usr/bin/env bash
#
# Reminders installer (per-user, no root needed except for system packages)
# Usage: bash install.sh [--yes] [--no-deps]
#
set -euo pipefail

APP="reminders"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DATA_FILE="$HOME/.local/share/reminders/reminders.json"
DESKTOP_ID="local.reminders.desktop"
ASSUME_YES=0
CHECK_DEPS=1

if [ -t 1 ]; then B=$'\e[1m'; G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; N=$'\e[0m'
else B=""; G=""; Y=""; R=""; N=""; fi
info() { printf '%s==>%s %s\n' "$G$B" "$N" "$*"; }
warn() { printf '%s!!%s  %s\n' "$Y$B" "$N" "$*" >&2; }
die()  { printf '%sxx%s  %s\n' "$R$B" "$N" "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
Usage: bash install.sh [options]
  -y, --yes      don't ask before installing missing system packages
      --no-deps  skip dependency checks
  -h, --help     show this help
EOF
}

for arg in "$@"; do
  case "$arg" in
    -y|--yes) ASSUME_YES=1 ;;
    --no-deps) CHECK_DEPS=0 ;;
    -h|--help) usage; exit 0 ;;
    *) usage; die "Unknown option: $arg" ;;
  esac
done

[ "$(id -u)" -ne 0 ] || die "Run this as your normal user, not root (reminders are per-user)."
[ -f "$SRC_DIR/reminders.py" ] || die "reminders.py not found next to install.sh"
[ -f "$SRC_DIR/data/$DESKTOP_ID.in" ] || die "data/$DESKTOP_ID.in not found next to install.sh"

have_gtk() {
  python3 -c 'import gi; gi.require_version("Gtk", "3.0"); gi.require_version("Gdk", "3.0"); from gi.repository import Gtk, Gdk' >/dev/null 2>&1
}

install_pkgs() {
  local cmd=""
  if command -v dnf >/dev/null 2>&1; then
    cmd="sudo dnf install -y python3-gobject gtk3 libnotify libcanberra-gtk3"
  elif command -v apt-get >/dev/null 2>&1; then
    cmd="sudo apt-get install -y python3-gi gir1.2-gtk-3.0 libnotify-bin"
  elif command -v pacman >/dev/null 2>&1; then
    cmd="sudo pacman -S --needed python-gobject gtk3 libnotify libcanberra"
  elif command -v zypper >/dev/null 2>&1; then
    cmd="sudo zypper install -y python3-gobject typelib-1_0-Gtk-3_0 libnotify-tools"
  fi
  [ -n "$cmd" ] || die "GTK 3 for Python (PyGObject) is missing and I don't know your package manager. Install PyGObject + GTK 3, then re-run."

  warn "GTK 3 for Python (PyGObject) is missing. Needed packages:"
  echo "    $cmd"
  if [ "$ASSUME_YES" -ne 1 ]; then
    { : </dev/tty; } 2>/dev/null || die "No terminal to ask on. Run the command above yourself (or re-run with --yes)."
    read -r -p "    Run it now? [Y/n] " ans </dev/tty
    case "${ans:-Y}" in
      [Yy]*) ;;
      *) die "Install the packages above, then re-run this installer." ;;
    esac
  fi
  bash -c "$cmd"
}

if [ "$CHECK_DEPS" -eq 1 ]; then
  info "Checking dependencies"
  command -v python3 >/dev/null 2>&1 || die "python3 is required."
  have_gtk || { install_pkgs; have_gtk || die "GTK 3 for Python still not importable after install."; }

  command -v systemctl >/dev/null 2>&1 || die "systemd is required (user timers do the scheduling)."
  systemctl --user show-environment >/dev/null 2>&1 \
    || warn "Can't reach your systemd user session right now. Install will continue, but reminders only work from a normal desktop login."

  command -v notify-send >/dev/null 2>&1 \
    || warn "notify-send not found: the popup still works, but the backup notification won't."
  command -v canberra-gtk-play >/dev/null 2>&1 \
    || warn "canberra-gtk-play not found: reminders will ring silently."
fi

info "Installing program to $BIN_DIR/$APP"
mkdir -p "$BIN_DIR" "$APPS_DIR"
install -m 755 "$SRC_DIR/reminders.py" "$BIN_DIR/$APP"

info "Adding app-menu entry"
rm -f "$APPS_DIR/reminders.desktop"   # name used by early manual installs
sed "s|@BIN@|$BIN_DIR/$APP|g" "$SRC_DIR/data/$DESKTOP_ID.in" > "$APPS_DIR/$DESKTOP_ID"
chmod 644 "$APPS_DIR/$DESKTOP_ID"
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
fi

if [ -s "$DATA_FILE" ]; then
  info "Found your saved reminders, re-creating their timers"
  "$BIN_DIR/$APP" --sync || warn "Couldn't rebuild timers now. Run '$APP --sync' from a desktop session."
fi

case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) warn "$BIN_DIR is not in your PATH. The app-menu entry works anyway; to run it from a terminal add it to PATH." ;;
esac

echo
info "Done! Open ${B}Reminders${N} from your app menu."
