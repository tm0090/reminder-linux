#!/usr/bin/env python3
"""Reminders - a small GTK3 reminder app.

Reminders are saved in ~/.local/share/reminders/reminders.json and scheduled
as systemd *user* timers, so they ring even when this window is closed and
they survive reboots.

  reminders            open the app
  reminders --sync     re-create every timer from the saved list
"""
import calendar
import json
import math
import os
import subprocess
import sys
import time
import uuid
from datetime import date, datetime, timedelta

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
KINDS = [k for k, _ in REPEATS]
SQ = 48  # side of the square buttons / boxes in the edit dialog
REPEAT_SHORT = [("once", "Once"), ("daily", "Daily"), ("weekdays", "Weekdays"),
                ("custom", "Custom"), ("interval", "Interval")]
SIZES = [("h1", "H1  (largest)"), ("h2", "H2"), ("h3", "H3  (default)"),
         ("h4", "H4"), ("h5", "H5"), ("h6", "H6  (smallest)")]
SIZE_KEYS = [k for k, _ in SIZES]
DEFAULT_SIZE = "h3"

CSS = b"""
entry.timeent, entry.dateent { font-size: 18px; font-weight: 700; padding: 8px 2px; min-height: 28px; }
entry.msg { font-size: 17px; padding: 11px 14px; }
button.ampm { font-weight: 700; padding: 0; font-size: 12px; }
button.ampm, menubutton > button { min-width: 0; min-height: 0; }
button.segbtn { font-weight: 600; padding: 9px 4px; }
label.fieldcap { opacity: 0.65; font-size: 13px; font-weight: 600; }
box.pvpane { background: alpha(black, 0.18); border-left: 1px solid alpha(@theme_fg_color, 0.10); }
box.pvback { background: alpha(black, 0.30); border-radius: 18px; border: 1px solid alpha(@theme_fg_color, 0.06); }
label.pvbar { font-size: 11px; font-weight: 700; opacity: 0.55; padding: 9px 12px; border-bottom: 1px solid alpha(@theme_fg_color, 0.10); }
box.pvwin { background: #2d2c31; border: 1px solid alpha(@theme_fg_color, 0.16); border-radius: 12px; box-shadow: 0 10px 28px alpha(black, 0.55); }
label.pv-title { font-weight: 800; }
label.pv-h1 { font-size: 40px; }
label.pv-h2 { font-size: 34px; }
label.pv-h3 { font-size: 28px; }
label.pv-h4 { font-size: 23px; }
label.pv-h5 { font-size: 19px; }
label.pv-h6 { font-size: 16px; }
box.pvtile { background: alpha(@theme_fg_color, 0.06); border: 1px solid alpha(@theme_fg_color, 0.08); border-radius: 14px; }
label.pvnum { font-size: 28px; font-weight: 700; font-feature-settings: \"tnum\"; }
label.fakebtn { background: alpha(@theme_fg_color, 0.10); border-radius: 8px; padding: 8px 14px; font-size: 12px; font-weight: 600; }
label.fakeok { background: #3584e4; color: white; font-weight: 700; padding: 8px 22px; }
button.modebtn { font-weight: 700; padding: 9px 16px; }
label.cap { opacity: 0.65; font-size: 11px; font-weight: 700; }
label.summary { padding: 12px 16px; border-radius: 12px; background: alpha(@theme_fg_color, 0.06); }
label.tag { font-size: 10px; font-weight: 800; padding: 3px 10px; border-radius: 99px; }
label.tag-rem { color: #62a0ea; background: alpha(#62a0ea, 0.16); }
label.tag-cd { color: #ffa348; background: alpha(#ffa348, 0.16); }
label.rowtitle { font-size: 21px; font-weight: 800; }
label.pop-title { font-weight: 800; }
button.sq { padding: 0; min-width: 0; min-height: 0; }
label.pop-h1 { font-size: 52px; }
label.pop-h2 { font-size: 42px; }
label.pop-h3 { font-size: 34px; }
label.pop-h4 { font-size: 28px; }
label.pop-h5 { font-size: 22px; }
label.pop-h6 { font-size: 18px; }
label.chip { font-size: 16px; font-weight: 800; }
box.cdtile { background: alpha(@theme_fg_color, 0.06); border: 1px solid alpha(@theme_fg_color, 0.08); border-radius: 18px; padding: 0; }
label.cdnum { font-size: 42px; font-weight: 700; font-feature-settings: \"tnum\"; }
label.cdcap { font-size: 10px; font-weight: 700; opacity: 0.5; }
box.datepill { background: alpha(@theme_fg_color, 0.14); border: 1px solid alpha(@theme_fg_color, 0.30); border-radius: 99px; padding: 8px 18px; }
label.good { color: #33d17a; }
label.warn { color: #f5c211; }
label.hot { color: #ed333b; }
label.dead { opacity: 0.5; }
"""
_css_loaded = False


