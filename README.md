# Reminders

A small, friendly reminder app for Linux. Pick a time on a clock dial, set it to repeat, and get a popup when it rings. No terminal commands to memorize.

## Features

- **Clock-dial time picker**: click or drag to choose the hour, then the minute (or just type it).
- **Multiple reminders** in one list, each with an on/off switch, edit, and delete.
- **Repeat options**: once, every day, weekdays, custom days, or every N minutes/hours.
- **Popup with Snooze** (5 or 15 min), alarm sound, and a backup desktop notification.
- **Works with the app closed.** Reminders are real systemd user timers, so they ring after you close the window and survive reboots.
- Missed a reminder while the PC was off? It rings when you next log in.

## Install

One command, no cloning needed:

```bash
curl -fsSL https://raw.githubusercontent.com/tm0090/reminder-linux/main/install.sh | bash
```

This opens a small menu:

```
Reminders
Status: not installed

  1) Install
  2) Uninstall (keep saved reminders)
  3) Uninstall and delete saved reminders
  4) Show status
  5) Quit
```

Then open **Reminders** from your app menu (and pin it to the dock if you like).

The installer checks for GTK 3 + PyGObject and offers to install them with your package manager (`dnf`, `apt`, `pacman`, or `zypper`). It installs everything under your home folder, so no root is needed for the app itself.

Prefer to read the script first, or install from a clone?

```bash
git clone https://github.com/tm0090/reminder-linux.git
cd reminder-linux
bash install.sh
```

## Update

Run the same command again. The installer compares the installed program with the latest version and replaces it only if something changed. Your saved reminders are kept and their timers are rebuilt automatically.

```bash
curl -fsSL https://raw.githubusercontent.com/tm0090/reminder-linux/main/install.sh | bash -s -- --update
```

Working from a clone? Edit `reminders.py`, then run `bash install.sh --update` (or choose Update in the menu). It installs your local copy, so changes show up the next time you open the app.

## Uninstall

Use the menu, or skip it with a flag:

```bash
# from a clone
bash uninstall.sh            # keeps your saved reminders
bash uninstall.sh --purge    # also deletes them

# without a clone
curl -fsSL https://raw.githubusercontent.com/tm0090/reminder-linux/main/install.sh | bash -s -- --uninstall
```

## Installer options

Pass these after `bash install.sh`, or after `bash -s --` when using curl.

| Option | What it does |
|---|---|
| `--install`, `--update` | install or update without showing the menu |
| `--uninstall` | remove the app, keep saved reminders |
| `--purge` | remove the app and delete saved reminders |
| `--status` | show what is installed and whether an update is available |
| `--remote` | use files from GitHub even when run inside a clone |
| `--force` | reinstall even if already up to date |
| `-y`, `--yes` | don't ask questions |
| `--no-deps` | skip dependency checks |

### Requirements

| What | Why |
|---|---|
| Python 3 + PyGObject + GTK 3 | the app window and popup |
| systemd (user session) | schedules the reminders |
| `curl` or `wget` | only for the one-line install and updates |
| `libnotify` (`notify-send`) | optional backup notification |
| `libcanberra` (`canberra-gtk-play`) | optional alarm sound |

## Usage

Open the app and click **+ New**. Write a message, pick the time on the dial, choose how it repeats, and Save.

From a terminal:

```bash
reminders           # open the app
reminders --sync    # rebuild all timers from the saved list
```

## How it works

- Your reminders are stored in `~/.local/share/reminders/reminders.json`.
- Each one becomes a systemd user timer and service in `~/.config/systemd/user/` (named `reminderapp-<id>`).
- When a timer fires, it runs `reminders --popup <id>`, which shows the popup.
- Check what is scheduled: `systemctl --user list-timers 'reminderapp-*'`

Notes:
- "Once" reminders ring at the next time the clock hits that time (today or tomorrow).
- "Every N minutes" counts from login after a reboot.
- Snoozes are temporary and do not survive a reboot.

## Troubleshooting

**No popup appears.** The timer service needs your desktop variables. Run once:

```bash
systemctl --user import-environment DISPLAY WAYLAND_DISPLAY
```

On normal GNOME and KDE sessions this is already done. GNOME may also show a "Reminders is ready" notification instead of raising the window; the backup notification is there for that case.

**Timers missing after moving the script.** Run `reminders --sync`.

**The curl command fails.** Check that the repo is public and that `reminders.py` and `data/local.reminders.desktop.in` exist on the `main` branch.

## License

MIT, see [LICENSE](LICENSE).
