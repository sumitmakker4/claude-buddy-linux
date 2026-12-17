#!/usr/bin/env python3
"""Claude Buddy for Linux: a small animated desktop buddy (Pebble) that shows what your
Claude Code sessions are doing. Claude Code hooks POST events to 127.0.0.1; Pebble shows
the most urgent session's state and sends desktop notifications.

States: idle (dozing), working (typing), done (jump + confetti), needs you (waves, red glow),
error (shakes). Left-drag to move, left-click to dismiss Done/Oops, right-click for the menu.
"""
import os

# GNOME on Wayland ignores "keep above" and window positions; XWayland honours both.
os.environ.setdefault("GDK_BACKEND", "x11")

import io
import json
import math
import random
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

import cairo  # noqa: E402
from gi.repository import GdkPixbuf  # noqa: E402

try:  # Needs python3-gi-cairo; without it Pebble is drawn to an image and shown in a Gtk.Image.
    gi.require_foreign("cairo")
    NATIVE_DRAW = True
except ImportError:
    NATIVE_DRAW = False

PORT = int(os.environ.get("CLAUDE_BUDDY_PORT", "47822"))
CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".config", "claude-buddy-linux")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
W, H = 200, 180
STALE_WORKING_SECS = 30 * 60

# Avatar id -> menu name. Every avatar is drawn in code on the same canvas.
AVATARS = {"pebble": "Pebble (mint blob)", "tofu": "Tofu (soft cube)", "blip": "Blip (little ghost)",
           "ember": "Ember (flame)", "pudding": "Pudding (caramel custard)"}
SIZES = [("Small", 0.7), ("Medium", 1.0), ("Large", 1.4), ("Extra large", 1.8)]

IDLE, WORKING, DONE, NEEDS, ERROR = "idle", "working", "done", "needs", "error"
PRIORITY = {NEEDS: 4, ERROR: 3, DONE: 2, WORKING: 1, IDLE: 0}
LABEL = {IDLE: "Idle", WORKING: "Working", DONE: "Done", NEEDS: "Needs you", ERROR: "Error"}
# Colour of the ">_" prompt on Pebble's belly for each state.
GLOW = {
    IDLE: (0.55, 0.60, 0.62),
    WORKING: (0.25, 0.55, 1.00),
    DONE: (0.20, 0.80, 0.35),
    NEEDS: (0.95, 0.22, 0.25),
    ERROR: (1.00, 0.55, 0.10),
}


def load_config():
    cfg = {"x": None, "y": None, "notify": False, "sound": False, "avatar": "pebble", "size": 1.0, "visible": True}
    try:
        with open(CONFIG_FILE) as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_FILE, "w") as f:
            json.dump(cfg, f)
    except OSError:
        pass


class Session:
    def __init__(self, sid, cwd):
        self.sid = sid
        self.cwd = cwd or ""
        self.state = IDLE
        self.detail = ""
        self.since = time.time()
        self.heard = time.time()

    @property
    def project(self):
        return os.path.basename(self.cwd.rstrip("/")) or "session"

    def set(self, state, detail=""):
        changed = state != self.state
        if changed:
            self.since = time.time()
        self.state = state
        self.detail = detail
        return changed


# body colour, outline colour, top-of-gradient colour, shine position (or None)
AVATAR_STYLE = {
    "pebble": ((0.47, 0.83, 0.71), (0.18, 0.45, 0.40), (0.59, 0.93, 0.83), (-22, -66)),
    "tofu": ((0.95, 0.93, 0.88), (0.52, 0.48, 0.44), (1.0, 0.99, 0.97), (-26, -66)),
    "blip": ((0.62, 0.74, 1.0), (0.26, 0.33, 0.62), (0.80, 0.86, 1.0), (-22, -70)),
    "ember": ((1.0, 0.80, 0.25), (0.72, 0.25, 0.05), (1.0, 0.42, 0.15), None),
    "pudding": ((1.0, 0.86, 0.47), (0.55, 0.36, 0.14), (1.0, 0.92, 0.62), (-22, -72)),
}


