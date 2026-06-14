#!/usr/bin/env python3
"""
Cron-Job-Manager - GTK3 frontend for the user crontab
"""

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Pango

import json
import locale
import os
import re
import subprocess
from pathlib import Path

CONFIG_DIR  = Path.home() / ".config" / "cronjob-manager"
CONFIG_FILE = CONFIG_DIR / "config.json"
I18N_DIR    = Path(__file__).parent / "i18n"

SUPPORTED_LANGUAGES = {
    "de": "Deutsch",
    "en": "English",
    "fr": "Français",
    "es": "Español",
    "it": "Italiano",
    "pt": "Português",
    "nl": "Nederlands",
    "pl": "Polski",
    "ru": "Русский",
    "tr": "Türkçe",
    "zh": "中文",
    "ja": "日本語",
}


DEFAULT_CONFIG = {"lang": "system"}

CRON_LINE_RE = re.compile(
    r"^(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(.+)$")

PRESET_CODES = ["every_minute", "every_n_minutes", "hourly",
                "daily", "weekly", "monthly", "custom"]
PRESET_KEYS = {
    "every_minute":    "preset_every_minute",
    "every_n_minutes": "preset_every_n_minutes",
    "hourly":          "preset_hourly",
    "daily":           "preset_daily",
    "weekly":          "preset_weekly",
    "monthly":         "preset_monthly",
    "custom":          "preset_custom",
}

WEEKDAY_KEYS = ["weekday_0", "weekday_1", "weekday_2", "weekday_3",
                "weekday_4", "weekday_5", "weekday_6"]


# ── Config & i18n ─────────────────────────────────────────────────────────────

def load_config():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE) as f:
                cfg = json.load(f)
            for k, v in DEFAULT_CONFIG.items():
                cfg.setdefault(k, v)
            return cfg
        except Exception:
            pass
    return dict(DEFAULT_CONFIG)


def save_config(cfg):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_FILE, "w") as f:
        json.dump(cfg, f, indent=2)


def detect_system_lang():
    try:
        loc = locale.getlocale()[0] or ""
    except Exception:
        loc = ""
    if not loc:
        loc = os.environ.get("LANG", "")
    code = loc.lower().split("_")[0].split(".")[0]
    if code in SUPPORTED_LANGUAGES and (I18N_DIR / f"{code}.json").exists():
        return code
    return "de" if code == "de" else "en"


def resolve_lang(setting):
    if setting == "system":
        return detect_system_lang()
    return setting


def load_i18n(lang):
    en = {}
    en_path = I18N_DIR / "en.json"
    if en_path.exists():
        with open(en_path) as f:
            en = json.load(f)
    if lang == "en":
        return en
    path = I18N_DIR / f"{lang}.json"
    if not path.exists():
        return en
    with open(path) as f:
        strings = json.load(f)
    for k, v in en.items():
        strings.setdefault(k, v)
    return strings

def build_lang_options(strings):
    """Liste (code, label) fuer das Sprachmenue. Sprachen ohne eigene
    i18n-Datei werden mit "(EN)" markiert (Fallback auf Englisch)."""
    opts = [("system", t(strings, "lang_system")),
            ("de", t(strings, "lang_de")),
            ("en", t(strings, "lang_en"))]
    for code, name in SUPPORTED_LANGUAGES.items():
        if code in ("de", "en"):
            continue
        label = name if (I18N_DIR / f"{code}.json").exists() else f"{name} (EN)"
        opts.append((code, label))
    return opts


def build_lang_lists(strings):
    """Wie build_lang_options, aber als getrennte Listen (codes, labels)."""
    codes, items = [], []
    for code, label in build_lang_options(strings):
        codes.append(code)
        items.append(label)
    return codes, items



def t(strings, key, **kwargs):
    s = strings.get(key, key)
    for k, v in kwargs.items():
        s = s.replace("{" + k + "}", str(v))
    return s


# ── MenuButton helper ─────────────────────────────────────────────────────────

