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

```bash
git clone https://github.com/YOUR_USERNAME/reminders.git
cd reminders
bash install.sh
```

Then open **Reminders** from your app menu (and pin it to the dock if you like).

The installer checks for GTK 3 + PyGObject and offers to install them with your package manager (`dnf`, `apt`, `pacman`, or `zypper`). It installs everything under your home folder, so no root is needed for the app itself.

Options: `--yes` (don't ask before installing packages), `--no-deps` (skip dependency checks).

### Requirements

| What | Why |
|---|---|
| Python 3 + PyGObject + GTK 3 | the app window and popup |
| systemd (user session) | schedules the reminders |
| `libnotify` (`notify-send`) | optional backup notification |
| `libcanberra` (`canberra-gtk-play`) | optional alarm sound |

## Usage

Open the app and click **＋ New**. Write a message, pick the time on the dial, choose how it repeats, and Save.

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

## Uninstall

```bash
bash uninstall.sh            # keeps your saved reminders
bash uninstall.sh --purge    # also deletes them
```

## License

MIT, see [LICENSE](LICENSE).