def body_path(cr, key, st, t):
    """Builds the outline path of an avatar's body (origin: bottom centre)."""
    cr.new_path()
    if key == "tofu":
        x, y, w, h, r = -44, -82, 88, 80, 18
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
        cr.close_path()
    elif key == "blip":
        speed = 7 if st in (WORKING, NEEDS) else 3
        cr.move_to(-44, -44)
        cr.arc(0, -44, 44, math.pi, 2 * math.pi)
        cr.line_to(44, -8)
        for i in range(4):
            x0 = 44 - 22 * i
            wv = 6 * math.sin(t * speed + i * 1.6)
            cr.curve_to(x0 - 6, -8 + 7 + wv, x0 - 16, -8 + 7 - wv, x0 - 22, -8)
        cr.close_path()
    elif key == "ember":
        speed = 9 if st in (WORKING, NEEDS) else 3
        sw = 5 * math.sin(t * speed)
        cr.move_to(sw, -90)
        cr.curve_to(sw + 12, -70, 46, -60, 44, -34)
        cr.curve_to(44, -12, 24, 0, 0, 0)
        cr.curve_to(-24, 0, -44, -12, -44, -34)
        cr.curve_to(-46, -60, sw - 12, -70, sw, -90)
        cr.close_path()
    elif key == "pudding":
        cr.move_to(-47, -8)
        cr.line_to(47, -8)
        cr.line_to(37, -68)
        cr.curve_to(34, -82, -34, -82, -37, -68)
        cr.close_path()
    else:  # pebble
        cr.save()
        cr.translate(0, -42)
        cr.scale(48, 42)
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()