def make_menu_button(items, on_select, min_width=150):
    btn = Gtk.MenuButton()
    btn.set_size_request(min_width, -1)
    lbl = Gtk.Label(label=items[0] if items else "")
    btn.add(lbl)
    menu = Gtk.Menu()

    def build_menu(items, current=None):
        for child in menu.get_children():
            menu.remove(child)
        group = []
        active = current if current in items else (items[0] if items else None)
        for text in items:
            item = Gtk.RadioMenuItem.new_with_label(group, text)
            group = item.get_group()
            if text == active:
                item.set_active(True)
            def _on_activate(i, tx=text):
                if i.get_active():
                    lbl.set_text(tx)
                    on_select(tx)
            item.connect("activate", _on_activate)
            menu.append(item)
        menu.show_all()
        if active:
            lbl.set_text(active)

    build_menu(items)
    btn.set_popup(menu)

    def update(new_items, current=None):
        build_menu(new_items, current)

    return btn, lbl, update


# ── Crontab helpers ───────────────────────────────────────────────────────────

class CronJob:
    def __init__(self, minute, hour, day, month, weekday, command,
                 label="", enabled=True):
        self.minute  = minute
        self.hour    = hour
        self.day     = day
        self.month   = month
        self.weekday = weekday
        self.command = command
        self.label   = label
        self.enabled = enabled

    @property
    def cron_expr(self):
        return f"{self.minute} {self.hour} {self.day} {self.month} {self.weekday}"

    def to_lines(self):
        lines = []
        if self.label:
            lines.append(f"# label: {self.label}")
        line = f"{self.cron_expr} {self.command}"
        if not self.enabled:
            line = "#" + line
        lines.append(line)
        return lines


def read_crontab():
    """Returns (preamble_lines, jobs, error)."""
    try:
        result = subprocess.run(["crontab", "-l"], capture_output=True, text=True)
        if result.returncode != 0:
            # No crontab for this user yet — not an error
            return [], [], None
        raw = result.stdout
    except FileNotFoundError as e:
        return [], [], str(e)

    preamble = []
    jobs = []
    pending_label = ""

    for line in raw.splitlines():
        stripped = line.strip()

        if stripped == "":
            pending_label = ""
            continue

        if stripped.startswith("# label:"):
            pending_label = stripped[len("# label:"):].strip()
            continue

        if stripped.startswith("#"):
            inner = stripped.lstrip("#").strip()
            m2 = CRON_LINE_RE.match(inner)
            if m2:
                minute, hour, day, month, weekday, command = m2.groups()
                jobs.append(CronJob(minute, hour, day, month, weekday, command,
                                    label=pending_label, enabled=False))
                pending_label = ""
                continue
            # generic comment, not a recognized job marker
            pending_label = ""
            preamble.append(line)
            continue

        m = CRON_LINE_RE.match(stripped)
        if m:
            minute, hour, day, month, weekday, command = m.groups()
            jobs.append(CronJob(minute, hour, day, month, weekday, command,
                                label=pending_label, enabled=True))
            pending_label = ""
            continue

        # generic line (env vars, PATH=, etc.)
        pending_label = ""
        preamble.append(line)

    return preamble, jobs, None


def write_crontab(preamble, jobs):
    lines = list(preamble)
    if preamble and jobs:
        lines.append("")
    for job in jobs:
        lines.extend(job.to_lines())
    content = "\n".join(lines) + "\n"
    try:
        result = subprocess.run(["crontab", "-"], input=content, text=True,
                                capture_output=True)
        if result.returncode != 0:
            return result.stderr.strip()
        return None
    except FileNotFoundError as e:
        return str(e)


# ── Schedule description ──────────────────────────────────────────────────────

def detect_preset(job):
    m, h, d, mo, w = job.minute, job.hour, job.day, job.month, job.weekday
    if (m, h, d, mo, w) == ("*", "*", "*", "*", "*"):
        return "every_minute", {}
    if m.startswith("*/") and h == "*" and d == "*" and mo == "*" and w == "*":
        return "every_n_minutes", {"n": m[2:]}
    if m.isdigit() and h == "*" and d == "*" and mo == "*" and w == "*":
        return "hourly", {"minute": m}
    if m.isdigit() and h.isdigit() and d == "*" and mo == "*" and w == "*":
        return "daily", {"minute": m, "hour": h}
    if m.isdigit() and h.isdigit() and d == "*" and mo == "*" and w.isdigit():
        return "weekly", {"minute": m, "hour": h, "weekday": w}
    if m.isdigit() and h.isdigit() and d.isdigit() and mo == "*" and w == "*":
        return "monthly", {"minute": m, "hour": h, "day": d}
    return "custom", {}


