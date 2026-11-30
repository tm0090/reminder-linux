#!/usr/bin/env bash
#
# Reminders: installer / updater / uninstaller (per-user, no root needed
# except for system packages).
#
# Interactive menu:   bash install.sh
# One-liner:          curl -fsSL https://raw.githubusercontent.com/tm0090/reminder-linux/main/install.sh | bash
#
# Options:
#   --install | --update   install or update without the menu
#   --uninstall            remove the app, keep saved reminders
#   --purge                remove the app AND delete saved reminders
#   --status               show what is installed
#   --remote               use files from GitHub even inside a local clone
#   --force                reinstall even if already up to date
#   -y, --yes              don't ask questions (assume yes)
#       --no-deps          skip dependency checks
#   -h, --help             show help
#
GH_USER="${REMINDERS_GH_USER:-tm0090}"
GH_REPO="${REMINDERS_GH_REPO:-reminder-linux}"
GH_BRANCH="${REMINDERS_GH_BRANCH:-main}"
RAW_BASE="https://raw.githubusercontent.com/$GH_USER/$GH_REPO/$GH_BRANCH"

# --- Make "curl ... | sh" work: this script needs bash -----------------------
if [ -z "${BASH_VERSION:-}" ]; then
  command -v bash >/dev/null 2>&1 || { echo "bash is required." >&2; exit 1; }
  if [ -f "$0" ]; then
    exec bash "$0" "$@"
  elif command -v curl >/dev/null 2>&1; then
    exec bash -c "$(curl -fsSL "$RAW_BASE/install.sh")" bash "$@"
  elif command -v wget >/dev/null 2>&1; then
    exec bash -c "$(wget -qO- "$RAW_BASE/install.sh")" bash "$@"
  fi
  echo "Please run this with bash." >&2
  exit 1
fi

set -euo pipefail

APP="reminders"
BIN_DIR="$HOME/.local/bin"
BIN="$BIN_DIR/$APP"
APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
UNIT_DIR="$HOME/.config/systemd/user"
DATA_DIR="$HOME/.local/share/reminders"
DATA_FILE="$DATA_DIR/reminders.json"
DESKTOP_ID="local.reminders.desktop"

ACTION=""
ASSUME_YES=0
CHECK_DEPS=1
FORCE=0
FORCE_REMOTE=0
PURGE=0
TMP=""
SRC=""
SRC_KIND=""

SELF="${BASH_SOURCE[0]:-}"
SRC_DIR=""
if [ -n "$SELF" ] && [ -f "$SELF" ]; then
  SRC_DIR="$(cd "$(dirname "$SELF")" && pwd)"
fi

if [ -t 1 ]; then B=$'\e[1m'; G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; N=$'\e[0m'
else B=""; G=""; Y=""; R=""; N=""; fi
info() { printf '%s==>%s %s\n' "$G$B" "$N" "$*"; }
warn() { printf '%s!!%s  %s\n' "$Y$B" "$N" "$*" >&2; }
die()  { printf '%sxx%s  %s\n' "$R$B" "$N" "$*" >&2; exit 1; }

cleanup() { [ -n "$TMP" ] && rm -rf "$TMP"; return 0; }
trap cleanup EXIT

usage() {
  cat <<'EOF'
Usage: bash install.sh [options]

With no options, an interactive menu is shown.

  --install, --update   install or update (no menu)
  --uninstall           remove the app, keep your saved reminders
  --purge               remove the app and delete your saved reminders
  --status              show what is installed
  --remote              use files from GitHub even inside a local clone
  --force               reinstall even if already up to date
  -y, --yes             don't ask questions (assume yes)
  --no-deps             skip dependency checks
  -h, --help            show this help
EOF
}

# --- Prompts (work even when the script itself is piped in) ------------------
have_tty() { { : </dev/tty; } 2>/dev/null; }

# confirm "question" default(Y|N)
confirm() {
  local q="$1" def="${2:-Y}" ans hint
  [ "$ASSUME_YES" -eq 1 ] && return 0
  have_tty || return 1
  if [ "$def" = "Y" ]; then hint="[Y/n]"; else hint="[y/N]"; fi
  read -r -p "    $q $hint " ans </dev/tty || ans=""
  ans="${ans:-$def}"
  case "$ans" in [Yy]*) return 0 ;; *) return 1 ;; esac
}