def load_css():
    global _css_loaded
    if _css_loaded:
        return
    prov = Gtk.CssProvider()
    prov.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(
        Gdk.Screen.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    _css_loaded = True


# --------------------------------------------------------------- storage
def load():
    try:
        with open(DATA_FILE, encoding="utf-8") as f:
            items = json.load(f)
    except (OSError, ValueError):
        return []
    for r in items:
        if r.get("repeat") == "countdown":  # earlier version of this feature
            r.update(repeat="daily", countdown=True, target=r.get("date"), days=list(range(7)))
    return items


def save(items):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    os.replace(tmp, DATA_FILE)


# --------------------------------------------------------------- helpers
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
WEEK_START = 0  # first column of the calendar: 0 = Monday ... 5 = Saturday, 6 = Sunday


def date_text(d):
    return f"{DAYS[d.weekday()]}, {d.day} {MONTHS[d.month - 1][:3]} {d.year}"


def dt_text(dt):
    return f"{date_text(dt)}, {time_text(dt.hour, dt.minute)}"


def target_dt(r):
    """The moment a countdown reminder counts down to (None if it isn't one)."""
    s = r.get("target")
    if not s:
        return None
    try:
        return datetime.fromisoformat(s) if "T" in s else datetime.strptime(s, "%Y-%m-%d")
    except ValueError:
        return None


def time_left(r):
    t = target_dt(r)
    return None if t is None else t - datetime.now()


def countdown_class(td):
    if td.total_seconds() <= 0:
        return "dead"
    if td.days > 14:
        return "good"
    return "warn" if td.days >= 1 else "hot"


def big_text(r):
    if r["repeat"] == "interval":
        return repeat_text(r)
    return time_text(r["hour"], r["minute"])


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


def interval_text(n):
    n = int(n)
    if n % 60 == 0:
        return f"Every {n // 60} h"
    if n > 60:
        return f"Every {n // 60} h {n % 60} min"
    return f"Every {n} min"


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
    return interval_text(r["interval_min"])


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
def show_popup(text, target=None, size=DEFAULT_SIZE):
    """Ring window. With a target moment it also shows a live DAYS/HRS/MIN/SEC countdown."""
    load_css()
    is_cd = target is not None

    def label(markup):
        lb = Gtk.Label()
        lb.set_markup(markup)
        lb.set_halign(Gtk.Align.START)
        lb.set_line_wrap(True)
        lb.set_xalign(0)
        return lb

    def tag_label():
        tg = Gtk.Label(label="COUNTDOWN" if is_cd else "REMINDER")
        ctx = tg.get_style_context()
        ctx.add_class("tag")
        ctx.add_class("tag-cd" if is_cd else "tag-rem")
        tg.set_valign(Gtk.Align.CENTER)
        return tg

    win = Gtk.Window(title="Reminder")
    win.set_position(Gtk.WindowPosition.CENTER)
    win.set_border_width(30)
    min_w = 500 if is_cd else 470  # never narrower than this (keeps the tiles from squishing)
    win.set_size_request(min_w, -1)
    win.set_default_size(min_w, -1)
    win.set_keep_above(True)
    win.set_icon_name("alarm-symbolic")
    win.connect("destroy", Gtk.main_quit)
    alive = [True]
    win.connect("destroy", lambda *_: alive.__setitem__(0, False))

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
    win.add(box)

    head = Gtk.Box(spacing=12)
    head.pack_start(tag_label(), False, False, 0)
    head.pack_start(label(f"<span size='small' alpha='70%'>{datetime.now().strftime('%I:%M %p')}</span>"),
                    False, False, 0)
    box.pack_start(head, False, False, 0)

    row = Gtk.Box(spacing=16)
    icon = Gtk.Image.new_from_icon_name("alarm-symbolic", Gtk.IconSize.DIALOG)
    icon.set_pixel_size(44)
    icon.set_valign(Gtk.Align.CENTER)
    if not is_cd:
        row.pack_start(icon, False, False, 0)
    big = Gtk.Label(label=text)
    big.get_style_context().add_class("pop-title")
    big.get_style_context().add_class("pop-" + (size if size in SIZE_KEYS else DEFAULT_SIZE))
    big.set_line_wrap(True)
    big.set_max_width_chars(20)
    big.set_xalign(0)
    big.set_valign(Gtk.Align.CENTER)
    row.pack_start(big, True, True, 0)
    box.pack_start(row, False, False, 0)

    if is_cd:
        # target date in a highlighted pill, then four plain tiles:  DAYS  HOURS  MIN  SEC
        pill = Gtk.Box()
        pill.get_style_context().add_class("datepill")
        pill.set_halign(Gtk.Align.START)
        foot = Gtk.Label()
        pill.pack_start(foot, False, False, 0)
        box.pack_start(pill, False, False, 0)

        clock = Gtk.Box(spacing=10)
        clock.set_halign(Gtk.Align.START)
        nums = []
        for cap_text in ("days", "hours", "min", "sec"):
            tile = Gtk.Box()
            tile.set_size_request(100, 100)  # fixed square, so it can never get squished
            tile.get_style_context().add_class("cdtile")
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            inner.set_halign(Gtk.Align.CENTER)
            inner.set_valign(Gtk.Align.CENTER)
            tile.pack_start(inner, True, True, 0)
            num = Gtk.Label(label="00")
            num.get_style_context().add_class("cdnum")
            cap = Gtk.Label(label=cap_text.upper())
            cap.get_style_context().add_class("cdcap")
            inner.pack_start(num, False, False, 0)
            inner.pack_start(cap, False, False, 0)
            clock.pack_start(tile, False, False, 0)
            nums.append(num)
        box.pack_start(clock, False, False, 0)

        def tick():
            if not alive[0]:
                return False
            secs = max(int((target - datetime.now()).total_seconds()), 0)
            d, rem = divmod(secs, 86400)
            h, rem = divmod(rem, 3600)
            m, sec = divmod(rem, 60)
            for lbl, val in zip(nums, (d, h, m, sec)):
                lbl.set_text(f"{val:02d}")
            clock.set_opacity(1 if secs else 0.4)
            if secs == 0:
                foot.set_markup("<span size='16000' weight='bold'>Time's up!</span>")
            else:
                foot.set_markup(
                    f"<span size='16000' weight='bold'>{GLib.markup_escape_text(date_text(target))}</span>"
                    f"<span size='16000' alpha='50%'>   ·   </span>"
                    f"<span size='16000' weight='bold'>{time_text(target.hour, target.minute)}</span>")
            return True

        tick()
        GLib.timeout_add_seconds(1, tick)

    buttons = Gtk.Box(spacing=10)
    buttons.set_halign(Gtk.Align.END)

    def snooze(_btn, mins):
        subprocess.run([
            "systemd-run", "--user", f"--unit={PREFIX}snooze-{int(time.time() * 1000)}",
            "--collect", f"--on-active={mins}m",
            sys.executable, SELF, "--ring", text,
            target.isoformat(timespec="seconds") if is_cd else "-", size,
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
    box.pack_start(buttons, False, False, 4)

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
    target = target_dt(r) if r.get("countdown") else None
    if target is not None and datetime.now() >= target:
        # the moment has come: this is the last ring, then the countdown switches itself off
        r["done"] = True
        save(items)
        sctl("disable", unit(r) + ".timer")
        if datetime.now() - target > timedelta(days=1):
            return  # long gone: stay quiet
    if r["repeat"] == "once":
        r["done"] = True
        save(items)
        sctl("disable", unit(r) + ".timer")
    show_popup(r["text"], target, r.get("size", DEFAULT_SIZE))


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


# --------------------------------------------------------------- calendar picker
class CalendarPicker(Gtk.DrawingArea):
    """Big month calendar. Click or drag to pick a day; « ‹ › » or the mouse wheel change month."""

    HEAD, WEEK, PAD = 46, 26, 8

    def __init__(self, on_change, on_commit):
        super().__init__()
        self.set_size_request(340, 340)
        self.set_valign(Gtk.Align.CENTER)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK
                        | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.POINTER_MOTION_MASK
                        | Gdk.EventMask.SCROLL_MASK
                        | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.date = date.today()
        self.vy, self.vm = self.date.year, self.date.month  # month being shown
        self.on_change, self.on_commit = on_change, on_commit
        self.hover = None
        self._down = False
        self._picked = False
        self.connect("draw", self.on_draw)
        self.connect("button-press-event", self.on_press)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("scroll-event", self.on_scroll)
        self.connect("leave-notify-event", self.on_leave)

    # -- state
    def set_date(self, d):
        self.date = d
        self.vy, self.vm = d.year, d.month
        self.queue_draw()

    def shift(self, n):
        m = self.vy * 12 + (self.vm - 1) + n
        y = m // 12
        if 1900 <= y <= 2200:
            self.vy, self.vm = y, m % 12 + 1
            self.queue_draw()

    def _cells(self):
        weeks = calendar.Calendar(WEEK_START).monthdatescalendar(self.vy, self.vm)
        days = [d for wk in weeks for d in wk]
        while len(days) < 42:
            days.append(days[-1] + timedelta(days=1))
        return days

    def _geom(self):
        W, H = self.get_allocated_width(), self.get_allocated_height()
        cw = (W - 2 * self.PAD) / 7
        ch = (H - self.HEAD - self.WEEK - self.PAD) / 6
        return W, H, cw, ch

    def _cell_at(self, x, y):
        _W, _H, cw, ch = self._geom()
        gx, gy = x - self.PAD, y - self.HEAD - self.WEEK
        if gx < 0 or gy < 0:
            return None
        col, row = int(gx // cw), int(gy // ch)
        if col > 6 or row > 5:
            return None
        return self._cells()[row * 7 + col]

    def _header_hit(self, x, y):
        if y >= self.HEAD:
            return None
        W = self.get_allocated_width()
        if 8 <= x < 44:
            return -12
        if 44 <= x < 80:
            return -1
        if W - 80 <= x < W - 44:
            return 1
        if W - 44 <= x < W - 8:
            return 12
        return None

    # -- events
    def _pick(self, x, y):
        d = self._cell_at(x, y)
        if d is None or d < date.today():
            return
        self.set_date(d)
        self._picked = True
        self.on_change()

    def on_press(self, _w, e):
        if e.button != 1:
            return True
        n = self._header_hit(e.x, e.y)
        if n is not None:
            self.shift(n)
            return True
        self._down, self._picked = True, False
        self._pick(e.x, e.y)
        return True

    def on_motion(self, _w, e):
        d = self._cell_at(e.x, e.y)
        if d != self.hover:
            self.hover = d
            self.queue_draw()
        if self._down:
            self._pick(e.x, e.y)
        return True

    def on_release(self, _w, _e):
        if self._down:
            self._down = False
            if self._picked:
                self._picked = False
                self.on_commit()
        return True

    def on_scroll(self, _w, e):
        if e.direction == Gdk.ScrollDirection.UP:
            self.shift(-1)
        elif e.direction == Gdk.ScrollDirection.DOWN:
            self.shift(1)
        return True

    def on_leave(self, _w, _e):
        self.hover = None
        self.queue_draw()
        return False

    # -- drawing
    @staticmethod
    def _rrect(cr, x, y, w, h, r):
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
        cr.close_path()

    def on_draw(self, w, cr):
        W, H, cw, ch = self._geom()
        fg = w.get_style_context().get_color(Gtk.StateFlags.NORMAL)
        today = date.today()
        text = Dial._text

        self._rrect(cr, 2, 2, W - 4, H - 4, 24)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.06)
        cr.fill_preserve()
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.18)
        cr.set_line_width(1.5)
        cr.stroke()

        # header: « ‹  Month Year  › »
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(21)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 1)
        text(cr, W / 2, self.HEAD / 2 + 2, f"{MONTHS[self.vm - 1]} {self.vy}")
        cr.set_font_size(26)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.65)
        for x, s in ((26, "«"), (62, "‹"), (W - 62, "›"), (W - 26, "»")):
            text(cr, x, self.HEAD / 2, s)

        # weekday names
        cr.set_font_size(12)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.5)
        for i in range(7):
            text(cr, self.PAD + cw * (i + 0.5), self.HEAD + self.WEEK / 2,
                 DAYS[(WEEK_START + i) % 7][:2].upper())

        # days
        y0 = self.HEAD + self.WEEK
        rad = min(cw, ch) / 2 - 3
        cr.set_font_size(18)
        for idx, d in enumerate(self._cells()):
            row, col = divmod(idx, 7)
            cx, cy = self.PAD + cw * (col + 0.5), y0 + ch * (row + 0.5)
            inmonth, past = d.month == self.vm, d < today
            if d == self.date:
                cr.set_source_rgb(*ACCENT)
                cr.arc(cx, cy, rad, 0, 2 * math.pi)
                cr.fill()
                cr.select_font_face("Sans", 0, 1)
                cr.set_source_rgb(1, 1, 1)
            else:
                if d == self.hover and not past:
                    cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.12)
                    cr.arc(cx, cy, rad, 0, 2 * math.pi)
                    cr.fill()
                if d == today:
                    cr.set_source_rgb(*ACCENT)
                    cr.set_line_width(2)
                    cr.arc(cx, cy, rad, 0, 2 * math.pi)
                    cr.stroke()
                cr.select_font_face("Sans", 0, 1 if d == today else 0)
                a = (0.3 if past else 1.0) if inmonth else (0.2 if past else 0.45)
                cr.set_source_rgba(fg.red, fg.green, fg.blue, a)
            text(cr, cx, cy, str(d.day))
        return False