def describe_schedule(job, strings):
    preset, vals = detect_preset(job)
    s = strings
    if preset == "every_minute":
        return t(s, "desc_every_minute")
    if preset == "every_n_minutes":
        return t(s, "desc_every_n_minutes", n=vals["n"])
    if preset == "hourly":
        return t(s, "desc_hourly", minute=vals["minute"].zfill(2))
    if preset == "daily":
        time = f"{vals['hour'].zfill(2)}:{vals['minute'].zfill(2)}"
        return t(s, "desc_daily", time=time)
    if preset == "weekly":
        time = f"{vals['hour'].zfill(2)}:{vals['minute'].zfill(2)}"
        wd_idx = int(vals["weekday"]) % 7
        weekday = t(s, WEEKDAY_KEYS[wd_idx])
        return t(s, "desc_weekly", weekday=weekday, time=time)
    if preset == "monthly":
        time = f"{vals['hour'].zfill(2)}:{vals['minute'].zfill(2)}"
        return t(s, "desc_monthly", day=vals["day"], time=time)
    return t(s, "desc_custom", expr=job.cron_expr)


# ── Job dialog ────────────────────────────────────────────────────────────────

class JobDialog(Gtk.Dialog):
    def __init__(self, parent, strings, job=None):
        title = t(strings, "dlg_edit_title") if job else t(strings, "dlg_add_title")
        super().__init__(title=title, transient_for=parent, modal=True)
        self.strings = strings
        self.set_default_size(440, -1)
        self.add_buttons(t(strings, "btn_cancel"), Gtk.ResponseType.CANCEL,
                         t(strings, "btn_save"),   Gtk.ResponseType.OK)
        self.set_default_response(Gtk.ResponseType.OK)

        grid = Gtk.Grid(column_spacing=10, row_spacing=10,
                        margin_top=16, margin_bottom=16,
                        margin_start=16, margin_end=16)
        self.get_content_area().add(grid)

        def lbl(k): return Gtk.Label(label=t(strings, k), xalign=1)

        # Label
        grid.attach(lbl("lbl_label"), 0, 0, 1, 1)
        self.label_entry = Gtk.Entry()
        self.label_entry.set_placeholder_text(t(strings, "placeholder_label"))
        self.label_entry.set_hexpand(True)
        grid.attach(self.label_entry, 1, 0, 2, 1)

        # Command
        grid.attach(lbl("lbl_command"), 0, 1, 1, 1)
        cmd_box = Gtk.Box(spacing=4)
        self.command_entry = Gtk.Entry()
        self.command_entry.set_placeholder_text(t(strings, "placeholder_command"))
        self.command_entry.set_hexpand(True)
        btn_browse = Gtk.Button(label="…")
        btn_browse.connect("clicked", self._browse)
        cmd_box.pack_start(self.command_entry, True, True, 0)
        cmd_box.pack_start(btn_browse, False, False, 0)
        grid.attach(cmd_box, 1, 1, 2, 1)

        # Preset
        grid.attach(lbl("lbl_preset"), 0, 2, 1, 1)
        preset_items = [t(strings, PRESET_KEYS[c]) for c in PRESET_CODES]
        self.preset_menu_btn, self._preset_lbl, self._preset_update = make_menu_button(
            preset_items, self._on_preset_selected, min_width=200)
        grid.attach(self.preset_menu_btn, 1, 2, 2, 1)

        # Stack with schedule widgets per preset
        self.stack = Gtk.Stack()
        grid.attach(self.stack, 0, 3, 3, 1)

        # every_minute: nothing
        self.stack.add_named(Gtk.Box(), "every_minute")

        # every_n_minutes
        box_n = Gtk.Box(spacing=8)
        box_n.pack_start(Gtk.Label(label=t(strings, "lbl_every_n")), False, False, 0)
        self.spin_n = Gtk.SpinButton.new_with_range(1, 59, 1)
        self.spin_n.set_value(5)
        box_n.pack_start(self.spin_n, False, False, 0)
        self.stack.add_named(box_n, "every_n_minutes")

        # hourly
        box_hourly = Gtk.Box(spacing=8)
        box_hourly.pack_start(Gtk.Label(label=t(strings, "lbl_minute")), False, False, 0)
        self.spin_hourly_minute = Gtk.SpinButton.new_with_range(0, 59, 1)
        box_hourly.pack_start(self.spin_hourly_minute, False, False, 0)
        self.stack.add_named(box_hourly, "hourly")

        # daily
        box_daily = Gtk.Box(spacing=8)
        box_daily.pack_start(Gtk.Label(label=t(strings, "lbl_time")), False, False, 0)
        self.spin_daily_hour = Gtk.SpinButton.new_with_range(0, 23, 1)
        self.spin_daily_min  = Gtk.SpinButton.new_with_range(0, 59, 1)
        box_daily.pack_start(self.spin_daily_hour, False, False, 0)
        box_daily.pack_start(Gtk.Label(label=":"), False, False, 0)
        box_daily.pack_start(self.spin_daily_min, False, False, 0)
        self.stack.add_named(box_daily, "daily")

        # weekly
        box_weekly = Gtk.Box(spacing=8)
        box_weekly.pack_start(Gtk.Label(label=t(strings, "lbl_weekday_select")), False, False, 0)
        weekday_items = [t(strings, k) for k in WEEKDAY_KEYS]
        self.weekday_menu_btn, self._weekday_lbl, self._weekday_update = make_menu_button(
            weekday_items, lambda _t: None, min_width=120)
        box_weekly.pack_start(self.weekday_menu_btn, False, False, 0)
        box_weekly.pack_start(Gtk.Label(label=t(strings, "lbl_time")), False, False, 0)
        self.spin_weekly_hour = Gtk.SpinButton.new_with_range(0, 23, 1)
        self.spin_weekly_min  = Gtk.SpinButton.new_with_range(0, 59, 1)
        box_weekly.pack_start(self.spin_weekly_hour, False, False, 0)
        box_weekly.pack_start(Gtk.Label(label=":"), False, False, 0)
        box_weekly.pack_start(self.spin_weekly_min, False, False, 0)
        self.stack.add_named(box_weekly, "weekly")

        # monthly
        box_monthly = Gtk.Box(spacing=8)
        box_monthly.pack_start(Gtk.Label(label=t(strings, "lbl_day_of_month")), False, False, 0)
        self.spin_monthly_day = Gtk.SpinButton.new_with_range(1, 31, 1)
        box_monthly.pack_start(self.spin_monthly_day, False, False, 0)
        box_monthly.pack_start(Gtk.Label(label=t(strings, "lbl_time")), False, False, 0)
        self.spin_monthly_hour = Gtk.SpinButton.new_with_range(0, 23, 1)
        self.spin_monthly_min  = Gtk.SpinButton.new_with_range(0, 59, 1)
        box_monthly.pack_start(self.spin_monthly_hour, False, False, 0)
        box_monthly.pack_start(Gtk.Label(label=":"), False, False, 0)
        box_monthly.pack_start(self.spin_monthly_min, False, False, 0)
        self.stack.add_named(box_monthly, "monthly")

        # custom
        grid_custom = Gtk.Grid(column_spacing=6, row_spacing=4)
        self.custom_entries = {}
        for i, (key, field) in enumerate(
            [("lbl_minute", "minute"), ("lbl_hour", "hour"),
             ("lbl_day", "day"), ("lbl_month", "month"),
             ("lbl_weekday", "weekday")]):
            grid_custom.attach(Gtk.Label(label=t(strings, key), xalign=0), i, 0, 1, 1)
            e = Gtk.Entry()
            e.set_placeholder_text("*")
            e.set_width_chars(4)
            grid_custom.attach(e, i, 1, 1, 1)
            self.custom_entries[field] = e
        self.stack.add_named(grid_custom, "custom")

        self.show_all()

        # Populate from existing job
        if job:
            self.label_entry.set_text(job.label)
            self.command_entry.set_text(job.command)
            preset, vals = detect_preset(job)
            self._populate_preset(preset, job, vals)
            self._preset_update(preset_items,
                                preset_items[PRESET_CODES.index(preset)])
            self.stack.set_visible_child_name(preset)
        else:
            self.stack.set_visible_child_name("every_minute")

    def _populate_preset(self, preset, job, vals):
        if preset == "every_n_minutes":
            self.spin_n.set_value(int(vals["n"]))
        elif preset == "hourly":
            self.spin_hourly_minute.set_value(int(vals["minute"]))
        elif preset == "daily":
            self.spin_daily_hour.set_value(int(vals["hour"]))
            self.spin_daily_min.set_value(int(vals["minute"]))
        elif preset == "weekly":
            self.spin_weekly_hour.set_value(int(vals["hour"]))
            self.spin_weekly_min.set_value(int(vals["minute"]))
            wd_idx = int(vals["weekday"]) % 7
            items = [t(self.strings, k) for k in WEEKDAY_KEYS]
            self._weekday_update(items, items[wd_idx])
        elif preset == "monthly":
            self.spin_monthly_hour.set_value(int(vals["hour"]))
            self.spin_monthly_min.set_value(int(vals["minute"]))
            self.spin_monthly_day.set_value(int(vals["day"]))
        elif preset == "custom":
            self.custom_entries["minute"].set_text(job.minute)
            self.custom_entries["hour"].set_text(job.hour)
            self.custom_entries["day"].set_text(job.day)
            self.custom_entries["month"].set_text(job.month)
            self.custom_entries["weekday"].set_text(job.weekday)

    def _on_preset_selected(self, display_text):
        items = [t(self.strings, PRESET_KEYS[c]) for c in PRESET_CODES]
        idx = items.index(display_text)
        self.stack.set_visible_child_name(PRESET_CODES[idx])

    def _browse(self, _):
        dialog = Gtk.FileChooserDialog(
            title=t(self.strings, "dlg_pick_command"), transient_for=self, modal=True,
            action=Gtk.FileChooserAction.OPEN)
        dialog.add_buttons(t(self.strings, "btn_cancel"), Gtk.ResponseType.CANCEL,
                           t(self.strings, "btn_choose"), Gtk.ResponseType.OK)
        if dialog.run() == Gtk.ResponseType.OK:
            path = dialog.get_filename()
            current = self.command_entry.get_text().strip()
            self.command_entry.set_text((current + " " if current else "") + path)
        dialog.destroy()

    def get_job(self):
        items = [t(self.strings, PRESET_KEYS[c]) for c in PRESET_CODES]
        preset = PRESET_CODES[items.index(self._preset_lbl.get_text())]

        if preset == "every_minute":
            minute, hour, day, month, weekday = "*", "*", "*", "*", "*"
        elif preset == "every_n_minutes":
            minute, hour, day, month, weekday = f"*/{int(self.spin_n.get_value())}", "*", "*", "*", "*"
        elif preset == "hourly":
            minute, hour, day, month, weekday = str(int(self.spin_hourly_minute.get_value())), "*", "*", "*", "*"
        elif preset == "daily":
            minute = str(int(self.spin_daily_min.get_value()))
            hour   = str(int(self.spin_daily_hour.get_value()))
            day, month, weekday = "*", "*", "*"
        elif preset == "weekly":
            minute = str(int(self.spin_weekly_min.get_value()))
            hour   = str(int(self.spin_weekly_hour.get_value()))
            weekday_items = [t(self.strings, k) for k in WEEKDAY_KEYS]
            weekday = str(weekday_items.index(self._weekday_lbl.get_text()))
            day, month = "*", "*"
        elif preset == "monthly":
            minute = str(int(self.spin_monthly_min.get_value()))
            hour   = str(int(self.spin_monthly_hour.get_value()))
            day    = str(int(self.spin_monthly_day.get_value()))
            month, weekday = "*", "*"
        else:  # custom
            minute  = self.custom_entries["minute"].get_text().strip() or "*"
            hour    = self.custom_entries["hour"].get_text().strip() or "*"
            day     = self.custom_entries["day"].get_text().strip() or "*"
            month   = self.custom_entries["month"].get_text().strip() or "*"
            weekday = self.custom_entries["weekday"].get_text().strip() or "*"

        return CronJob(minute, hour, day, month, weekday,
                       self.command_entry.get_text().strip(),
                       label=self.label_entry.get_text().strip())