# --- Source handling ---------------------------------------------------------
download() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$1" -o "$2"
  elif command -v wget >/dev/null 2>&1; then
    wget -qO "$2" "$1"
  else
    die "curl or wget is required to download files."
  fi
}

# Sets SRC to a directory holding reminders.py and data/<desktop>.in
get_source() {
  [ -n "$SRC" ] && return 0
  TMP="$(mktemp -d)"
  if [ "$FORCE_REMOTE" -eq 0 ] && [ -n "$SRC_DIR" ] \
     && [ -f "$SRC_DIR/reminders.py" ] && [ -f "$SRC_DIR/data/$DESKTOP_ID.in" ]; then
    SRC="$SRC_DIR"
    SRC_KIND="local files in $SRC_DIR"
    return 0
  fi
  info "Downloading latest files from GitHub ($GH_USER/$GH_REPO, $GH_BRANCH)"
  mkdir -p "$TMP/src/data"
  download "$RAW_BASE/reminders.py" "$TMP/src/reminders.py" \
    || die "Could not download reminders.py. Check your connection and the repo name ($GH_USER/$GH_REPO)."
  download "$RAW_BASE/data/$DESKTOP_ID.in" "$TMP/src/data/$DESKTOP_ID.in" \
    || die "Could not download data/$DESKTOP_ID.in."
  [ "$(head -c 2 "$TMP/src/reminders.py")" = "#!" ] \
    || die "Downloaded reminders.py does not look right. Aborting."
  SRC="$TMP/src"
  SRC_KIND="GitHub ($GH_USER/$GH_REPO, $GH_BRANCH)"
}

render_desktop() { sed "s|@BIN@|$BIN|g" "$SRC/data/$DESKTOP_ID.in"; }

same_file() { [ -f "$1" ] && [ -f "$2" ] && cmp -s "$1" "$2"; }

# --- Dependencies ------------------------------------------------------------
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
  if [ "$ASSUME_YES" -ne 1 ] && ! have_tty; then
    die "No terminal to ask on. Run the command above yourself (or re-run with --yes)."
  fi
  confirm "Run it now?" Y || die "Install the packages above, then re-run this installer."
  if have_tty; then bash -c "$cmd" </dev/tty; else bash -c "$cmd"; fi
}

check_deps() {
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
}

# --- Actions -----------------------------------------------------------------
is_installed() { [ -f "$BIN" ]; }

timer_count() {
  local n=0 t
  for t in "$UNIT_DIR"/reminderapp-*.timer; do [ -e "$t" ] && n=$((n + 1)); done
  echo "$n"
}

do_install() {
  get_source
  local was=0 bin_same=0 desk_same=0
  is_installed && was=1
  same_file "$SRC/reminders.py" "$BIN" && bin_same=1
  render_desktop > "$TMP/desktop.rendered"
  same_file "$TMP/desktop.rendered" "$APPS_DIR/$DESKTOP_ID" && desk_same=1

  if [ "$was" -eq 1 ] && [ "$bin_same" -eq 1 ] && [ "$desk_same" -eq 1 ] && [ "$FORCE" -eq 0 ]; then
    info "Already up to date (source: $SRC_KIND). Nothing to change."
    info "Use --force to reinstall anyway."
    return 0
  fi

  if [ "$was" -eq 1 ]; then
    info "Updating Reminders (source: $SRC_KIND)"
  else
    info "Installing Reminders (source: $SRC_KIND)"
    [ "$CHECK_DEPS" -eq 1 ] && check_deps
  fi

  info "Installing program to $BIN"
  mkdir -p "$BIN_DIR" "$APPS_DIR"
  install -m 755 "$SRC/reminders.py" "$BIN"

  info "Adding app-menu entry"
  rm -f "$APPS_DIR/reminders.desktop"   # name used by early manual installs
  install -m 644 "$TMP/desktop.rendered" "$APPS_DIR/$DESKTOP_ID"
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
  fi

  if [ -s "$DATA_FILE" ]; then
    info "Re-creating timers for your saved reminders"
    "$BIN" --sync || warn "Couldn't rebuild timers now. Run '$APP --sync' from a desktop session."
  fi

  case ":$PATH:" in
    *":$BIN_DIR:"*) ;;
    *) warn "$BIN_DIR is not in your PATH. The app-menu entry works anyway; to run it from a terminal add it to PATH." ;;
  esac

  echo
  if [ "$was" -eq 1 ]; then
    info "Updated. Your saved reminders were kept."
  else
    info "Done! Open ${B}Reminders${N} from your app menu."
  fi
}

