# Lets the island grow for a moment when the next song starts, for overview.py.
# Drawn on a layer of its own behind the island and without input, so it never gets in the way.
import ctypes
import hashlib
import math
import os
import signal
import subprocess
import sys
from urllib.parse import urlsplit

import cairo
import gi
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, GtkLayerShell, Pango, PangoCairo

SECONDS = 3.0       # how long it stays
MOVE = 0.25         # seconds for growing and shrinking, like the media player
WIDTH, HEIGHT = 300, 94
CLOSED = 140, 24    # hidden behind the closed island
COVER = 44


class NextSong:
    def __init__(self, hypr, allowed):
        self.hypr, self.allowed = hypr, allowed
        self.songs = {}         # player: its last song
        self.waiting = None
        self.shown = False

        win = self.win = Gtk.Window()
        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_namespace(win, "nextsong")
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.TOP)
        GtkLayerShell.set_exclusive_zone(win, -1)
        GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.TOP, True)
        win.set_size_request(WIDTH, HEIGHT)
        win.set_app_paintable(True)
        win.set_visual(win.get_screen().get_rgba_visual())
        win.connect("draw", self.draw)
        win.connect("realize", lambda w: w.input_shape_combine_region(cairo.Region()))
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self.follow()

    # -- which song --

    def follow(self):
        self.playerctl = subprocess.Popen(
            ["playerctl", "-p", "playerctld", "metadata", "--follow", "--format",
             "{{status}}\t{{title}}\t{{artist}}\t{{mpris:artUrl}}\t{{xesam:url}}"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            preexec_fn=lambda: ctypes.CDLL(None).prctl(1, signal.SIGTERM))  # ends together with this process
        self.pending = b""
        GLib.io_add_watch(self.playerctl.stdout.fileno(), GLib.IO_IN | GLib.IO_HUP, self.read)
        return False

    def read(self, *_):
        data = os.read(self.playerctl.stdout.fileno(), 65536)
        if not data:
            self.playerctl.wait()
            GLib.timeout_add_seconds(5, self.follow)
            return False
        *lines, self.pending = (self.pending + data).split(b"\n")
        for line in lines:
            self.update(self.player(), line.decode(errors="replace").split("\t"))
        return True

    def player(self):
        """The app that plays. A video after a song from Spotify is not the next song."""
        try:
            return self.bus.call_sync(
                "org.mpris.MediaPlayer2.playerctld", "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties", "Get",
                GLib.Variant("(ss)", ("com.github.altdesktop.playerctld", "PlayerNames")),
                None, Gio.DBusCallFlags.NONE, 500, None).unpack()[0][0]
        except (GLib.Error, IndexError):
            return None

    def update(self, player, fields):
        if len(fields) != 5 or not fields[1]:
            return
        status, title, artist, art, url = fields
        before, song = self.songs.get(player), (title, artist)
        self.art, self.url = art, url  # often come a bit after the title
        if status == "Playing":
            self.songs[player] = song
            if before and before != song:
                self.title, self.artist = song
                self.source = player
                if self.waiting:
                    GLib.source_remove(self.waiting)
                self.tries = 0
                self.waiting = GLib.timeout_add(300, self.wait)

    def wait(self):
        """Waits up to two seconds for the cover, which waybar's cover.sh downloads."""
        self.cover = None
        name = hashlib.md5((self.art + "\n").encode()).hexdigest()[:12]
        try:
            self.cover = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                "%s/waybar-cover-%s" % (os.environ["XDG_RUNTIME_DIR"], name), COVER * 2, COVER * 2, False)
        except GLib.Error:
            self.tries += 1
            if self.art and self.tries < 6:
                return True
        self.waiting = None
        self.show()
        return False

    # -- showing it --

    def in_view(self, workspace):
        """Whether the window that plays is on this workspace. If that is not clear, it is not."""
        try:
            pid = self.bus.call_sync(
                "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetConnectionUnixProcessID",
                GLib.Variant("(s)", (self.source,)),
                None, Gio.DBusCallFlags.NONE, 500, None).unpack()[0]
            clients = self.hypr("clients")
            windows = []
            while pid > 1 and not windows:  # a player in a terminal belongs to the terminal's window
                windows = [c for c in clients if c["pid"] == pid]
                with open("/proc/%d/stat" % pid) as stat:
                    pid = int(stat.read().rpartition(")")[2].split()[1])
        except (GLib.Error, OSError, TypeError):
            return False
        # a browser has one process for all its windows, the title tells which one it is
        # on a start page with previews it only has the name of the site
        site = ((urlsplit(self.url).hostname or "").split(".")[-2:-1] or [""])[0]
        windows = ([c for c in windows if self.title in c["title"]]
                   or [c for c in windows if site and site in c["title"].lower()] or windows)
        return bool(windows) and all(c["workspace"]["id"] == workspace for c in windows)

    def show(self):
        monitor = next(m for m in self.hypr("monitors") if m["focused"])
        workspace = next(w for w in self.hypr("workspaces") if w["id"] == monitor["activeWorkspace"]["id"])
        player = [l for level in self.hypr("layers")[monitor["name"]]["levels"].values() for l in level
                  if l["namespace"] == "player"]
        if workspace.get("hasfullscreen") or not self.allowed() or not player or player[0]["h"] > CLOSED[1] + 4:
            return
        if self.in_view(workspace["id"]):
            return
        self.end = None
        if self.shown:
            self.begin = GLib.get_monotonic_time() / 1e6 - MOVE  # still open, only the song changes
            self.win.queue_draw()
            return
        self.begin = None
        self.size = 0.0
        self.shown = True
        GtkLayerShell.set_monitor(self.win, Gdk.Display.get_default().get_monitor_at_point(
            monitor["x"] + 5, monitor["y"] + 5))
        self.win.show()
        self.win.add_tick_callback(self.tick)

    def hide(self):
        """Shrinks it early."""
        if self.shown and self.begin and not self.end:
            self.begin = min(self.begin, GLib.get_monotonic_time() / 1e6 - MOVE - SECONDS)

    def tick(self, _, clock):
        now = clock.get_frame_time() / 1e6
        if self.begin is None:
            self.begin = now
        if not self.end and now - self.begin > MOVE + SECONDS:
            self.end = now
        t = 1 - (now - self.end) / MOVE if self.end else (now - self.begin) / MOVE
        t = max(0.0, min(1.0, t))
        if self.end and t == 0:
            self.shown = False
            self.win.hide()
            return False
        if t != self.size:
            self.size = t
            self.win.queue_draw()
        return True

    def text(self, cr, words, y, size, weight, alpha):
        layout = PangoCairo.create_layout(cr)
        font = Pango.FontDescription("Adwaita Sans")
        font.set_absolute_size(size * Pango.SCALE)
        font.set_weight(weight)
        layout.set_font_description(font)
        layout.set_width((WIDTH - COVER - 46) * Pango.SCALE)
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_single_paragraph_mode(True)
        layout.set_text(words, -1)
        cr.move_to(16 + COVER + 14, y)
        cr.set_source_rgba(1, 1, 1, alpha)
        PangoCairo.show_layout(cr, layout)

    def draw(self, _, cr):
        cr.set_operator(cairo.OPERATOR_CLEAR)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        grown = 1 - (1 - self.size) ** 3
        w, h = (a + (b - a) * grown for a, b in zip(CLOSED, (WIDTH, HEIGHT)))
        x, r = (WIDTH - w) / 2, 10 + 10 * grown
        cr.move_to(x, 0)
        cr.line_to(x + w, 0)
        cr.arc(x + w - r, h - r, r, 0, math.pi / 2)
        cr.arc(x + r, h - r, r, math.pi / 2, math.pi)
        cr.close_path()
        cr.set_source_rgb(0, 0, 0)
        cr.fill_preserve()
        cr.clip()

        alpha = max(0.0, (self.size - 0.5) * 2)
        cr.push_group()
        self.text(cr, "Jetzt läuft", 28, 11, Pango.Weight.MEDIUM, 0.6)
        self.text(cr, self.title, 43, 13, Pango.Weight.SEMIBOLD, 1)
        self.text(cr, self.artist, 62, 12, Pango.Weight.MEDIUM, 0.6)
        cr.translate(16, 32)
        cr.new_path()
        for cx, cy, a in ((COVER - 6, 6, -90), (COVER - 6, COVER - 6, 0), (6, COVER - 6, 90), (6, 6, 180)):
            cr.arc(cx, cy, 6, math.radians(a), math.radians(a + 90))
        cr.clip()
        cr.set_source_rgb(0.165, 0.165, 0.173)
        cr.paint()
        if self.cover:
            cr.scale(0.5, 0.5)
            Gdk.cairo_set_source_pixbuf(cr, self.cover, 0, 0)
            cr.paint()
        cr.pop_group_to_source()
        cr.paint_with_alpha(alpha)
        return True
