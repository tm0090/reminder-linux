#!/usr/bin/env python3
"""Reminders - a small GTK3 reminder app.

Reminders are saved in ~/.local/share/reminders/reminders.json and scheduled
as systemd *user* timers, so they ring even when this window is closed and
they survive reboots.

  reminders            open the app
  reminders --sync     re-create every timer from the saved list
"""
import json
import math
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

APP_ID = "local.reminders"
SELF = os.path.abspath(__file__)
DATA_DIR = os.path.expanduser("~/.local/share/reminders")
DATA_FILE = os.path.join(DATA_DIR, "reminders.json")
UNIT_DIR = os.path.expanduser("~/.config/systemd/user")
PREFIX = "reminderapp-"
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
ACCENT = (0.21, 0.52, 0.89)  # #3584e4
REPEATS = [
    ("once", "Once"),
    ("daily", "Every day"),
    ("weekdays", "Weekdays (Mon-Fri)"),
    ("custom", "Custom days"),
    ("interval", "Every few minutes / hours"),
]

CSS = b"""
entry.bigtime { font-size: 46px; font-weight: 800; padding: 6px 4px; }
entry.bigtime.activefield { border-color: #3584e4; box-shadow: inset 0 0 0 2px #3584e4; }
button.ampm { font-weight: 700; padding: 6px 14px; }
label.cap { opacity: 0.65; font-size: 11px; font-weight: 700; }
"""