do_uninstall() {
  if ! is_installed && [ "$(timer_count)" -eq 0 ] && [ ! -d "$DATA_DIR" ]; then
    info "Reminders is not installed. Nothing to do."
    return 0
  fi

  if [ "$PURGE" -eq 1 ]; then
    warn "This will remove Reminders AND delete all your saved reminders."
  fi
  if [ "$ASSUME_YES" -ne 1 ] && have_tty; then
    confirm "Continue with uninstall?" N || { info "Cancelled."; return 0; }
  fi

  info "Stopping and removing reminder timers"
  if command -v systemctl >/dev/null 2>&1; then
    local t
    for t in "$UNIT_DIR"/reminderapp-*.timer; do
      [ -e "$t" ] || continue
      systemctl --user disable --now "$(basename "$t")" >/dev/null 2>&1 || true
    done
    systemctl --user stop 'reminderapp-snooze-*' >/dev/null 2>&1 || true
  fi
  rm -f "$UNIT_DIR"/reminderapp-*.timer "$UNIT_DIR"/reminderapp-*.service
  if command -v systemctl >/dev/null 2>&1; then
    systemctl --user daemon-reload >/dev/null 2>&1 || true
  fi

  info "Removing program and menu entry"
  rm -f "$BIN" "$APPS_DIR/$DESKTOP_ID" "$APPS_DIR/reminders.desktop"
  if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
  fi

  if [ "$PURGE" -eq 1 ]; then
    rm -rf "$DATA_DIR"
    info "Deleted your saved reminders"
  else
    info "Kept your saved reminders in $DATA_DIR (use --purge to delete them)"
  fi
  info "Uninstalled."
}

do_status() {
  echo "${B}Reminders status${N}"
  if is_installed; then
    echo "  Program:    installed at $BIN"
  else
    echo "  Program:    not installed"
  fi
  if [ -s "$DATA_FILE" ]; then
    echo "  Saved list: $DATA_FILE"
  else
    echo "  Saved list: none"
  fi
  echo "  Timers:     $(timer_count) scheduled"
  if is_installed; then
    if ( get_source ) >/dev/null 2>&1; then
      get_source >/dev/null
      if same_file "$SRC/reminders.py" "$BIN"; then
        echo "  Version:    up to date with $SRC_KIND"
      else
        echo "  Version:    update available from $SRC_KIND"
      fi
    else
      echo "  Version:    could not check for updates"
    fi
  fi
}

menu() {
  local label choice
  while true; do
    echo
    echo "${B}Reminders${N}"
    if is_installed; then
      echo "Status: installed ($BIN)"
      label="Update"
    else
      echo "Status: not installed"
      label="Install"
    fi
    echo
    echo "  1) $label"
    echo "  2) Uninstall (keep saved reminders)"
    echo "  3) Uninstall and delete saved reminders"
    echo "  4) Show status"
    echo "  5) Quit"
    echo
    read -r -p "Choose [1-5]: " choice </dev/tty || choice="5"
    case "$choice" in
      1) do_install; return ;;
      2) PURGE=0; do_uninstall; return ;;
      3) PURGE=1; do_uninstall; return ;;
      4) do_status ;;
      5|q|Q|"") return ;;
      *) warn "Please enter a number from 1 to 5." ;;
    esac
  done
}

main() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --install|--update) ACTION="install" ;;
      --uninstall)        ACTION="uninstall" ;;
      --purge)            ACTION="uninstall"; PURGE=1 ;;
      --status)           ACTION="status" ;;
      --remote)           FORCE_REMOTE=1 ;;
      --force)            FORCE=1 ;;
      -y|--yes)           ASSUME_YES=1 ;;
      --no-deps)          CHECK_DEPS=0 ;;
      -h|--help)          usage; exit 0 ;;
      *) usage; die "Unknown option: $1" ;;
    esac
    shift
  done

  [ "$(id -u)" -ne 0 ] || die "Run this as your normal user, not root (reminders are per-user)."

  case "$ACTION" in
    install)   do_install ;;
    uninstall) do_uninstall ;;
    status)    do_status ;;
    "")
      if have_tty; then menu; else do_install; fi
      ;;
  esac
}

main "$@"
