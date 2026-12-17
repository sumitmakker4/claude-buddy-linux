"""The Claude Buddy panel: pick an avatar, size it, preview its states, set behaviour and see
sessions. Opened by right-clicking the buddy or launching Claude Buddy from the app launcher."""
import io
import math
import os
import sys
import time

from gi.repository import GdkPixbuf, GLib, Gtk, Pango

import cairo

AUTOSTART = os.path.join(os.path.expanduser("~"), ".config", "autostart", "claude-buddy.desktop")

CSS = b"""
.cb-panel { background-color: @theme_bg_color; }
.cb-hero {
  border-radius: 18px;
  background-image: linear-gradient(160deg, alpha(@theme_selected_bg_color, 0.20), alpha(@theme_fg_color, 0.03));
  border: 1px solid alpha(@theme_fg_color, 0.08);
  padding: 14px 18px;
}
.cb-hero-name { font-size: 22px; font-weight: 800; }
.cb-hero-blurb { opacity: 0.7; }
.cb-section { font-size: 11px; font-weight: 800; letter-spacing: 1px; opacity: 0.55; margin-top: 6px; }
.cb-caption { font-size: 12px; opacity: 0.6; }
button.cb-card {
  border-radius: 16px; padding: 8px 4px 10px 4px;
  border: 2px solid alpha(@theme_fg_color, 0.08);
  background-image: none; background-color: alpha(@theme_fg_color, 0.03); box-shadow: none;
}
button.cb-card:hover { background-color: alpha(@theme_fg_color, 0.08); }
button.cb-card.selected {
  border-color: @theme_selected_bg_color;
  background-color: alpha(@theme_selected_bg_color, 0.16);
}
.cb-card-name { font-weight: 700; }
button.cb-chip {
  border-radius: 999px; padding: 3px 12px; min-height: 0;
  background-image: none; box-shadow: none;
  background-color: alpha(@theme_fg_color, 0.06); border: none;
}
button.cb-chip:checked { background-color: @theme_selected_bg_color; color: @theme_selected_fg_color; }
.cb-list { border-radius: 14px; border: 1px solid alpha(@theme_fg_color, 0.08); background-color: alpha(@theme_fg_color, 0.03); }
.cb-list row { padding: 10px 14px; }
.cb-list row:not(:last-child) { border-bottom: 1px solid alpha(@theme_fg_color, 0.06); }
.cb-row-title { font-weight: 600; }
.cb-row-sub { font-size: 12px; opacity: 0.6; }
.cb-empty { padding: 18px; opacity: 0.6; }
.cb-size-value { font-weight: 800; font-size: 15px; min-width: 52px; }
"""

BLURBS = {
    "pebble": "A round mint blob. Calm, cheerful, always on duty.",
    "tofu": "A soft little cube. Unbothered until you're needed.",
    "blip": "A friendly ghost whose hem ripples while it works.",
    "ember": "A tiny flame that flickers faster when busy.",
    "pudding": "Caramel custard on a plate. Wobbles with pride.",
}


def surface_to_pixbuf(surface):
    buf = io.BytesIO()
    surface.write_to_png(buf)
    loader = GdkPixbuf.PixbufLoader.new_with_type("png")
    loader.write(buf.getvalue())
    loader.close()
    return loader.get_pixbuf()


class FakeSession:
    def __init__(self, project, detail=""):
        self.project, self.detail = project, detail