# --------------------------------------------------------------- storage
def load():
    try:
        with open(DATA_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save(items):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    os.replace(tmp, DATA_FILE)


# --------------------------------------------------------------- helpers
def time_text(h, m):
    return datetime(2000, 1, 1, h, m).strftime("%I:%M %p").lstrip("0")


def once_date(h, m):
    """Date string of the next time the clock reads h:m."""
    now = datetime.now()
    t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if t <= now:
        t += timedelta(days=1)
    return t.strftime("%Y-%m-%d")


def fmt_delta(td):
    mins = max(int(td.total_seconds() // 60), 0)
    if mins == 0:
        return "<1m"
    d, rem = divmod(mins, 1440)
    h, m = divmod(rem, 60)
    parts = []
    if d:
        parts.append(f"{d}d")
    if h:
        parts.append(f"{h}h")
    if m:
        parts.append(f"{m}m")
    return " ".join(parts)


def day_label(dt):
    delta = (dt.date() - datetime.now().date()).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "tomorrow"
    return dt.strftime("%a %d %b")


def repeat_text(r):
    k = r["repeat"]
    if k == "once":
        return "Once"
    if k == "daily":
        return "Every day"
    if k == "weekdays":
        return "Weekdays"
    if k == "custom":
        return ", ".join(DAYS[d] for d in sorted(r["days"])) or "No days"
    n = int(r["interval_min"])
    return f"Every {n // 60} h" if n % 60 == 0 else f"Every {n} min"


def next_fire(r, now=None):
    now = now or datetime.now()
    k = r["repeat"]
    if k == "interval":
        return None
    if k == "once":
        d = datetime.strptime(r["date"], "%Y-%m-%d").replace(
            hour=r["hour"], minute=r["minute"])
        return d if d > now else None
    base = now.replace(hour=r["hour"], minute=r["minute"], second=0, microsecond=0)
    for add in range(8):
        c = base + timedelta(days=add)
        if c <= now:
            continue
        wd = c.weekday()
        if k == "daily" or (k == "weekdays" and wd < 5) or (k == "custom" and wd in r["days"]):
            return c
    return None


# --------------------------------------------------------------- systemd
def sctl(*args):
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)


def unit(r):
    return PREFIX + r["id"]


def timer_lines(r):
    k = r["repeat"]
    if k == "interval":
        n = f"{int(r['interval_min'])}min"
        return [f"OnActiveSec={n}", f"OnUnitActiveSec={n}"]
    t = f"{r['hour']:02d}:{r['minute']:02d}:00"
    if k == "once":
        spec = f"{r['date']} {t}"
    elif k == "daily":
        spec = f"*-*-* {t}"
    elif k == "weekdays":
        spec = f"Mon..Fri *-*-* {t}"
    else:
        spec = ",".join(DAYS[d] for d in sorted(r["days"])) + f" *-*-* {t}"
    return [f"OnCalendar={spec}", "Persistent=true"]


def write_units(r):
    os.makedirs(UNIT_DIR, exist_ok=True)
    name = unit(r)
    desc = r["text"].replace("\n", " ")[:60].replace("%", "%%")
    service = (
        f"[Unit]\nDescription=Reminder: {desc}\n\n"
        f"[Service]\nType=oneshot\n"
        f'ExecStart="{sys.executable}" "{SELF}" --popup {r["id"]}\n'
    )
    timer = (
        f"[Unit]\nDescription=Timer for reminder {r['id']}\n\n[Timer]\n"
        + "\n".join(timer_lines(r))
        + f"\nUnit={name}.service\n\n[Install]\nWantedBy=timers.target\n"
    )
    with open(os.path.join(UNIT_DIR, name + ".service"), "w", encoding="utf-8") as f:
        f.write(service)
    with open(os.path.join(UNIT_DIR, name + ".timer"), "w", encoding="utf-8") as f:
        f.write(timer)


def apply(r):
    write_units(r)
    sctl("daemon-reload")
    t = unit(r) + ".timer"
    if r.get("enabled", True) and not r.get("done"):
        sctl("enable", t)
        sctl("restart", t)
    else:
        sctl("disable", "--now", t)


def remove_units(r):
    name = unit(r)
    sctl("disable", "--now", name + ".timer")
    for ext in (".timer", ".service"):
        try:
            os.remove(os.path.join(UNIT_DIR, name + ext))
        except OSError:
            pass
    sctl("daemon-reload")


# --------------------------------------------------------------- popup
def show_popup(text):
    def label(markup):
        lb = Gtk.Label()
        lb.set_markup(markup)
        lb.set_halign(Gtk.Align.START)
        lb.set_line_wrap(True)
        lb.set_max_width_chars(32)
        lb.set_xalign(0)
        return lb

    win = Gtk.Window(title="Reminder")
    win.set_position(Gtk.WindowPosition.CENTER)
    win.set_border_width(24)
    win.set_keep_above(True)
    win.set_icon_name("alarm-symbolic")
    win.connect("destroy", Gtk.main_quit)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    win.add(box)

    now = datetime.now().strftime("%I:%M %p")
    box.pack_start(label(f"<span size='14000' weight='bold'>Reminder · {now}</span>"),
                   False, False, 0)

    row = Gtk.Box(spacing=14)
    icon = Gtk.Image.new_from_icon_name("alarm-symbolic", Gtk.IconSize.DIALOG)
    icon.set_pixel_size(40)
    icon.set_valign(Gtk.Align.CENTER)
    row.pack_start(icon, False, False, 0)
    big = label(f"<span size='22000' weight='bold'>{GLib.markup_escape_text(text)}</span>")
    big.set_valign(Gtk.Align.CENTER)
    row.pack_start(big, False, False, 0)
    box.pack_start(row, False, False, 4)

    buttons = Gtk.Box(spacing=8)
    buttons.set_halign(Gtk.Align.END)

    def snooze(_btn, mins):
        subprocess.run([
            "systemd-run", "--user", f"--unit={PREFIX}snooze-{int(time.time() * 1000)}",
            "--collect", f"--on-active={mins}m",
            sys.executable, SELF, "--ring", text,
        ], capture_output=True)
        Gtk.main_quit()

    for mins in (5, 15):
        b = Gtk.Button(label=f"Snooze {mins} min")
        b.connect("clicked", snooze, mins)
        buttons.pack_start(b, False, False, 0)

    ok = Gtk.Button(label="OK")
    ok.get_style_context().add_class("suggested-action")
    ok.connect("clicked", Gtk.main_quit)
    buttons.pack_start(ok, False, False, 0)
    box.pack_start(buttons, False, False, 6)

    win.show_all()
    ok.grab_focus()
    win.present()

    for cmd in (["canberra-gtk-play", "-i", "alarm-clock-elapsed"],
                ["notify-send", "-u", "critical", "-i", "alarm-symbolic", "Reminder", text]):
        try:
            subprocess.Popen(cmd, stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            pass
    Gtk.main()


def run_popup(rid):
    items = load()
    r = next((x for x in items if x["id"] == rid), None)
    if r is None:
        return
    if r["repeat"] == "once":
        r["done"] = True
        save(items)
        sctl("disable", unit(r) + ".timer")
    show_popup(r["text"])


# --------------------------------------------------------------- clock dial
class Dial(Gtk.DrawingArea):
    """Click or drag to pick the hour, then the minute."""

    def __init__(self, on_change, on_commit, on_mode):
        super().__init__()
        self.set_size_request(340, 340)
        self.set_valign(Gtk.Align.CENTER)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK
                        | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.BUTTON1_MOTION_MASK)
        self.hour, self.minute, self.mode = 12, 0, "h"
        self.on_change, self.on_commit, self.on_mode = on_change, on_commit, on_mode
        self.dragging = False
        self.connect("draw", self.on_draw)
        self.connect("button-press-event", self.on_press)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("button-release-event", self.on_release)

    def set_mode(self, mode):
        self.mode = mode
        self.queue_draw()
        self.on_mode()

    def _pick(self, x, y):
        w, h = self.get_allocated_width(), self.get_allocated_height()
        ang = math.degrees(math.atan2(x - w / 2, -(y - h / 2))) % 360
        if self.mode == "h":
            self.hour = round(ang / 30) % 12 or 12
        else:
            self.minute = round(ang / 6) % 60
        self.queue_draw()
        self.on_change()

    def on_press(self, _w, e):
        if e.button == 1:
            self.dragging = True
            self._pick(e.x, e.y)
        return True

    def on_motion(self, _w, e):
        if self.dragging:
            self._pick(e.x, e.y)
        return True

    def on_release(self, _w, _e):
        if self.dragging:
            self.dragging = False
            self.on_commit()
        return True

    @staticmethod
    def _text(cr, x, y, s):
        e = cr.text_extents(s)
        cr.move_to(x - (e.width / 2 + e.x_bearing), y - (e.height / 2 + e.y_bearing))
        cr.show_text(s)

    def on_draw(self, w, cr):
        W, H = w.get_allocated_width(), w.get_allocated_height()
        cx, cy = W / 2, H / 2
        R = min(W, H) / 2 - 4
        fg = w.get_style_context().get_color(Gtk.StateFlags.NORMAL)

        cr.arc(cx, cy, R, 0, 2 * math.pi)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.06)
        cr.fill_preserve()
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.18)
        cr.set_line_width(1.5)
        cr.stroke()

        lr = R - 40
        if self.mode == "h":
            sel, on_label = self.hour % 12 * 30, True
        else:
            sel, on_label = self.minute * 6, self.minute % 5 == 0
        a = math.radians(sel)
        hx, hy = cx + lr * math.sin(a), cy - lr * math.cos(a)

        cr.set_source_rgb(*ACCENT)
        cr.set_line_width(3)
        cr.move_to(cx, cy)
        cr.line_to(hx, hy)
        cr.stroke()
        cr.arc(cx, cy, 5, 0, 2 * math.pi)
        cr.fill()
        cr.arc(hx, hy, 26, 0, 2 * math.pi)
        cr.fill()

        cr.select_font_face("Sans", 0, 0)
        cr.set_font_size(20)
        for i in range(12):
            ang = math.radians(i * 30)
            x, y = cx + lr * math.sin(ang), cy - lr * math.cos(ang)
            if self.mode == "h":
                val = i or 12
                txt, is_sel = str(val), val == self.hour
            else:
                val = i * 5
                txt, is_sel = f"{val:02d}", val == self.minute
            if is_sel:
                cr.set_source_rgb(1, 1, 1)
            else:
                cr.set_source_rgba(fg.red, fg.green, fg.blue, 1)
            self._text(cr, x, y, txt)

        if not on_label:  # minute between the numbers: white dot on the knob
            cr.set_source_rgb(1, 1, 1)
            cr.arc(hx, hy, 4, 0, 2 * math.pi)
            cr.fill()
        return False