# --------------------------------------------------------------- small widgets
def icon_menu_button(icon, tip):
    """A square icon button that opens a popover (set with .set_popover)."""
    mb = Gtk.MenuButton()
    old = mb.get_child()
    if old is not None:  # drop the default arrow
        mb.remove(old)
    mb.add(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
    mb.set_tooltip_text(tip)
    mb.set_direction(Gtk.ArrowType.RIGHT)
    mb.set_size_request(SQ, SQ)
    mb.set_valign(Gtk.Align.CENTER)
    return mb


# --------------------------------------------------------------- time field
class TimeField:
    """H : MM entries, AM/PM, and a clock button that opens the dial in a popover."""

    def __init__(self, dlg):
        self.dlg = dlg
        self.hour, self.minute = 12, 0  # 12-hour clock value
        self._lock = False
        self._seg_lock = False
        self.hour_e = dlg._big_entry(3, 2, "timeent")
        self.min_e = dlg._big_entry(3, 2, "timeent")
        colon = Gtk.Label()
        colon.set_markup("<span size='14000' weight='bold' alpha='60%'>:</span>")
        self.am = Gtk.RadioButton.new_with_label_from_widget(None, "AM")
        self.pm = Gtk.RadioButton.new_with_label_from_widget(self.am, "PM")
        ampm = Gtk.Box()
        ampm.get_style_context().add_class("linked")
        ampm.set_margin_start(4)
        ampm.set_valign(Gtk.Align.CENTER)
        for b in (self.am, self.pm):
            b.set_mode(False)
            b.get_style_context().add_class("ampm")
            b.set_size_request(SQ, SQ)
            b.connect("toggled", lambda *_: dlg._update_remaining())
            ampm.pack_start(b, False, False, 0)

        # popover: Hour | Minute switch + the dial
        self.h_btn = Gtk.RadioButton.new_with_label_from_widget(None, "Hour")
        self.m_btn = Gtk.RadioButton.new_with_label_from_widget(self.h_btn, "Minute")
        seg = Gtk.Box()
        seg.get_style_context().add_class("linked")
        seg.set_homogeneous(True)
        for b in (self.h_btn, self.m_btn):
            b.set_mode(False)
            b.get_style_context().add_class("segbtn")
            b.connect("toggled", self._on_seg)
            seg.pack_start(b, True, True, 0)
        self.dial = Dial(self._dial_change, self._dial_commit, self._dial_mode)
        pbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        pbox.set_border_width(12)
        pbox.pack_start(seg, False, False, 0)
        pbox.pack_start(self.dial, False, False, 0)
        self.pop = Gtk.Popover()
        self.pop.add(pbox)
        pbox.show_all()
        self.pop.connect("show", self._on_pop_show)
        self.btn = icon_menu_button("preferences-system-time-symbolic", "Pick on a clock")
        self.btn.set_popover(self.pop)
        self.btn.set_margin_start(6)

        self.box = Gtk.Box(spacing=6)
        for wdg in (self.hour_e, colon, self.min_e, ampm, self.btn):
            self.box.pack_start(wdg, False, False, 0)
        self.hour_e.connect("changed", self._on_hour_text)
        self.min_e.connect("changed", self._on_min_text)

    # -- values
    def get24(self):
        return self.hour % 12 + (12 if self.pm.get_active() else 0), self.minute

    def set24(self, h24, m):
        self.hour, self.minute = h24 % 12 or 12, m
        (self.pm if h24 >= 12 else self.am).set_active(True)
        self.sync()

    def sync(self):
        self._lock = True
        self.hour_e.set_text(str(self.hour))
        self.min_e.set_text(f"{self.minute:02d}")
        self._lock = False
        self.dial.hour, self.dial.minute = self.hour, self.minute
        self.dial.queue_draw()

    # -- typed text
    def _on_hour_text(self, e):
        if self._lock:
            return
        try:
            v = int(e.get_text())
        except ValueError:
            return
        if 1 <= v <= 12:
            self.hour = v
        elif 13 <= v <= 23:  # typed 24h time
            self.hour = v - 12
            self.pm.set_active(True)
        elif v == 0:
            self.hour = 12
            self.am.set_active(True)
        else:
            return
        self.dial.hour = self.hour
        self.dial.queue_draw()
        self.dlg._update_remaining()

    def _on_min_text(self, e):
        if self._lock:
            return
        try:
            v = int(e.get_text())
        except ValueError:
            return
        if 0 <= v <= 59:
            self.minute = v
            self.dial.minute = v
            self.dial.queue_draw()
            self.dlg._update_remaining()

    # -- dial popover
    def _on_pop_show(self, *_):
        self.dial.hour, self.dial.minute = self.hour, self.minute
        self.dial.set_mode("h")
        self.dial.queue_draw()

    def _on_seg(self, btn):
        if self._seg_lock or not btn.get_active():
            return
        self.dial.set_mode("h" if btn is self.h_btn else "m")

    def _dial_mode(self):  # the dial switched between hour and minute
        self._seg_lock = True
        (self.h_btn if self.dial.mode == "h" else self.m_btn).set_active(True)
        self._seg_lock = False

    def _dial_change(self):  # the dial picked something
        self.hour, self.minute = self.dial.hour, self.dial.minute
        self.sync()
        self.dlg._update_remaining()

    def _dial_commit(self):  # mouse released on the dial: hour -> minute -> done
        if self.dial.mode == "h":
            self.dial.set_mode("m")
        else:
            self.pop.popdown()


# --------------------------------------------------------------- edit dialog
class EditDialog(Gtk.Dialog):
    """Left: the form. Right: a live preview of the pop-up and its heading size."""

    def __init__(self, parent, r=None):
        super().__init__(title="Edit reminder" if r else "New reminder",
                         transient_for=parent, modal=True, use_header_bar=1)
        self.result = None
        self.rid = r["id"] if r else uuid.uuid4().hex[:8]
        self.keep_enabled = bool(r.get("enabled", True)) if r else True
        self._lock = False        # guards date entries <-> calendar feedback
        self._lock_days = False   # guards day buttons <-> repeat buttons feedback
        self._alive = True
        self.connect("destroy", lambda *_: setattr(self, "_alive", False))
        self.set_default_size(900, -1)

        hb = self.get_header_bar()
        cancel = Gtk.Button(label="Cancel")
        cancel.connect("clicked", lambda *_: self.response(Gtk.ResponseType.CANCEL))
        save_btn = Gtk.Button(label="Save")
        save_btn.get_style_context().add_class("suggested-action")
        save_btn.connect("clicked", self._on_save)
        hb.pack_start(cancel)
        hb.pack_end(save_btn)

        outer = Gtk.Box()
        self.get_content_area().add(outer)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        left.set_border_width(24)
        left.set_size_request(460, -1)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        right.set_border_width(24)
        right.set_size_request(420, -1)
        right.get_style_context().add_class("pvpane")
        outer.pack_start(left, False, False, 0)
        outer.pack_start(right, True, True, 0)

        def field_row(caption, widget):
            row = Gtk.Box(spacing=12)
            cap = Gtk.Label(label=caption)
            cap.get_style_context().add_class("fieldcap")
            cap.set_xalign(0)
            cap.set_size_request(104, -1)
            row.pack_start(cap, False, False, 0)
            row.pack_start(widget, False, False, 0)
            return row, cap

        # ---- left: mode, message
        modebox = Gtk.Box()
        modebox.get_style_context().add_class("linked")
        modebox.set_homogeneous(True)
        self.rem_btn = Gtk.RadioButton.new_with_label_from_widget(None, "Reminder")
        self.cd_btn = Gtk.RadioButton.new_with_label_from_widget(self.rem_btn, "Countdown")
        for b in (self.rem_btn, self.cd_btn):
            b.set_mode(False)
            b.get_style_context().add_class("modebtn")
            modebox.pack_start(b, True, True, 0)
        left.pack_start(modebox, False, False, 0)

        self.text = Gtk.Entry()
        self.text.get_style_context().add_class("msg")
        self.text.connect("activate", self._on_save)
        left.pack_start(self.text, False, False, 0)

        # ---- left: when (rows of  caption | compact fields)
        when = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        left.pack_start(when, False, False, 0)

        self.picker = CalendarPicker(self._on_pick, self._on_cal_commit)
        self.date_pop = Gtk.Popover()
        self.date_pop.set_border_width(8)
        self.date_pop.add(self.picker)
        self.picker.show()
        self.date_btn = icon_menu_button("x-office-calendar-symbolic", "Pick on a calendar")
        self.date_btn.set_popover(self.date_pop)
        self.date_btn.set_margin_start(6)

        self.day_e = self._big_entry(3, 2, "dateent")
        self.mon_e = self._big_entry(3, 2, "dateent")
        self.year_e = self._big_entry(5, 4, "dateent")

        def slash():
            lb = Gtk.Label()
            lb.set_markup("<span size='14000' weight='bold' alpha='50%'>/</span>")
            return lb

        date_box = Gtk.Box(spacing=6)
        for wdg in (self.day_e, slash(), self.mon_e, slash(), self.year_e, self.date_btn):
            date_box.pack_start(wdg, False, False, 0)
        self.date_row, _ = field_row("Count down to", date_box)
        when.pack_start(self.date_row, False, False, 0)

        self.tf_end = TimeField(self)   # when the countdown ends
        self.tf_rem = TimeField(self)   # when the popup rings
        self.end_row, _ = field_row("Ends at", self.tf_end.box)
        when.pack_start(self.end_row, False, False, 0)
        self.rem_row, self.rem_cap = field_row("Time", self.tf_rem.box)
        when.pack_start(self.rem_row, False, False, 0)

        # ---- left: repeat
        rep = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        left.pack_start(rep, False, False, 0)
        repbox = Gtk.Box()
        repbox.get_style_context().add_class("linked")
        repbox.set_homogeneous(True)
        self.kind_btns = {}
        first = None
        for k, name in REPEAT_SHORT:
            b = Gtk.RadioButton.new_with_label_from_widget(first, name)
            if first is None:
                first = b
            b.set_mode(False)
            b.get_style_context().add_class("segbtn")
            self.kind_btns[k] = b
            repbox.pack_start(b, True, True, 0)
        rep.pack_start(repbox, False, False, 0)

        self.days_row = Gtk.Box(spacing=5)
        self.days_row.set_homogeneous(True)
        self.day_btns = []
        for i, d in enumerate(DAYS):
            b = Gtk.ToggleButton(label=d[:2])
            b.set_tooltip_text(d)
            b.connect("toggled", self._on_day_toggled)
            self.day_btns.append(b)
            self.days_row.pack_start(b, True, True, 0)
        rep.pack_start(self.days_row, False, False, 0)

        self.int_row = Gtk.Box(spacing=10)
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
        rep.pack_start(self.int_row, False, False, 0)

        self.once_lbl = Gtk.Label(label="Rings one time, then switches itself off.")
        self.once_lbl.get_style_context().add_class("fieldcap")
        self.once_lbl.set_xalign(0)
        rep.pack_start(self.once_lbl, False, False, 0)

        # ---- left, bottom: summary
        self.rem = Gtk.Label()
        self.rem.get_style_context().add_class("summary")
        self.rem.set_xalign(0)
        self.rem.set_line_wrap(True)
        left.pack_end(self.rem, False, False, 0)

        # ---- right: preview of the pop-up
        cap_row = Gtk.Box()
        cap = Gtk.Label(label="PREVIEW")
        cap.get_style_context().add_class("cap")
        hint = Gtk.Label(label="How it looks when it rings")
        hint.get_style_context().add_class("fieldcap")
        cap_row.pack_start(cap, False, False, 0)
        cap_row.pack_end(hint, False, False, 0)
        right.pack_start(cap_row, False, False, 0)

        back = Gtk.Box()
        back.get_style_context().add_class("pvback")
        back.set_border_width(0)
        right.pack_start(back, False, False, 0)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.get_style_context().add_class("pvwin")
        card.set_margin_start(22)
        card.set_margin_end(22)
        card.set_margin_top(26)
        card.set_margin_bottom(26)
        back.pack_start(card, True, True, 0)

        ring = Gtk.Button()
        rbox = Gtk.Box(spacing=8)
        rbox.set_halign(Gtk.Align.CENTER)
        rbox.pack_start(Gtk.Image.new_from_icon_name("alarm-symbolic", Gtk.IconSize.BUTTON), False, False, 0)
        rbox.pack_start(Gtk.Label(label="Ring now (test)"), False, False, 0)
        ring.add(rbox)
        ring.set_size_request(-1, SQ)
        ring.set_tooltip_text("Show the pop-up now with the current settings, without saving")
        ring.connect("clicked", self._ring_now)
        right.pack_start(ring, False, False, 0)
        bar = Gtk.Label(label="Reminder")
        bar.get_style_context().add_class("pvbar")
        card.pack_start(bar, False, False, 0)
        pv = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        pv.set_border_width(20)
        card.pack_start(pv, False, False, 0)

        head = Gtk.Box(spacing=10)
        self.pv_tag = Gtk.Label()
        self.pv_tag.get_style_context().add_class("tag")
        self.pv_tag.set_valign(Gtk.Align.CENTER)
        self.pv_time = Gtk.Label()
        self.pv_time.get_style_context().add_class("fieldcap")
        head.pack_start(self.pv_tag, False, False, 0)
        head.pack_start(self.pv_time, False, False, 0)
        pv.pack_start(head, False, False, 0)

        trow = Gtk.Box(spacing=12)
        self.pv_icon = Gtk.Image.new_from_icon_name("alarm-symbolic", Gtk.IconSize.DIALOG)
        self.pv_icon.set_pixel_size(32)
        self.pv_icon.set_valign(Gtk.Align.CENTER)
        self.pv_title = Gtk.Label()
        self.pv_title.get_style_context().add_class("pv-title")
        self.pv_title.set_line_wrap(True)
        self.pv_title.set_max_width_chars(18)
        self.pv_title.set_xalign(0)
        self.pv_title.set_valign(Gtk.Align.CENTER)
        trow.pack_start(self.pv_icon, False, False, 0)
        trow.pack_start(self.pv_title, True, True, 0)
        pv.pack_start(trow, False, False, 0)

        self.pv_cd = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        pill = Gtk.Box()
        pill.get_style_context().add_class("datepill")
        pill.set_halign(Gtk.Align.START)
        self.pv_pill = Gtk.Label()
        pill.pack_start(self.pv_pill, False, False, 0)
        self.pv_cd.pack_start(pill, False, False, 0)
        tiles = Gtk.Box(spacing=8)
        self.pv_nums = []
        for cap_text in ("days", "hours", "min", "sec"):
            tile = Gtk.Box()
            tile.set_size_request(78, 78)
            tile.get_style_context().add_class("pvtile")
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            inner.set_halign(Gtk.Align.CENTER)
            inner.set_valign(Gtk.Align.CENTER)
            tile.pack_start(inner, True, True, 0)
            num = Gtk.Label(label="00")
            num.get_style_context().add_class("pvnum")
            ctext = Gtk.Label(label=cap_text.upper())
            ctext.get_style_context().add_class("cdcap")
            inner.pack_start(num, False, False, 0)
            inner.pack_start(ctext, False, False, 0)
            tiles.pack_start(tile, False, False, 0)
            self.pv_nums.append(num)
        self.pv_cd.pack_start(tiles, False, False, 0)
        pv.pack_start(self.pv_cd, False, False, 0)

        fake = Gtk.Box(spacing=8)
        fake.set_halign(Gtk.Align.END)
        fake.set_margin_top(6)
        for txt, ok in (("Snooze 5 min", False), ("Snooze 15 min", False), ("OK", True)):
            fl = Gtk.Label(label=txt)
            fl.get_style_context().add_class("fakebtn")
            if ok:
                fl.get_style_context().add_class("fakeok")
            fake.pack_start(fl, False, False, 0)
        pv.pack_start(fake, False, False, 0)

        # ---- right, bottom: heading size (drives the preview)
        size_sec = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        srow = Gtk.Box()
        s1 = Gtk.Label(label="Heading size")
        s1.get_style_context().add_class("fieldcap")
        s2 = Gtk.Label(label="H1 largest · H6 smallest")
        s2.get_style_context().add_class("fieldcap")
        srow.pack_start(s1, False, False, 0)
        srow.pack_end(s2, False, False, 0)
        sizebox = Gtk.Box()
        sizebox.get_style_context().add_class("linked")
        sizebox.set_homogeneous(True)
        self.size_btns = []
        first = None
        for k, _name in SIZES:
            b = Gtk.RadioButton.new_with_label_from_widget(first, k.upper())
            if first is None:
                first = b
            b.set_mode(False)
            b.get_style_context().add_class("segbtn")
            b.set_tooltip_text(_name)
            self.size_btns.append(b)
            sizebox.pack_start(b, True, True, 0)
        size_sec.pack_start(srow, False, False, 0)
        size_sec.pack_start(sizebox, False, False, 0)
        right.pack_end(size_sec, False, False, 0)

        # ---- initial values
        self._lock_days = True
        d0, end_h, end_m = date.today(), 0, 0
        size = DEFAULT_SIZE
        if r:
            self.text.set_text(r["text"])
            kind = r["repeat"]
            self.tf_rem.set24(r["hour"], r["minute"])
            t = target_dt(r) if r.get("countdown") else None
            if t:
                self.cd_btn.set_active(True)
                d0, end_h, end_m = t.date(), t.hour, t.minute
            self._set_kind(kind)
            if kind == "daily":
                days = range(7)
            elif kind == "weekdays":
                days = range(5)
            else:
                days = r.get("days", [])
            for i in days:
                self.day_btns[i].set_active(True)
            n = int(r.get("interval_min", 45))
            if n % 60 == 0:
                self.int_n.set_value(n // 60)
                self.int_unit.set_active(1)
            else:
                self.int_n.set_value(n)
                self.int_unit.set_active(0)
            size = r.get("size", DEFAULT_SIZE)
        else:
            t = datetime.now() + timedelta(minutes=5)
            self.tf_rem.set24(t.hour, t.minute - t.minute % 5)
            self._set_kind("once")
            for i in range(5):
                self.day_btns[i].set_active(True)
        self._lock_days = False
        self.tf_end.set24(end_h, end_m)
        self.picker.set_date(d0)
        self.size_btns[SIZE_KEYS.index(size if size in SIZE_KEYS else DEFAULT_SIZE)].set_active(True)

        for part, e in (("d", self.day_e), ("m", self.mon_e), ("y", self.year_e)):
            e.connect("changed", lambda ent, p=part: self._on_date_text(p, ent))
        for k, b in self.kind_btns.items():
            b.connect("toggled", self._on_kind_toggled, k)
        for b in self.size_btns:
            b.connect("toggled", self._on_size_toggled)
        self.cd_btn.connect("toggled", self._on_mode_toggled)
        self.text.connect("changed", lambda *_: self._update_remaining())

        # show everything first, then hide the parts that don't apply
        self.show_all()
        hb.show_all()
        self._sync_date_entries()
        self._on_mode_changed()
        self.text.grab_focus()
        GLib.timeout_add_seconds(1, self._tick)

    # -- widgets
    def _big_entry(self, chars, maxlen, css):
        e = Gtk.Entry()
        e.set_width_chars(1)
        e.set_size_request(SQ + 4 if chars <= 3 else 76, SQ)
        e.set_max_length(maxlen)
        e.set_alignment(0.5)
        e.get_style_context().add_class(css)
        return e

    def _kind(self):
        for k, b in self.kind_btns.items():
            if b.get_active():
                return k
        return "once"

    def _set_kind(self, k):
        self.kind_btns[k].set_active(True)

    def _size_index(self):
        for i, b in enumerate(self.size_btns):
            if b.get_active():
                return i
        return SIZE_KEYS.index(DEFAULT_SIZE)

    def _tick(self):
        if not self._alive:
            return False
        self._update_remaining()  # keeps the countdown tiles and "rings in" fresh
        return True

    # -- layout / mode
    def _on_mode_toggled(self, *_):
        # a countdown that rings only once is rarely what you want: start from "Daily"
        if self.cd_btn.get_active() and self._kind() == "once":
            self._set_kind("daily")
        self._on_mode_changed()

    def _on_mode_changed(self, *_):
        self._refresh_layout()

    def _refresh_layout(self):
        cd = self.cd_btn.get_active()
        k = self._kind()
        self.date_row.set_visible(cd)
        self.end_row.set_visible(cd)
        self.rem_cap.set_text("Remind me at" if cd else "Time")
        self.text.set_placeholder_text("What are you counting down to?" if cd
                                       else "What should I remind you?")
        self.days_row.set_visible(k in ("daily", "weekdays", "custom"))
        self.int_row.set_visible(k == "interval")
        self.once_lbl.set_visible(k == "once")
        self.rem_row.set_sensitive(k != "interval")
        self._update_remaining()

    def _on_kind_toggled(self, btn, _k):
        if btn.get_active():
            self._on_repeat_changed()

    def _on_repeat_changed(self, *_):
        k = self._kind()
        if k in ("daily", "weekdays"):  # preset the day buttons
            self._lock_days = True
            for i, b in enumerate(self.day_btns):
                b.set_active(k == "daily" or i < 5)
            self._lock_days = False
        self._refresh_layout()

    def _on_day_toggled(self, _b):
        # Changing a day while on "Daily" / "Weekdays" turns it into "Custom"
        if not self._lock_days and self._kind() in ("daily", "weekdays"):
            self._set_kind("custom")
        self._update_remaining()

    def _on_size_toggled(self, btn):
        if btn.get_active():
            self._update_remaining()

    # -- date <-> calendar
    def _sync_date_entries(self, skip=None):
        d = self.picker.date
        self._lock = True
        for e, txt in ((self.day_e, f"{d.day:02d}"), (self.mon_e, f"{d.month:02d}"),
                       (self.year_e, str(d.year))):
            if e is not skip:
                e.set_text(txt)
        self._lock = False

    def _on_pick(self):
        self._sync_date_entries()
        self._update_remaining()

    def _on_cal_commit(self):
        # date chosen -> close the calendar
        self.date_pop.popdown()

    def _on_date_text(self, part, e):
        if self._lock:
            return
        txt = e.get_text()
        try:
            v = int(txt)
        except ValueError:
            return
        d = self.picker.date
        y, m, dd = d.year, d.month, d.day
        if part == "d":
            dd = v
        elif part == "m":
            m = v
        else:
            if len(txt) != 4:
                return
            y = v
        if not (1900 <= y <= 2200 and 1 <= m <= 12):
            return
        last = calendar.monthrange(y, m)[1]
        if part == "d":
            if not 1 <= dd <= last:
                return
        else:
            dd = min(dd, last)
        self.picker.set_date(date(y, m, dd))
        self._sync_date_entries(skip=e)
        self._update_remaining()

    # -- result
    def collect(self):
        k = self._kind()
        h, m = self.tf_rem.get24()
        n = int(self.int_n.get_value()) * (60 if self.int_unit.get_active() == 1 else 1)
        days = [i for i, b in enumerate(self.day_btns) if b.get_active()]
        if k == "daily":
            days = list(range(7))
        elif k == "weekdays":
            days = list(range(5))
        cd = self.cd_btn.get_active()
        r = {
            "id": self.rid,
            "text": self.text.get_text().strip() or ("Countdown" if cd else "Reminder"),
            "hour": h,
            "minute": m,
            "repeat": k,
            "days": days,
            "interval_min": n,
            "date": once_date(h, m),
            "enabled": self.keep_enabled,
            "done": False,
            "size": SIZE_KEYS[self._size_index()],
        }
        if cd:
            eh, em = self.tf_end.get24()
            r["countdown"] = True
            r["target"] = f"{self.picker.date.isoformat()}T{eh:02d}:{em:02d}"
        return r

    def _problem(self, r):
        """Why a countdown can't be saved (None if fine)."""
        if not r.get("countdown"):
            return None
        if time_left(r).total_seconds() <= 0:
            return "That moment has already passed"
        if r["repeat"] != "interval":
            nf = next_fire(r)
            if nf is None or nf >= target_dt(r):
                return "Nothing will ring before then"
        return None

    def _update_remaining(self):
        r = self.collect()
        self._update_summary(r)
        self._update_preview(r)

    def _update_summary(self, r):
        esc = GLib.markup_escape_text
        bad = self._problem(r)
        if bad:
            self.rem.set_markup(f"<span foreground='#e5a50a'>⚠ {bad}</span>")
            return
        extra = ""
        if r.get("countdown"):
            extra = f"\n<b>{esc(fmt_delta(time_left(r)))}</b> left · {esc(dt_text(target_dt(r)))}"
        if r["repeat"] == "interval":
            first = fmt_delta(timedelta(minutes=r["interval_min"]))
            self.rem.set_markup(f"<b>{repeat_text(r)}</b>, first ring in {esc(first)}{extra}")
            return
        if r["repeat"] == "custom" and not r["days"]:
            self.rem.set_markup("<span foreground='#e5a50a'>⚠ Pick at least one day</span>")
            return
        nf = next_fire(r)
        if nf:
            self.rem.set_markup(
                f"Rings in <b>{esc(fmt_delta(nf - datetime.now()))}</b> ({day_label(nf)}){extra}")

    def _update_preview(self, r):
        """Redraw the little pop-up on the right from the current form values."""
        esc = GLib.markup_escape_text
        cd = bool(r.get("countdown"))
        ctx = self.pv_tag.get_style_context()
        ctx.remove_class("tag-rem")
        ctx.remove_class("tag-cd")
        ctx.add_class("tag-cd" if cd else "tag-rem")
        self.pv_tag.set_text("COUNTDOWN" if cd else "REMINDER")
        if r["repeat"] == "interval":
            at = datetime.now() + timedelta(minutes=r["interval_min"])
            self.pv_time.set_text(time_text(at.hour, at.minute))
        else:
            self.pv_time.set_text(time_text(r["hour"], r["minute"]))
        self.pv_title.set_text(r["text"])
        tctx = self.pv_title.get_style_context()
        for k in SIZE_KEYS:
            tctx.remove_class("pv-" + k)
        tctx.add_class("pv-" + r["size"])
        self.pv_icon.set_visible(not cd)
        self.pv_cd.set_visible(cd)
        if cd:
            t = target_dt(r)
            secs = max(int((t - datetime.now()).total_seconds()), 0)
            d, rest = divmod(secs, 86400)
            h, rest = divmod(rest, 3600)
            m, s = divmod(rest, 60)
            for lbl, val in zip(self.pv_nums, (d, h, m, s)):
                lbl.set_text(f"{val:02d}")
            self.pv_pill.set_markup(
                f"<span size='11000' weight='bold'>{esc(date_text(t))}  ·  "
                f"{time_text(t.hour, t.minute)}</span>")

    def _ring_now(self, *_):
        """Test: show the real pop-up with what is in the form, saving nothing."""
        r = self.collect()
        target = target_dt(r) if r.get("countdown") else None
        subprocess.Popen([
            sys.executable, SELF, "--ring", r["text"],
            target.isoformat(timespec="seconds") if target else "-", r["size"],
        ])

    def _on_save(self, *_):
        r = self.collect()
        if r["repeat"] == "custom" and not r["days"]:
            self._update_remaining()
            return
        if self._problem(r):
            self._update_remaining()
            return
        self.result = r
        self.response(Gtk.ResponseType.OK)


# --------------------------------------------------------------- main window
class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Reminders")
        self.set_default_size(720, 640)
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
        GLib.timeout_add_seconds(15, self.tick)
        self.show_all()

    # -- list
    def sub_text(self, r):
        if r.get("done"):
            return "Done"
        off = "off" if not r.get("enabled", True) else ""
        if r.get("countdown") and target_dt(r):
            return " · ".join(x for x in (repeat_text(r), off) if x)
        if r["repeat"] == "interval":
            return off
        if off:
            return f"{repeat_text(r)} · off"
        nf = next_fire(r)
        if nf is None:
            return repeat_text(r)
        return f"{repeat_text(r)} · in {fmt_delta(nf - datetime.now())} ({day_label(nf)})"

    def update_row(self, r, info, chip):
        esc = GLib.markup_escape_text
        sub = self.sub_text(r)
        txt = f"<span size='13000' weight='600'>{esc(big_text(r))}</span>"
        if sub:
            txt += f"   <span size='small' alpha='65%'>{esc(sub)}</span>"
        info.set_markup(txt)
        if chip is not None:
            td = time_left(r)
            chip.set_text("Passed" if td.total_seconds() <= 0 else fmt_delta(td))
            ctx = chip.get_style_context()
            for k in ("good", "warn", "hot", "dead"):
                ctx.remove_class(k)
            ctx.add_class(countdown_class(td))

    def make_row(self, r):
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        row.add(v)
        h = Gtk.Box(spacing=18)
        h.set_border_width(18)
        v.pack_start(h, True, True, 0)
        v.pack_start(Gtk.Separator(), False, False, 0)

        dim = r.get("done") or not r.get("enabled", True)
        is_cd = bool(r.get("countdown") and target_dt(r))

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        left.set_valign(Gtk.Align.CENTER)
        left.set_opacity(0.5 if dim else 1)
        line1 = Gtk.Box(spacing=12)
        tag = Gtk.Label(label="COUNTDOWN" if is_cd else "REMINDER")
        tctx = tag.get_style_context()
        tctx.add_class("tag")
        tctx.add_class("tag-cd" if is_cd else "tag-rem")
        tag.set_valign(Gtk.Align.CENTER)
        title = Gtk.Label(label=r["text"])
        title.get_style_context().add_class("rowtitle")
        title.set_xalign(0)
        title.set_line_wrap(True)
        title.set_max_width_chars(26)
        line1.pack_start(tag, False, False, 0)
        line1.pack_start(title, False, False, 0)
        info = Gtk.Label()
        info.set_xalign(0)
        left.pack_start(line1, False, False, 0)
        left.pack_start(info, False, False, 0)
        h.pack_start(left, True, True, 0)

        chip = None
        if is_cd:
            chip = Gtk.Label()
            chip.get_style_context().add_class("chip")
            chip.set_valign(Gtk.Align.CENTER)
            chip.set_opacity(0.5 if dim else 1)
            h.pack_start(chip, False, False, 0)

        sw = Gtk.Switch()
        sw.set_valign(Gtk.Align.CENTER)
        sw.set_active(bool(r.get("enabled", True)) and not r.get("done"))
        sw.set_sensitive(True)
        sw.connect("state-set", lambda _s, state, rid=r["id"]: self.on_toggle(rid, state))
        h.pack_start(sw, False, False, 0)

        edit = Gtk.Button.new_from_icon_name("document-edit-symbolic", Gtk.IconSize.BUTTON)
        edit.get_style_context().add_class("flat")
        edit.get_style_context().add_class("sq")
        edit.set_size_request(48, 48)
        edit.set_valign(Gtk.Align.CENTER)
        edit.set_tooltip_text("Edit")
        edit.connect("clicked", lambda _b, rid=r["id"]: self.on_edit(rid))
        dele = Gtk.Button.new_from_icon_name("user-trash-symbolic", Gtk.IconSize.BUTTON)
        dele.get_style_context().add_class("flat")
        dele.get_style_context().add_class("sq")
        dele.set_size_request(48, 48)
        dele.set_valign(Gtk.Align.CENTER)
        dele.set_tooltip_text("Delete")
        dele.connect("clicked", lambda _b, rid=r["id"]: self.on_delete(rid))
        h.pack_start(edit, False, False, 0)
        h.pack_start(dele, False, False, 0)

        self.subs[r["id"]] = (r, info, chip)
        self.update_row(r, info, chip)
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
            for r, info, chip in self.subs.values():
                self.update_row(r, info, chip)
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
                if state and r.get("countdown") and time_left(r) is not None \
                        and time_left(r).total_seconds() <= 0:
                    r["done"] = True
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
        load_css()

    def do_activate(self):
        win = self.props.active_window or MainWindow(self)
        win.present()


def main():
    a = sys.argv[1:]
    if a[:1] == ["--popup"] and len(a) > 1:
        run_popup(a[1])
    elif a[:1] == ["--ring"]:
        show_popup(a[1] if len(a) > 1 else "Reminder",
                   datetime.fromisoformat(a[2]) if len(a) > 2 and a[2] != "-" else None,
                   a[3] if len(a) > 3 else DEFAULT_SIZE)
    elif a[:1] == ["--sync"]:
        for r in load():
            apply(r)
    else:
        sys.exit(App().run(sys.argv[:1]))


if __name__ == "__main__":
    main()