class Panel(Gtk.Window):
    def __init__(self, buddy, mod):
        super().__init__(title="Claude Buddy")
        self.buddy, self.m = buddy, mod  # mod: the buddy module (constants, AVATARS, ...)
        self.preview_state = mod.WORKING
        self.preview_since = time.time()
        self.cards = {}
        self._size_timer = None

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(self.get_screen(), provider,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.get_style_context().add_class("cb-panel")
        self.set_default_size(560, 780)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.connect("delete-event", lambda *_: self.hide() or True)

        hb = Gtk.HeaderBar(show_close_button=True, title="Claude Buddy",
                           subtitle="Your desktop companion for Claude Code")
        self.set_titlebar(hb)

        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.add(scroller)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                       margin_top=18, margin_bottom=22, margin_start=22, margin_end=22)
        scroller.add(root)

        root.pack_start(self.build_hero(), False, False, 0)
        root.pack_start(self.section("CHOOSE YOUR BUDDY"), False, False, 0)
        root.pack_start(self.build_cards(), False, False, 0)
        root.pack_start(self.section("SIZE"), False, False, 0)
        root.pack_start(self.build_size(), False, False, 0)
        root.pack_start(self.section("BEHAVIOUR"), False, False, 0)
        root.pack_start(self.build_switches(), False, False, 0)
        root.pack_start(self.section("SESSIONS"), False, False, 0)
        self.sessions_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.pack_start(self.sessions_box, False, False, 0)
        root.pack_start(self.build_footer(), False, False, 6)

        self.refresh_sessions()
        GLib.timeout_add(50, self.animate)
        GLib.timeout_add_seconds(2, self.refresh_sessions)

    # ---------- building blocks ----------
    def section(self, text):
        lbl = Gtk.Label(label=text, xalign=0)
        lbl.get_style_context().add_class("cb-section")
        return lbl

    def render(self, avatar, state, age, scale, bubble=True, session=None, crop=None):
        """crop: (x, y, w, h) of the 200x180 canvas to keep, e.g. just the body for cards."""
        m = self.m
        cx, cy, cw, ch = crop or (0, 0, m.W, m.H)
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(cw * scale), int(ch * scale))
        cr = cairo.Context(surface)
        cr.scale(scale, scale)
        cr.translate(-cx, -cy)
        n = 1 if state == m.NEEDS else 0
        self.buddy.paint(cr, avatar, state, age, session, n, bubble=bubble)
        return surface_to_pixbuf(surface)

    def build_hero(self):
        box = Gtk.Box(spacing=16)
        box.get_style_context().add_class("cb-hero")
        self.hero_img = Gtk.Image()
        box.pack_start(self.hero_img, False, False, 0)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER)
        self.hero_name = Gtk.Label(xalign=0)
        self.hero_name.get_style_context().add_class("cb-hero-name")
        self.hero_blurb = Gtk.Label(xalign=0, wrap=True, max_width_chars=26)
        self.hero_blurb.get_style_context().add_class("cb-hero-blurb")
        right.pack_start(self.hero_name, False, False, 0)
        right.pack_start(self.hero_blurb, False, False, 0)

        hint = Gtk.Label(label="Preview a state", xalign=0, margin_top=8)
        hint.get_style_context().add_class("cb-caption")
        right.pack_start(hint, False, False, 0)
        chips = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3,
                            column_spacing=6, row_spacing=6, homogeneous=False)
        self.chips = {}
        m = self.m
        for st, label in ((m.IDLE, "Idle"), (m.WORKING, "Working"), (m.NEEDS, "Needs you"),
                          (m.DONE, "Done"), (m.ERROR, "Oops")):
            b = Gtk.ToggleButton(label=label)
            b.get_style_context().add_class("cb-chip")
            b.connect("toggled", self.on_chip, st)
            self.chips[st] = b
            chips.add(b)
        right.pack_start(chips, False, False, 0)
        box.pack_start(right, True, True, 0)
        self.chips[self.preview_state].set_active(True)
        self.update_hero_text()
        return box

    def build_cards(self):
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                           min_children_per_line=5, max_children_per_line=5,
                           column_spacing=10, row_spacing=10)
        for key, full in self.m.AVATARS.items():
            name = full.split(" (")[0]
            btn = Gtk.Button()
            btn.get_style_context().add_class("cb-card")
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            img = Gtk.Image.new_from_pixbuf(self.render(key, self.m.IDLE, 5, 0.72, bubble=False, crop=(38, 54, 124, 116)))
            lbl = Gtk.Label(label=name)
            lbl.get_style_context().add_class("cb-card-name")
            inner.pack_start(img, False, False, 0)
            inner.pack_start(lbl, False, False, 0)
            btn.add(inner)
            btn.set_tooltip_text(BLURBS.get(key, ""))
            btn.connect("clicked", self.on_card, key)
            self.cards[key] = btn
            flow.add(btn)
        self.mark_selected()
        return flow

    def build_size(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        row = Gtk.Box(spacing=10)
        small = Gtk.Image.new_from_icon_name("zoom-out-symbolic", Gtk.IconSize.BUTTON)
        big = Gtk.Image.new_from_icon_name("zoom-in-symbolic", Gtk.IconSize.BUTTON)
        self.size_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.6, 2.0, 0.05)
        self.size_scale.set_draw_value(False)
        for v, label in ((0.7, "S"), (1.0, "M"), (1.4, "L"), (1.8, "XL")):
            self.size_scale.add_mark(v, Gtk.PositionType.BOTTOM, label)
        self.size_scale.set_value(self.buddy.scale)
        self.size_value = Gtk.Label()
        self.size_value.get_style_context().add_class("cb-size-value")
        self.size_scale.connect("value-changed", self.on_size)
        row.pack_start(small, False, False, 0)
        row.pack_start(self.size_scale, True, True, 0)
        row.pack_start(big, False, False, 0)
        row.pack_start(self.size_value, False, False, 0)
        box.pack_start(row, False, False, 0)
        cap = Gtk.Label(label="Bubbles, text and effects grow and shrink with the buddy.", xalign=0)
        cap.get_style_context().add_class("cb-caption")
        box.pack_start(cap, False, False, 0)
        self.size_value.set_text(f"{round(self.buddy.scale * 100)}%")
        return box

    def list_box(self):
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.get_style_context().add_class("cb-list")
        return lb

    def text_block(self, title, sub):
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t = Gtk.Label(label=title, xalign=0, ellipsize=Pango.EllipsizeMode.END)
        t.get_style_context().add_class("cb-row-title")
        v.pack_start(t, False, False, 0)
        if sub:
            s = Gtk.Label(label=sub, xalign=0, wrap=True)
            s.get_style_context().add_class("cb-row-sub")
            v.pack_start(s, False, False, 0)
        return v

    def build_switches(self):
        lb = self.list_box()
        rows = [
            ("Show buddy on desktop", "Hide it without quitting; this panel brings it back.",
             self.buddy.get_visible(), self.on_visible),
            ("Desktop notifications", "Pop-up when a session finishes, needs you or fails.",
             self.buddy.cfg["notify"], lambda v: self.set_cfg("notify", v)),
            ("Sounds", "A soft sound for the same moments.",
             self.buddy.cfg["sound"], lambda v: self.set_cfg("sound", v)),
            ("Start at login", "Open Claude Buddy automatically when you sign in.",
             os.path.exists(AUTOSTART), self.on_autostart),
        ]
        self.switches = {}
        for title, sub, active, cb in rows:
            h = Gtk.Box(spacing=12)
            h.pack_start(self.text_block(title, sub), True, True, 0)
            sw = Gtk.Switch(active=active, valign=Gtk.Align.CENTER)
            sw.connect("notify::active", lambda w, _p, cb=cb: cb(w.get_active()))
            self.switches[title] = sw
            h.pack_start(sw, False, False, 0)
            lb.add(h)
        return lb

    def build_footer(self):
        box = Gtk.Box(spacing=8)
        tip = Gtk.Label(label="Tip: drag the buddy to move it · click it to open this panel · "
                              "Done / Oops clear when you send a new prompt", xalign=0, wrap=True)
        tip.get_style_context().add_class("cb-caption")
        box.pack_start(tip, True, True, 0)
        quit_btn = Gtk.Button(label="Quit")
        quit_btn.get_style_context().add_class("destructive-action")
        quit_btn.connect("clicked", lambda _b: Gtk.main_quit())
        box.pack_end(quit_btn, False, False, 0)
        return box

    # ---------- behaviour ----------
    def set_cfg(self, key, value):
        self.buddy.cfg[key] = value
        self.m.save_config(self.buddy.cfg)

    def on_visible(self, v):
        self.set_cfg("visible", v)
        self.buddy.show_all() if v else self.buddy.hide()

    def on_autostart(self, v):
        if v:
            os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
            script = os.path.abspath(sys.argv[0])
            with open(AUTOSTART, "w") as f:
                f.write("[Desktop Entry]\nType=Application\nName=Claude Buddy\n"
                        "Comment=Animated desktop buddy for your Claude Code sessions\n"
                        f"Exec=/usr/bin/python3 {script}\nIcon=face-smile\nTerminal=false\n"
                        "X-GNOME-Autostart-enabled=true\n")
        elif os.path.exists(AUTOSTART):
            os.remove(AUTOSTART)

    def on_card(self, _btn, key):
        self.buddy.set_avatar(key)
        self.mark_selected()
        self.update_hero_text()

    def mark_selected(self):
        cur = self.buddy.cfg.get("avatar", "pebble")
        for key, btn in self.cards.items():
            ctx = btn.get_style_context()
            (ctx.add_class if key == cur else ctx.remove_class)("selected")

    def update_hero_text(self):
        key = self.buddy.cfg.get("avatar", "pebble")
        self.hero_name.set_text(self.m.AVATARS.get(key, key).split(" (")[0])
        self.hero_blurb.set_text(BLURBS.get(key, ""))

    def on_chip(self, btn, st):
        if not btn.get_active():
            if self.preview_state == st:  # keep one chip on
                btn.set_active(True)
            return
        self.preview_state = st
        self.preview_since = time.time()
        for other, b in self.chips.items():
            if other != st and b.get_active():
                b.set_active(False)

    def on_size(self, scale):
        v = round(scale.get_value() / 0.05) * 0.05
        self.size_value.set_text(f"{round(v * 100)}%")
        if self._size_timer:
            GLib.source_remove(self._size_timer)
        self._size_timer = GLib.timeout_add(120, self.apply_size, v)

    def apply_size(self, v):
        self._size_timer = None
        self.buddy.set_size(v)
        return False

    def animate(self):
        if not self.get_visible():
            return True
        st = self.preview_state
        age = time.time() - self.preview_since
        if st == self.m.DONE and age > 4:  # replay the celebration now and then
            self.preview_since = time.time()
        detail = {self.m.NEEDS: "Bash", self.m.ERROR: "offline"}.get(st, "")
        pix = self.render(self.buddy.cfg.get("avatar", "pebble"), st, age, 1.0,
                          session=FakeSession("my-project", detail))
        self.hero_img.set_from_pixbuf(pix)
        return True

    def refresh_sessions(self):
        if not self.get_visible() and self.sessions_box.get_children():
            return True
        for c in self.sessions_box.get_children():
            self.sessions_box.remove(c)
        m = self.m
        sessions = sorted(self.buddy.sessions.values(), key=lambda s: -m.PRIORITY[s.state])
        if not sessions:
            lbl = Gtk.Label(label="No Claude Code sessions yet.\nStart claude in a terminal and "
                                  "they'll show up here.", justify=Gtk.Justification.CENTER)
            lbl.get_style_context().add_class("cb-empty")
            frame = self.list_box()
            frame.add(lbl)
            self.sessions_box.pack_start(frame, False, False, 0)
        else:
            lb = self.list_box()
            for s in sessions:
                h = Gtk.Box(spacing=12)
                r, g, b = (int(c * 255) for c in m.GLOW[s.state])
                dot = Gtk.Label()
                dot.set_markup(f'<span size="large" foreground="#{r:02x}{g:02x}{b:02x}">●</span>')
                h.pack_start(dot, False, False, 0)
                mins = int((time.time() - s.since) // 60)
                sub = m.LABEL[s.state] + (f" · {s.detail}" if s.detail else "") + \
                    (f" · {mins} min" if mins else " · just now")
                h.pack_start(self.text_block(s.project, sub), True, True, 0)
                lb.add(h)
            self.sessions_box.pack_start(lb, False, False, 0)
            btns = Gtk.Box(spacing=8, halign=Gtk.Align.END)
            clear = Gtk.Button(label="Clear finished")
            clear.connect("clicked", lambda _b: (self.buddy.dismiss(), self.refresh_sessions()))
            forget = Gtk.Button(label="Forget all")
            forget.connect("clicked", lambda _b: (self.buddy.sessions.clear(),
                                                  self.buddy.refresh(), self.refresh_sessions()))
            btns.pack_start(clear, False, False, 0)
            btns.pack_start(forget, False, False, 0)
            self.sessions_box.pack_start(btns, False, False, 0)
        self.sessions_box.show_all()
        return True

    def present_panel(self):
        self.size_scale.set_value(self.buddy.scale)
        self.switches["Show buddy on desktop"].set_active(self.buddy.get_visible())
        self.switches["Start at login"].set_active(os.path.exists(AUTOSTART))
        self.mark_selected()
        self.update_hero_text()
        self.refresh_sessions()
        self.show_all()
        self.present()