# --------------------------------------------------------------- edit dialog
class EditDialog(Gtk.Dialog):
    def __init__(self, parent, r=None):
        super().__init__(title="Edit reminder" if r else "New reminder",
                         transient_for=parent, modal=True, use_header_bar=1)
        self.result = None
        self.rid = r["id"] if r else uuid.uuid4().hex[:8]
        self._lock = False

        hb = self.get_header_bar()
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.response(Gtk.ResponseType.CANCEL))
        save_btn = Gtk.Button(label="Save")
        save_btn.get_style_context().add_class("suggested-action")
        save_btn.connect("clicked", self._on_save)
        hb.pack_start(cancel)
        hb.pack_end(save_btn)

        outer = Gtk.Box(spacing=28)
        outer.set_border_width(24)
        self.get_content_area().add(outer)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        left.set_size_request(340, -1)
        outer.pack_start(left, True, True, 0)

        def cap(text):
            lb = Gtk.Label(label=text.upper())
            lb.get_style_context().add_class("cap")
            lb.set_halign(Gtk.Align.START)
            return lb

        # message
        left.pack_start(cap("Message"), False, False, 0)
        self.text = Gtk.Entry()
        self.text.set_placeholder_text("What should I remind you?")
        self.text.connect("activate", self._on_save)
        left.pack_start(self.text, False, False, 0)

        # time entries + AM/PM
        left.pack_start(cap("Time"), False, False, 6)
        self.time_box = Gtk.Box(spacing=8)
        self.hour_e = self._big_entry()
        self.min_e = self._big_entry()
        colon = Gtk.Label()
        colon.set_markup("<span size='36000' weight='bold'>:</span>")
        self.am = Gtk.RadioButton.new_with_label_from_widget(None, "AM")
        self.pm = Gtk.RadioButton.new_with_label_from_widget(self.am, "PM")
        ampm = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        ampm.set_valign(Gtk.Align.CENTER)
        for b in (self.am, self.pm):
            b.set_mode(False)
            b.get_style_context().add_class("ampm")
            b.connect("toggled", lambda *_: self._update_remaining())
            ampm.pack_start(b, False, False, 0)
        for wdg in (self.hour_e, colon, self.min_e, ampm):
            self.time_box.pack_start(wdg, False, False, 0)
        left.pack_start(self.time_box, False, False, 0)

        self.rem = Gtk.Label()
        self.rem.set_halign(Gtk.Align.START)
        self.rem.set_xalign(0)
        self.rem.set_line_wrap(True)
        left.pack_start(self.rem, False, False, 2)

        # repeat
        left.pack_start(cap("Repeat"), False, False, 6)
        self.repeat = Gtk.ComboBoxText()
        for _k, name in REPEATS:
            self.repeat.append_text(name)
        left.pack_start(self.repeat, False, False, 0)

        self.days_row = Gtk.Box(spacing=4)
        self.day_btns = []
        for i, d in enumerate(DAYS):
            b = Gtk.ToggleButton(label=d[:2])
            b.connect("toggled", lambda *_: self._update_remaining())
            self.day_btns.append(b)
            self.days_row.pack_start(b, True, True, 0)
        self.days_row.set_no_show_all(True)
        left.pack_start(self.days_row, False, False, 0)

        self.int_row = Gtk.Box(spacing=8)
        self.int_row.pack_start(Gtk.Label(label="Every"), False, False, 0)
        self.int_n = Gtk.SpinButton.new_with_range(1, 999, 1)
        self.int_n.set_value(45)
        self.int_n.connect("value-changed", lambda *_: self._update_remaining())
        self.int_unit = Gtk.ComboBoxText()
        self.int_unit.append_text("minutes")
        self.int_unit.append_text("hours")
        self.int_unit.set_active(0)
        self.int_unit.connect("changed", lambda *_: self._update_remaining())
        self.int_row.pack_start(self.int_n, False, False, 0)
        self.int_row.pack_start(self.int_unit, False, False, 0)
        self.int_row.set_no_show_all(True)
        left.pack_start(self.int_row, False, False, 0)

        # dial
        self.dial = Dial(self._sync_entries, self._on_commit, self._style_entries)
        outer.pack_start(self.dial, False, False, 0)

        # initial values
        if r:
            h24, mi = r["hour"], r["minute"]
            self.text.set_text(r["text"])
            kinds = [k for k, _ in REPEATS]
            self.repeat.set_active(kinds.index(r["repeat"]))
            for i in r.get("days", []):
                self.day_btns[i].set_active(True)
            n = int(r.get("interval_min", 45))
            if n % 60 == 0:
                self.int_n.set_value(n // 60)
                self.int_unit.set_active(1)
            else:
                self.int_n.set_value(n)
        else:
            t = datetime.now() + timedelta(minutes=5)
            h24, mi = t.hour, t.minute - t.minute % 5
            self.repeat.set_active(0)
            for i in range(5):
                self.day_btns[i].set_active(True)
        self.dial.hour = h24 % 12 or 12
        self.dial.minute = mi
        (self.pm if h24 >= 12 else self.am).set_active(True)

        self.hour_e.connect("changed", self._on_hour_text)
        self.min_e.connect("changed", self._on_min_text)
        self.hour_e.connect("focus-in-event", lambda *_: self._focus_mode("h"))
        self.min_e.connect("focus-in-event", lambda *_: self._focus_mode("m"))
        self.repeat.connect("changed", self._on_repeat_changed)

        self.show_all()
        hb.show_all()
        self._sync_entries()
        self._on_repeat_changed()
        self.text.grab_focus()

    # -- widgets
    def _big_entry(self):
        e = Gtk.Entry()
        e.set_width_chars(3)
        e.set_max_length(2)
        e.set_alignment(0.5)
        e.get_style_context().add_class("bigtime")
        return e

    # -- state <-> widgets
    def _sync_entries(self):
        self._lock = True
        self.hour_e.set_text(str(self.dial.hour))
        self.min_e.set_text(f"{self.dial.minute:02d}")
        self._lock = False
        self._style_entries()
        self._update_remaining()

    def _style_entries(self):
        for e, m in ((self.hour_e, "h"), (self.min_e, "m")):
            ctx = e.get_style_context()
            if self.dial.mode == m:
                ctx.add_class("activefield")
            else:
                ctx.remove_class("activefield")

    def _focus_mode(self, mode):
        self.dial.set_mode(mode)
        return False

    def _on_commit(self):
        if self.dial.mode == "h":
            self.dial.set_mode("m")
            self.min_e.grab_focus()

    def _on_hour_text(self, e):
        if self._lock:
            return
        try:
            v = int(e.get_text())
        except ValueError:
            return
        if 1 <= v <= 12:
            self.dial.hour = v
        elif 13 <= v <= 23:  # typed 24h time
            self.dial.hour = v - 12
            self.pm.set_active(True)
        elif v == 0:
            self.dial.hour = 12
            self.am.set_active(True)
        else:
            return
        self.dial.queue_draw()
        self._update_remaining()

    def _on_min_text(self, e):
        if self._lock:
            return
        try:
            v = int(e.get_text())
        except ValueError:
            return
        if 0 <= v <= 59:
            self.dial.minute = v
            self.dial.queue_draw()
            self._update_remaining()

    def _on_repeat_changed(self, *_):
        k = REPEATS[self.repeat.get_active()][0]
        for row, show in ((self.days_row, k == "custom"), (self.int_row, k == "interval")):
            row.set_visible(show)
            if show:
                row.show_all()
        self.time_box.set_sensitive(k != "interval")
        self.dial.set_sensitive(k != "interval")
        self._update_remaining()

    def collect(self):
        h = self.dial.hour % 12 + (12 if self.pm.get_active() else 0)
        m = self.dial.minute
        n = int(self.int_n.get_value()) * (60 if self.int_unit.get_active() == 1 else 1)
        return {
            "id": self.rid,
            "text": self.text.get_text().strip() or "Reminder",
            "hour": h,
            "minute": m,
            "repeat": REPEATS[self.repeat.get_active()][0],
            "days": [i for i, b in enumerate(self.day_btns) if b.get_active()],
            "interval_min": n,
            "date": once_date(h, m),
            "enabled": True,
            "done": False,
        }

    def _update_remaining(self):
        r = self.collect()
        if r["repeat"] == "interval":
            first = fmt_delta(timedelta(minutes=r["interval_min"]))
            self.rem.set_markup(f"<b>{repeat_text(r)}</b>, first ring in {first}")
            return
        if r["repeat"] == "custom" and not r["days"]:
            self.rem.set_markup("<span foreground='#e5a50a'>⚠ Pick at least one day</span>")
            return
        nf = next_fire(r)
        if nf:
            self.rem.set_markup(
                f"Rings in <b>{fmt_delta(nf - datetime.now())}</b> ({day_label(nf)})")

    def _on_save(self, *_):
        r = self.collect()
        if r["repeat"] == "custom" and not r["days"]:
            self._update_remaining()
            return
        self.result = r
        self.response(Gtk.ResponseType.OK)


# --------------------------------------------------------------- main window
class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Reminders")
        self.set_default_size(580, 640)
        self._cache = None
        self.subs = {}

        hb = Gtk.HeaderBar()
        hb.set_show_close_button(True)
        hb.set_title("Reminders")
        self.set_titlebar(hb)
        add = Gtk.Button(label="＋  New")
        add.get_style_context().add_class("suggested-action")
        add.connect("clicked", self.on_new)
        hb.pack_start(add)
        clr = Gtk.Button.new_from_icon_name("edit-clear-all-symbolic", Gtk.IconSize.BUTTON)
        clr.set_tooltip_text("Clear finished reminders")
        clr.connect("clicked", self.on_clear)
        hb.pack_end(clr)

        sc = Gtk.ScrolledWindow()
        self.add(sc)
        self.lb = Gtk.ListBox()
        self.lb.set_selection_mode(Gtk.SelectionMode.NONE)
        sc.add(self.lb)
        ph = Gtk.Label()
        ph.set_markup("<span size='large' alpha='60%'>No reminders yet\n"
                      "Click “＋ New” to add one</span>")
        ph.set_justify(Gtk.Justification.CENTER)
        ph.show()
        self.lb.set_placeholder(ph)

        self.refresh()
        GLib.timeout_add_seconds(30, self.tick)
        self.show_all()

    # -- list
    def sub_text(self, r):
        if r.get("done"):
            return "Done"
        if not r.get("enabled", True):
            return f"{repeat_text(r)} · off"
        if r["repeat"] == "interval":
            return "Repeating"
        nf = next_fire(r)
        if nf is None:
            return repeat_text(r)
        return f"{repeat_text(r)} · in {fmt_delta(nf - datetime.now())} ({day_label(nf)})"

    def make_row(self, r):
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        row.add(v)
        h = Gtk.Box(spacing=14)
        h.set_border_width(14)
        v.pack_start(h, True, True, 0)
        v.pack_start(Gtk.Separator(), False, False, 0)

        dim = r.get("done") or not r.get("enabled", True)

        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        col.set_valign(Gtk.Align.CENTER)
        col.set_opacity(0.5 if dim else 1)
        big_txt = repeat_text(r) if r["repeat"] == "interval" else time_text(r["hour"], r["minute"])
        big = Gtk.Label()
        big.set_markup(f"<span size='20000' weight='bold'>{big_txt}</span>")
        big.set_halign(Gtk.Align.START)
        sub = Gtk.Label()
        sub.set_halign(Gtk.Align.START)
        sub.set_markup(f"<span size='small' alpha='70%'>{GLib.markup_escape_text(self.sub_text(r))}</span>")
        self.subs[r["id"]] = (sub, r)
        col.pack_start(big, False, False, 0)
        col.pack_start(sub, False, False, 0)
        h.pack_start(col, False, False, 0)

        msg = Gtk.Label()
        msg.set_markup(f"<span size='large'>{GLib.markup_escape_text(r['text'])}</span>")
        msg.set_xalign(0)
        msg.set_line_wrap(True)
        msg.set_max_width_chars(24)
        msg.set_opacity(0.5 if dim else 1)
        h.pack_start(msg, True, True, 0)

        sw = Gtk.Switch()
        sw.set_valign(Gtk.Align.CENTER)
        sw.set_active(bool(r.get("enabled", True)) and not r.get("done"))
        sw.set_sensitive(True)
        sw.connect("state-set", lambda _s, state, rid=r["id"]: self.on_toggle(rid, state))
        h.pack_start(sw, False, False, 0)

        edit = Gtk.Button.new_from_icon_name("document-edit-symbolic", Gtk.IconSize.BUTTON)
        edit.get_style_context().add_class("flat")
        edit.set_tooltip_text("Edit")
        edit.connect("clicked", lambda _b, rid=r["id"]: self.on_edit(rid))
        dele = Gtk.Button.new_from_icon_name("user-trash-symbolic", Gtk.IconSize.BUTTON)
        dele.get_style_context().add_class("flat")
        dele.set_tooltip_text("Delete")
        dele.connect("clicked", lambda _b, rid=r["id"]: self.on_delete(rid))
        h.pack_start(edit, False, False, 0)
        h.pack_start(dele, False, False, 0)
        return row

    def refresh(self):
        items = load()
        self._cache = json.dumps(items, sort_keys=True)
        for c in self.lb.get_children():
            self.lb.remove(c)
        self.subs = {}
        order = sorted(items, key=lambda r: (r["repeat"] == "interval", r["hour"], r["minute"]))
        for r in order:
            self.lb.add(self.make_row(r))
        self.lb.show_all()

    def tick(self):
        items = load()
        if json.dumps(items, sort_keys=True) != self._cache:
            self.refresh()
        else:
            for sub, r in self.subs.values():
                sub.set_markup(
                    f"<span size='small' alpha='70%'>{GLib.markup_escape_text(self.sub_text(r))}</span>")
        return True

    # -- actions
    def on_new(self, _b):
        d = EditDialog(self)
        if d.run() == Gtk.ResponseType.OK:
            r = d.result
            items = load()
            items.append(r)
            save(items)
            apply(r)
        d.destroy()
        self.refresh()

    def on_edit(self, rid):
        items = load()
        old = next((x for x in items if x["id"] == rid), None)
        if old is None:
            return
        d = EditDialog(self, old)
        if d.run() == Gtk.ResponseType.OK:
            r = d.result
            items = [r if x["id"] == rid else x for x in load()]
            save(items)
            apply(r)
        d.destroy()
        self.refresh()

    def on_toggle(self, rid, state):
        items = load()
        for r in items:
            if r["id"] == rid:
                r["enabled"] = state
                if state and r["repeat"] == "once":
                    r["date"] = once_date(r["hour"], r["minute"])
                    r["done"] = False
                apply(r)
        save(items)
        GLib.idle_add(self.refresh)
        return False

    def on_delete(self, rid):
        items = load()
        for r in items:
            if r["id"] == rid:
                remove_units(r)
        save([r for r in items if r["id"] != rid])
        self.refresh()

    def on_clear(self, _b):
        items = load()
        for r in items:
            if r.get("done"):
                remove_units(r)
        save([r for r in items if not r.get("done")])
        self.refresh()


class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)

    def do_startup(self):
        Gtk.Application.do_startup(self)
        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self):
        win = self.props.active_window or MainWindow(self)
        win.present()


def main():
    a = sys.argv[1:]
    if a[:1] == ["--popup"] and len(a) > 1:
        run_popup(a[1])
    elif a[:1] == ["--ring"]:
        show_popup(" ".join(a[1:]))
    elif a[:1] == ["--sync"]:
        for r in load():
            apply(r)
    else:
        sys.exit(App().run(sys.argv[:1]))


if __name__ == "__main__":
    main()