# ── Main window ───────────────────────────────────────────────────────────────

class CronJobManagerWindow(Gtk.Window):
    def __init__(self):
        super().__init__()
        self.set_default_size(720, 440)
        self._jobs = []
        self._preamble = []

        self.cfg = load_config()
        self.strings = load_i18n(resolve_lang(self.cfg.get("lang", "system")))
        s = self.strings

        self.set_title(t(s, "app_title"))

        # HeaderBar
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.props.title = t(s, "app_title")
        self.set_titlebar(header)

        about_btn = Gtk.Button()
        about_btn.set_image(Gtk.Image.new_from_icon_name("help-about-symbolic", Gtk.IconSize.BUTTON))
        about_btn.set_tooltip_text(t(self.strings, "tooltip_about"))
        about_btn.connect("clicked", self._on_about)
        header.pack_end(about_btn)

        self._lang_options = build_lang_options(self.strings)
        self.lang_menu_btn = Gtk.MenuButton()
        self.lang_menu_btn.set_size_request(170, -1)
        self._lang_label = Gtk.Label()
        self.lang_menu_btn.add(self._lang_label)
        lang_menu = Gtk.Menu()
        group = []
        current_lang = self.cfg.get("lang", "system")
        for code, key in self._lang_options:
            item = Gtk.RadioMenuItem.new_with_label(group, t(s, key))
            group = item.get_group()
            if code == current_lang:
                item.set_active(True)
                self._lang_label.set_text(t(s, key))
            item.connect("activate", self._on_lang_menu_item, code)
            lang_menu.append(item)
        lang_menu.show_all()
        self.lang_menu_btn.set_popup(lang_menu)
        header.pack_end(self.lang_menu_btn)

        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        vbox.set_margin_top(10)
        vbox.set_margin_bottom(10)
        vbox.set_margin_start(10)
        vbox.set_margin_end(10)
        self.add(vbox)

        # Toolbar
        toolbar = Gtk.Box(spacing=6)
        for key, cb in [
            ("btn_add",     self._on_add),
            ("btn_edit",    self._on_edit),
            ("btn_remove",  self._on_remove),
            ("btn_toggle",  self._on_toggle),
            ("btn_refresh", self._refresh),
        ]:
            btn = Gtk.Button(label=t(s, key))
            btn.connect("clicked", lambda _, f=cb: f())
            toolbar.pack_start(btn, False, False, 0)
        vbox.pack_start(toolbar, False, False, 0)

        # ListStore: enabled(bool), schedule, command, label, weight
        self.store = Gtk.ListStore(bool, str, str, str, int)
        self.tv = Gtk.TreeView(model=self.store)
        self.tv.get_selection().set_mode(Gtk.SelectionMode.SINGLE)
        self.tv.connect("row-activated", lambda *_: self._on_edit())

        r_enabled = Gtk.CellRendererToggle()
        r_enabled.connect("toggled", self._on_enabled_toggled)
        c_enabled = Gtk.TreeViewColumn(t(s, "col_enabled"), r_enabled, active=0)
        self.tv.append_column(c_enabled)

        r_sched = Gtk.CellRendererText()
        r_sched.set_property("weight-set", True)
        c_sched = Gtk.TreeViewColumn(t(s, "col_schedule"), r_sched, text=1, weight=4)
        c_sched.set_resizable(True)
        c_sched.set_min_width(180)
        self.tv.append_column(c_sched)

        r_cmd = Gtk.CellRendererText()
        r_cmd.set_property("ellipsize", Pango.EllipsizeMode.END)
        r_cmd.set_property("weight-set", True)
        c_cmd = Gtk.TreeViewColumn(t(s, "col_command"), r_cmd, text=2, weight=4)
        c_cmd.set_expand(True)
        c_cmd.set_resizable(True)
        self.tv.append_column(c_cmd)

        r_label = Gtk.CellRendererText()
        r_label.set_property("weight-set", True)
        c_label = Gtk.TreeViewColumn(t(s, "col_label"), r_label, text=3, weight=4)
        c_label.set_resizable(True)
        c_label.set_min_width(140)
        self.tv.append_column(c_label)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.tv)
        vbox.pack_start(scroll, True, True, 0)

        self.statusbar = Gtk.Statusbar()
        self.ctx = self.statusbar.get_context_id("main")
        vbox.pack_start(self.statusbar, False, False, 0)

        self._refresh()

    # ── Internal ──────────────────────────────────────────────────────────────

    def _set_status(self, text):
        self.statusbar.pop(self.ctx)
        self.statusbar.push(self.ctx, text)

    def _refresh(self):
        s = self.strings
        preamble, jobs, err = read_crontab()
        if err:
            self._set_status(t(s, "err_crontab_read", err=err))
            return
        self._preamble = preamble
        self._jobs = jobs
        self.store.clear()
        for job in jobs:
            weight = Pango.Weight.NORMAL if job.enabled else Pango.Weight.LIGHT
            self.store.append([
                job.enabled,
                describe_schedule(job, s),
                job.command,
                job.label,
                weight,
            ])
        if not jobs:
            self._set_status(t(s, "no_jobs"))
        else:
            self._set_status(t(s, "status_jobs_loaded", n=len(jobs)))

    def _save(self):
        s = self.strings
        err = write_crontab(self._preamble, self._jobs)
        if err:
            self._set_status(t(s, "err_crontab_write", err=err))
            return False
        return True

    def _selected_index(self):
        s = self.strings
        model, it = self.tv.get_selection().get_selected()
        if it is None:
            self._set_status(t(s, "err_no_selection"))
            return None
        return model.get_path(it).get_indices()[0]

    # ── Actions ───────────────────────────────────────────────────────────────

    def _on_add(self):
        s = self.strings
        dialog = JobDialog(self, s)
        if dialog.run() == Gtk.ResponseType.OK:
            job = dialog.get_job()
            dialog.destroy()
            if not job.command:
                self._set_status(t(s, "err_no_command"))
                return
            self._jobs.append(job)
            if self._save():
                self._refresh()
                self._set_status(t(s, "status_saved"))
        else:
            dialog.destroy()

    def _on_edit(self):
        s = self.strings
        idx = self._selected_index()
        if idx is None: return
        dialog = JobDialog(self, s, job=self._jobs[idx])
        if dialog.run() == Gtk.ResponseType.OK:
            job = dialog.get_job()
            dialog.destroy()
            if not job.command:
                self._set_status(t(s, "err_no_command"))
                return
            job.enabled = self._jobs[idx].enabled
            self._jobs[idx] = job
            if self._save():
                self._refresh()
                self._set_status(t(s, "status_saved"))
        else:
            dialog.destroy()

    def _on_remove(self):
        s = self.strings
        idx = self._selected_index()
        if idx is None: return
        dialog = Gtk.MessageDialog(
            transient_for=self, modal=True,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.YES_NO,
            text=t(s, "confirm_remove"),
        )
        if dialog.run() == Gtk.ResponseType.YES:
            del self._jobs[idx]
            if self._save():
                self._refresh()
                self._set_status(t(s, "status_removed"))
        dialog.destroy()

    def _on_toggle(self):
        s = self.strings
        idx = self._selected_index()
        if idx is None: return
        self._jobs[idx].enabled = not self._jobs[idx].enabled
        if self._save():
            self._refresh()
            key = "status_enabled" if self._jobs[idx].enabled else "status_disabled"
            self._set_status(t(s, key))

    def _on_enabled_toggled(self, renderer, path):
        idx = int(path)
        self._jobs[idx].enabled = not self._jobs[idx].enabled
        if self._save():
            self._refresh()
            s = self.strings
            key = "status_enabled" if self._jobs[idx].enabled else "status_disabled"
            self._set_status(t(s, key))

    def _on_about(self, _btn):
        dlg = Gtk.AboutDialog(transient_for=self, modal=True)
        dlg.set_program_name(t(self.strings, "app_title"))
        dlg.set_version("1.0")
        dlg.set_comments(t(self.strings, "about_comments"))
        dlg.set_license_type(Gtk.License.MIT_X11)
        dlg.run()
        dlg.destroy()

    def _on_lang_menu_item(self, item, code):
        if not item.get_active(): return
        if code == self.cfg.get("lang"): return
        self.cfg["lang"] = code
        save_config(self.cfg)
        for c, key in self._lang_options:
            if c == code:
                self._lang_label.set_text(t(self.strings, key))
                break
        new_strings = load_i18n(resolve_lang(code))
        dlg = Gtk.MessageDialog(
            transient_for=self, flags=0,
            message_type=Gtk.MessageType.INFO,
            buttons=Gtk.ButtonsType.OK,
            text=t(new_strings, "restart_hint"),
        )
        dlg.run()
        dlg.destroy()


def main():
    win = CronJobManagerWindow()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