class Buddy(Gtk.Window):
    def __init__(self):
        super().__init__(title="Claude Buddy")
        self.cfg = load_config()
        self.sessions = {}
        self.shown_state = IDLE
        self.state_since = time.time()
        self.confetti = []
        self.zs = []
        self.last_frame = 0.0
        self.press = None
        self.dragging = False
        self.has_sound = shutil.which("canberra-gtk-play") is not None
        self.has_notify = shutil.which("notify-send") is not None

        self.set_decorated(False)
        self.set_resizable(False)
        sc = self.scale
        self.set_size_request(int(W * sc), int(H * sc))
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.stick()
        visual = self.get_screen().get_rgba_visual()
        if visual is not None:
            self.set_visual(visual)

        if self.cfg["x"] is not None:
            self.move(self.cfg["x"], self.cfg["y"])
        else:
            geo = Gdk.Display.get_default().get_primary_monitor() or \
                Gdk.Display.get_default().get_monitor(0)
            r = geo.get_workarea()
            self.move(r.x + r.width - int(W * sc) - 30, r.y + r.height - int(H * sc) - 30)

        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                        Gdk.EventMask.POINTER_MOTION_MASK)
        if NATIVE_DRAW:
            self.set_app_paintable(True)
            self.connect("draw", self.on_draw)
        else:
            css = Gtk.CssProvider()
            css.load_from_data(b"window, image { background-color: transparent; }")
            Gtk.StyleContext.add_provider_for_screen(
                self.get_screen(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self.image = Gtk.Image()
            self.add(self.image)
        self.connect("button-press-event", self.on_press)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("configure-event", self.on_configure)
        self.connect("destroy", Gtk.main_quit)

        GLib.timeout_add(33, self.tick)
        GLib.timeout_add_seconds(60, self.sweep_stale)

    @property
    def scale(self):
        sc = self.cfg.get("size", 1.0)
        return sc if isinstance(sc, (int, float)) and 0.4 <= sc <= 3 else 1.0

    def set_size(self, sc):
        """Resize, keeping the buddy's feet where they are on screen."""
        x, y = self.get_position()
        ow, oh = self.get_size()
        self.cfg["size"] = sc
        w, h = int(W * sc), int(H * sc)
        self.set_size_request(w, h)
        self.resize(w, h)
        self.move(x + (ow - w) // 2, y + oh - h)
        save_config(self.cfg)
        self.last_frame = 0

    def set_avatar(self, key):
        self.cfg["avatar"] = key
        save_config(self.cfg)
        self.last_frame = 0

    # ---------- events from Claude Code ----------
    def handle_event(self, ev):
        name = ev.get("hook_event_name", "")
        sid = ev.get("session_id") or "unknown"
        cwd = ev.get("cwd", "")
        if name == "SessionEnd":
            self.sessions.pop(sid, None)
            self.refresh()
            return False
        s = self.sessions.get(sid)
        if s is None:
            s = self.sessions[sid] = Session(sid, cwd)
        if cwd:
            s.cwd = cwd
        s.heard = time.time()

        new, detail = None, ""
        if name == "UserPromptSubmit":
            new = WORKING
        elif name in ("PreToolUse", "PostToolUse", "PostToolUseFailure", "SubagentStart",
                      "SubagentStop", "PreCompact", "PostCompact"):
            # A tool running means a permission prompt was answered; Done/Oops stay put.
            if s.state in (NEEDS, IDLE):
                new = WORKING
        elif name == "PermissionRequest":
            new, detail = NEEDS, ev.get("tool_name", "")
        elif name == "Notification":
            ntype = ev.get("notification_type", "")
            msg = ev.get("message", "")
            if ntype in ("permission_prompt", "elicitation_dialog") or \
                    (not ntype and "permission" in msg.lower()):
                new, detail = NEEDS, s.detail if s.state == NEEDS else ""
        elif name == "Stop":
            new = DONE
        elif name == "StopFailure":
            err = ev.get("error", "")
            new, detail = ERROR, ("usage limit" if "rate_limit" in str(err) else str(err)[:40])

        if new is not None and s.set(new, detail or (s.detail if new == NEEDS else "")):
            self.announce(s)
        self.refresh()
        return False

    def announce(self, s):
        if s.state == DONE:
            title, body, urgency, sound = "Claude is done", s.project, "normal", "complete"
        elif s.state == NEEDS:
            title = "Claude needs you" + (f" · {s.detail}" if s.detail else "")
            body, urgency, sound = s.project, "critical", "dialog-warning"
        elif s.state == ERROR:
            title = "Claude stopped: " + (s.detail or "error")
            body, urgency, sound = s.project, "critical", "dialog-error"
        else:
            return
        if self.cfg["notify"] and self.has_notify:
            subprocess.Popen(["notify-send", "-a", "Claude Code", "-u", urgency, title, body],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if self.cfg["sound"] and self.has_sound:
            subprocess.Popen(["canberra-gtk-play", "-i", sound],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def top_session(self):
        if not self.sessions:
            return None
        return max(self.sessions.values(), key=lambda s: (PRIORITY[s.state], s.since))

    def refresh(self):
        top = self.top_session()
        state = top.state if top else IDLE
        if state != self.shown_state:
            self.shown_state = state
            self.state_since = time.time()
            if state == DONE:
                self.spawn_confetti()

    def sweep_stale(self):
        now = time.time()
        for s in self.sessions.values():
            if s.state == WORKING and now - s.heard > STALE_WORKING_SECS:
                s.set(IDLE)
        self.refresh()
        return True

    # ---------- mouse ----------
    def on_press(self, _w, e):
        if e.button == 1:
            self.press = (e.x_root, e.y_root, e.time)
            self.dragging = False
        return True

    def on_motion(self, _w, e):
        if self.press and not self.dragging:
            if abs(e.x_root - self.press[0]) + abs(e.y_root - self.press[1]) > 4:
                self.dragging = True
                self.begin_move_drag(1, int(self.press[0]), int(self.press[1]), self.press[2])
        return True

    def on_release(self, _w, e):
        if e.button == 1 and self.press and not self.dragging:
            self.open_panel()
        self.press = None
        return True

    def on_configure(self, _w, _e):
        x, y = self.get_position()
        if (x, y) != (self.cfg["x"], self.cfg["y"]):
            self.cfg["x"], self.cfg["y"] = x, y
            GLib.timeout_add(500, self.save_if_still, x, y)
        return False

    def save_if_still(self, x, y):
        if (self.cfg["x"], self.cfg["y"]) == (x, y):
            save_config(self.cfg)
        return False

    def dismiss(self):
        for s in self.sessions.values():
            if s.state in (DONE, ERROR):
                s.set(IDLE)
        self.refresh()

    def open_panel(self):
        if getattr(self, "panel", None) is None:
            from panel import Panel
            self.panel = Panel(self, sys.modules[__name__])
        self.panel.present_panel()
        return False

    # ---------- animation ----------
    def spawn_confetti(self):
        cols = [(1, .35, .4), (1, .8, .2), (.3, .7, 1), (.4, .9, .5), (.8, .5, 1)]
        self.confetti = [{
            "x": 100, "y": 95, "vx": random.uniform(-3, 3), "vy": random.uniform(-7, -3),
            "r": random.uniform(0, 6.28), "vr": random.uniform(-.3, .3),
            "c": random.choice(cols), "life": random.uniform(1.2, 2.0)} for _ in range(40)]

    def tick(self):
        dt = 0.033
        for p in self.confetti:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["vy"] += 0.25
            p["r"] += p["vr"]
            p["life"] -= dt
        self.confetti = [p for p in self.confetti if p["life"] > 0]
        if self.shown_state == IDLE and random.random() < 0.012 and len(self.zs) < 3:
            self.zs.append({"x": 135, "y": 80, "life": 2.5})
        for z in self.zs:
            z["y"] -= 0.6
            z["x"] += 0.25
            z["life"] -= dt
        self.zs = [z for z in self.zs if z["life"] > 0 and self.shown_state == IDLE]
        # Fewer frames when little moves: keeps CPU low while it sits there.
        busy = self.confetti or self.shown_state in (WORKING, NEEDS) or \
            time.time() - self.state_since < 1.5
        now = time.time()
        if now - self.last_frame < (1 / 24 if busy else 1 / 8):
            return True
        self.last_frame = now
        if NATIVE_DRAW:
            self.queue_draw()
        else:
            sc = self.scale
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(W * sc), int(H * sc))
            self.on_draw(None, cairo.Context(surface))
            buf = io.BytesIO()
            surface.write_to_png(buf)
            loader = GdkPixbuf.PixbufLoader.new_with_type("png")
            loader.write(buf.getvalue())
            loader.close()
            self.image.set_from_pixbuf(loader.get_pixbuf())
        return True

    def on_draw(self, _w, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.scale(self.scale, self.scale)
        n = sum(1 for s in self.sessions.values() if s.state == NEEDS)
        self.paint(cr, self.cfg.get("avatar", "pebble"), self.shown_state,
                   time.time() - self.state_since, self.top_session(), n, self.confetti, self.zs)
        return False

    def paint(self, cr, avatar, st, age, top, n, confetti=(), zs=(), bubble=True):
        """Draws one frame of a buddy on the 200x180 canvas: shared by the desktop buddy and
        the previews in the panel. top is the session the bubble talks about (or None)."""
        t = time.time()
        cx, base = 100, 155
        dx, dy, sy = 0.0, 0.0, 1.0

        if st == IDLE:
            sy = 1 + 0.025 * math.sin(t * 1.6)
        elif st == WORKING:
            dy = -3 * abs(math.sin(t * 7))
        elif st == DONE:
            if age < 1.3:
                dy = -28 * abs(math.sin(math.pi * age / 0.65))
            else:
                sy = 1 + 0.02 * math.sin(t * 2)
        elif st == NEEDS:
            dy = -8 * abs(math.sin(t * 5))
        elif st == ERROR:
            if age < 0.7:
                dx = 4 * math.sin(t * 40)

        # Red glow when it needs you.
        if st == NEEDS:
            a = 0.25 + 0.2 * math.sin(t * 6)
            g = cairo.RadialGradient(cx, base - 45 + dy, 10, cx, base - 45 + dy, 85)
            g.add_color_stop_rgba(0, 1, .2, .2, a)
            g.add_color_stop_rgba(1, 1, .2, .2, 0)
            cr.set_source(g)
            cr.paint()

        # Shadow.
        cr.save()
        shrink = 1 - min(abs(dy) / 60, 0.5)
        cr.translate(cx, base)
        cr.scale(46 * shrink, 6 * shrink)
        cr.arc(0, 0, 1, 0, 2 * math.pi)
        cr.restore()
        cr.set_source_rgba(0, 0, 0, 0.18)
        cr.fill()

        cr.save()
        cr.translate(cx + dx, base - 4 + dy)
        cr.scale(1, sy)
        self.draw_buddy(cr, avatar, st, t, age)
        cr.restore()

        for p in confetti:
            cr.save()
            cr.translate(p["x"], p["y"])
            cr.rotate(p["r"])
            cr.rectangle(-3, -1.5, 6, 3)
            cr.set_source_rgba(*p["c"], min(1, p["life"]))
            cr.fill()
            cr.restore()

        for z in zs:
            cr.set_source_rgba(.45, .5, .6, min(1, z["life"] / 1.2))
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(13)
            cr.move_to(z["x"], z["y"])
            cr.show_text("z")

        # Speech bubble.
        if bubble and top and st in (DONE, NEEDS, ERROR) and not (st == DONE and age < 1.3):
            if st == DONE:
                text, col = f"Done! · {top.project}", (.16, .62, .3)
            elif st == NEEDS:
                text = "Need you!" + (f" · {top.detail}" if top.detail else f" · {top.project}")
                col = (.85, .15, .2)
            else:
                text, col = f"Oops! · {top.detail or top.project}", (.9, .45, .05)
            pulse = 1 + (0.04 * math.sin(t * 6) if st == NEEDS else 0)
            self.draw_bubble(cr, text, col, pulse, y=base - 122 + dy)
        elif bubble and st == WORKING and top:
            self.draw_bubble(cr, f"Working · {top.project}", (.25, .4, .7), 1, alpha=0.75, y=base - 122 + dy)

        # Badge: how many sessions need you.
        if n:
            cr.new_path()
            bx, by = cx + 46, base - 78 + dy
            cr.arc(bx, by, 11, 0, 2 * math.pi)
            cr.set_source_rgb(.9, .12, .2)
            cr.fill_preserve()
            cr.set_source_rgb(1, 1, 1)
            cr.set_line_width(2)
            cr.stroke()
            cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(12)
            label = str(n) if n < 10 else "9+"
            ext = cr.text_extents(label)
            cr.move_to(bx - ext.width / 2 - ext.x_bearing, by + ext.height / 2)
            cr.show_text(label)
        return False

    def draw_buddy(self, cr, avatar, st, t, age):
        """Draws the chosen avatar's body, then the face, belly screen and effects they share.
        Origin is the bottom centre of the body; every body fits in x -48..48, y -88..0."""
        key = avatar
        body, dark, top_light, shine = AVATAR_STYLE.get(key, AVATAR_STYLE["pebble"])

        if key in ("pebble", "tofu"):  # stubby feet
            for fx in (-22, 22):
                cr.save()
                cr.translate(fx, -2)
                cr.scale(13, 6)
                cr.arc(0, 0, 1, 0, 2 * math.pi)
                cr.restore()
                cr.set_source_rgb(*dark)
                cr.fill()
        if key == "pudding":  # plate
            cr.save()
            cr.translate(0, -3)
            cr.scale(56, 8)
            cr.arc(0, 0, 1, 0, 2 * math.pi)
            cr.restore()
            cr.set_source_rgb(.93, .94, .97)
            cr.fill_preserve()
            cr.set_source_rgb(.6, .62, .7)
            cr.set_line_width(2)
            cr.stroke()

        # Waving arm (behind the body edge) when it needs you.
        if st == NEEDS:
            ang = -0.9 + 0.6 * math.sin(t * 10)
            cr.save()
            cr.translate(40, -45)
            cr.rotate(ang)
            cr.scale(8, 20)
            cr.arc(0, -1, 1, 0, 2 * math.pi)
            cr.restore()
            cr.set_source_rgb(*body)
            cr.fill_preserve()
            cr.set_source_rgb(*dark)
            cr.set_line_width(2.5)
            cr.stroke()

        # Body.
        body_path(cr, key, st, t)
        g = cairo.LinearGradient(0, -88, 0, 0)
        g.add_color_stop_rgb(0, *top_light)
        g.add_color_stop_rgb(1, *body)
        cr.set_source(g)
        cr.fill_preserve()
        if key == "pudding":  # caramel on top, dripping down the sides
            cr.save()
            cr.clip_preserve()
            cr.new_path()
            cr.move_to(-60, -95)
            cr.line_to(60, -95)
            cr.line_to(60, -62)
            for i, x in enumerate(range(48, -60, -16)):
                depth = -52 if i % 2 else -60
                cr.curve_to(x - 4, depth, x - 12, depth, x - 16, -62)
            cr.close_path()
            cr.set_source_rgb(.62, .33, .12)
            cr.fill()
            cr.restore()
            body_path(cr, key, st, t)
        cr.set_source_rgb(*dark)
        cr.set_line_width(3)
        cr.stroke()

        # Shine.
        if shine:
            sx, sy_ = shine
            cr.save()
            cr.translate(sx, sy_)
            cr.rotate(-0.5)
            cr.scale(9, 5)
            cr.arc(0, 0, 1, 0, 2 * math.pi)
            cr.restore()
            cr.set_source_rgba(1, 1, 1, 0.55)
            cr.fill()

        # Cheeks.
        for chx in (-28, 28):
            cr.arc(chx, -40, 6, 0, 2 * math.pi)
            cr.set_source_rgba(1, .5, .55, .45)
            cr.fill()

        # Eyes.
        cr.set_source_rgb(.12, .16, .2)
        cr.set_line_width(3)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        blink = (t % 4.2) < 0.13
        for ex in (-15, 15):
            ey = -50
            if st == IDLE:
                cr.move_to(ex - 6, ey)
                cr.curve_to(ex - 3, ey + 4, ex + 3, ey + 4, ex + 6, ey)
                cr.stroke()
            elif st == DONE:
                cr.move_to(ex - 6, ey + 2)
                cr.line_to(ex, ey - 4)
                cr.line_to(ex + 6, ey + 2)
                cr.stroke()
            elif st == ERROR:
                cr.move_to(ex - 5, ey - 5)
                cr.line_to(ex + 5, ey + 5)
                cr.move_to(ex + 5, ey - 5)
                cr.line_to(ex - 5, ey + 5)
                cr.stroke()
            elif blink:
                cr.move_to(ex - 6, ey)
                cr.line_to(ex + 6, ey)
                cr.stroke()
            else:
                look = 2 if st == WORKING else 0
                cr.save()
                cr.translate(ex, ey + look)
                cr.scale(5, 6.5 if st == NEEDS else 5.5)
                cr.arc(0, 0, 1, 0, 2 * math.pi)
                cr.restore()
                cr.fill()
                cr.arc(ex + 1.8, ey + look - 2.2, 1.7, 0, 2 * math.pi)
                cr.set_source_rgb(1, 1, 1)
                cr.fill()
                cr.set_source_rgb(.12, .16, .2)

        # Mouth.
        cr.set_line_width(2.5)
        if st == DONE or st == NEEDS:
            cr.arc(0, -40, 6, 0.15 * math.pi, 0.85 * math.pi)
            cr.stroke()
        elif st == ERROR:
            cr.arc(0, -33, 5, 1.15 * math.pi, 1.85 * math.pi)
            cr.stroke()
        elif st == WORKING:
            cr.move_to(-3, -38)
            cr.line_to(3, -38)
            cr.stroke()
        else:
            cr.arc(0, -38, 2.5, 0, 2 * math.pi)
            cr.stroke()

        # Belly screen with a >_ prompt in the state colour.
        cr.save()
        rx, ry, rw, rh, r = -15, -28, 30, 18, 5
        cr.new_sub_path()
        cr.arc(rx + rw - r, ry + r, r, -math.pi / 2, 0)
        cr.arc(rx + rw - r, ry + rh - r, r, 0, math.pi / 2)
        cr.arc(rx + r, ry + rh - r, r, math.pi / 2, math.pi)
        cr.arc(rx + r, ry + r, r, math.pi, 1.5 * math.pi)
        cr.close_path()
        cr.set_source_rgb(.1, .14, .17)
        cr.fill()
        gr, gg, gb = GLOW[st]
        on = st != WORKING or (t * 3) % 1 < 0.6
        if st == NEEDS:
            on = (t * 4) % 1 < 0.7
        cr.set_source_rgb(gr, gg, gb)
        cr.set_line_width(2)
        cr.move_to(-9, -24)
        cr.line_to(-4, -19)
        cr.line_to(-9, -14)
        cr.stroke()
        if on:
            cr.move_to(-1, -14)
            cr.line_to(8, -14)
            cr.stroke()
        cr.restore()

        # Typing dots while working.
        if st == WORKING:
            for i in range(3):
                a = 0.3 + 0.7 * max(0, math.sin(t * 6 - i * 0.8))
                cr.arc(56 + i * 9, -20, 3, 0, 2 * math.pi)
                cr.set_source_rgba(.25, .55, 1, a)
                cr.fill()

    def draw_bubble(self, cr, text, col, scale=1.0, alpha=1.0, y=35):
        cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(12)
        while len(text) > 4 and cr.text_extents(text).x_advance > W - 30:
            text = text[:-2].rstrip() + "…" if not text.endswith("…") else text[:-2] + "…"
        ext = cr.text_extents(text)
        bw, bh = ext.x_advance + 20, 26
        cr.save()
        cr.translate(W / 2, y)
        cr.scale(scale, scale)
        x, y, r = -bw / 2, -bh / 2, 10
        cr.new_sub_path()
        cr.arc(x + bw - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + bw - r, y + bh - r, r, 0, math.pi / 2)
        cr.line_to(8, y + bh)
        cr.line_to(0, y + bh + 8)
        cr.line_to(-8, y + bh)
        cr.arc(x + r, y + bh - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
        cr.close_path()
        cr.set_source_rgba(*col, alpha)
        cr.fill()
        cr.set_source_rgba(1, 1, 1, alpha)
        cr.move_to(-ext.x_advance / 2, 4.5)
        cr.show_text(text)
        cr.restore()


def make_handler(buddy):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path == "/panel":
                GLib.idle_add(buddy.open_panel)
                self.send_response(204)
                self.end_headers()
                return
            if self.path != "/event":
                self.send_response(404)
                self.end_headers()
                return
            try:
                n = min(int(self.headers.get("Content-Length", 0)), 65536)
                ev = json.loads(self.rfile.read(n) or b"{}")
                if not isinstance(ev, dict):
                    raise ValueError
            except (ValueError, OSError):
                self.send_response(400)
                self.end_headers()
                return
            GLib.idle_add(buddy.handle_event, ev)
            self.send_response(204)
            self.end_headers()

        def do_GET(self):
            self.send_response(200 if self.path == "/health" else 404)
            self.end_headers()

        def log_message(self, *_a):
            pass

    return Handler


def main():
    # Already running (e.g. opened again from the app launcher)? Open its panel instead.
    try:
        import urllib.request
        urllib.request.urlopen(urllib.request.Request(
            f"http://127.0.0.1:{PORT}/panel", data=b"", method="POST"), timeout=1)
        return 0
    except OSError:
        pass
    buddy = Buddy()
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), make_handler(buddy))
    except OSError:
        print(f"Claude Buddy is already running (port {PORT} is in use).", file=sys.stderr)
        return 1
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if buddy.cfg.get("visible", True):
        buddy.show_all()
    else:
        buddy.open_panel()
    try:
        Gtk.main()
    except KeyboardInterrupt:
        pass
    server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
