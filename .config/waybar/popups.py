#!/usr/bin/python3
# The popups below the icons in the bar: Bluetooth, sound and brightness, and the menu of the power button in the middle.
# Runs in the background, the bar and hyprland.lua open them:
# busctl --user call local.Popups /Popups local.Popups Open s bluetooth|sound|brightness|power
# A click next to it or Esc closes it.
# Also shows the keyboard light in the popup of osd.sh when its key is pressed.
import glob
import json
import os
import subprocess
import sys

import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, Gio, GLib, Gtk, GtkLayerShell, Pango

HERE = os.path.dirname(os.path.abspath(__file__))
WIDTH = 250
TOP = 28        # just below the bar
EDGE = 8        # distance to the edge of the screen
NEARBY = 8      # how many new Bluetooth devices are shown at most
KEYBOARD = None  # its driver can load after this script starts, keyboard_light() waits for it
SCREEN = next(iter(glob.glob("/sys/class/backlight/*")), None)

STYLE = b"""
* { font-family: "Adwaita Sans", "Symbols Nerd Font"; font-size: 12px; font-weight: 500; color: #ffffff; text-shadow: none; box-shadow: none; }
window { background: transparent; }
#popup { background: #2a2a2c; border: 1px solid #48484a; border-radius: 8px; padding: 5px; }
.line { background: #48484a; min-height: 1px; margin: 5px 6px; }
.title { color: #98989d; padding: 4px 6px; }
.plain { padding: 4px 6px; }
button { background: none; border: none; border-radius: 5px; padding: 4px 6px; min-height: 0; min-width: 0; outline: none; }
button:hover { background: #0a5fd9; }
button:disabled label { color: #98989d; }
.icon { font-size: 15px; min-width: 24px; }
.power { padding: 14px 0 12px 0; border-radius: 6px; }
.power:hover { background: none; }
.power:focus { background: #4a4a4f; }
.power .icon { font-size: 26px; margin-bottom: 8px; }
scale { padding: 8px 6px; }
scale trough { background: #48484a; border: none; border-radius: 3px; min-height: 6px; outline: none; }
scale highlight { background: #ffffff; border: none; border-radius: 3px; min-height: 6px; }
scale.muted highlight { background: #7c7c80; }
scale slider { background: #ffffff; border: none; border-radius: 7px; min-width: 14px; min-height: 14px; margin: -4px; }
switch { background: #48484a; border: none; border-radius: 9px; min-height: 18px; outline: none; font-size: 1px; color: transparent; }
switch:checked { background: #0a5fd9; }
switch image { color: transparent; }
switch slider { background: #ffffff; border: 2px solid #48484a; border-radius: 9px; min-width: 14px; min-height: 14px; }
switch:checked slider { border-color: #0a5fd9; }
"""


def output(*command):
    return subprocess.run(command, capture_output=True, text=True, env={**os.environ, "LC_ALL": "C.UTF-8"}).stdout


def number(path):
    with open(path) as f:
        return int(f.read())


class Runner:
    """Runs one command after the other. While one is running, only the last one with the same name is kept."""

    def __init__(self):
        self.waiting, self.busy = {}, False

    def run(self, name, *command):
        self.waiting[name] = command
        self.next()

    def next(self):
        if self.waiting and not self.busy:
            self.busy = True
            command = self.waiting.pop(next(iter(self.waiting)))
            Gio.Subprocess.new(command, Gio.SubprocessFlags.NONE).wait_async(None, self.done)

    def done(self, process, result):
        process.wait_finish(result)
        self.busy = False
        self.next()


runner = Runner()


# ---- parts ----

def add(box, widget, *classes):
    for c in classes:
        widget.get_style_context().add_class(c)
    box.pack_start(widget, False, False, 0)
    widget.show_all()
    return widget


def line(box):
    return add(box, Gtk.Box(), "line")


def title(box, text):
    return add(box, Gtk.Label(label=text, xalign=0), "title")


class Row(Gtk.Button):
    """Something to choose, with a note or a check mark on the right."""

    def __init__(self, clicked):
        super().__init__(can_focus=False)
        self.name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.note = Gtk.Label(xalign=1)
        box = Gtk.Box(spacing=10)
        box.pack_start(self.name, True, True, 0)
        box.pack_end(self.note, False, False, 0)
        self.add(box)
        self.connect("clicked", lambda _: clicked())

    def show_as(self, name, note="", enabled=True):
        self.name.set_text(name)
        self.note.set_text(note)
        self.set_sensitive(enabled)


class Slider(Gtk.Box):
    """An icon and a bar from 0 to top. moved gets the new value, pressed is for a click on the icon."""

    def __init__(self, moved, pressed=None, top=100, step=5):
        super().__init__()
        self.icon = Gtk.Label()
        self.icon.get_style_context().add_class("icon")
        if pressed:
            button = Gtk.Button(can_focus=False)
            button.add(self.icon)
            button.connect("clicked", lambda _: pressed())
            self.pack_start(button, False, False, 0)
        else:
            self.icon.get_style_context().add_class("plain")
            self.pack_start(self.icon, False, False, 0)
        self.moved, self.top, self.held, self.quiet, self.value = moved, top, False, False, None
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, top, 1)
        self.scale.set_draw_value(False)
        self.scale.set_can_focus(False)
        self.scale.set_increments(step, step)
        self.scale.connect("value-changed", self.changed)
        self.scale.connect("button-press-event", self.hold, True)
        self.scale.connect("button-release-event", self.hold, False)
        self.pack_start(self.scale, True, True, 0)

    def hold(self, _scale, _event, held):
        self.held = held
        if not held and self.value is not None:
            self.put(self.value)  # onto the step
        return False

    def changed(self, scale):
        value = round(scale.get_value())
        if not self.quiet and value != self.value:
            self.value = value
            self.moved(value)

    def put(self, value):
        self.quiet = True
        self.scale.set_value(value)
        self.quiet = False

    def show_as(self, icon, value, muted=False):
        self.icon.set_text(icon)
        style = self.scale.get_style_context()
        (style.add_class if muted else style.remove_class)("muted")
        if not self.held:
            self.value = value
            self.put(value)


# ---- brightness ----

class Light:
    """The level of the keyboard light. It fades out when nobody types, that is not a new level."""
    level = 0

    @classmethod
    def get(cls):
        cls.level = max(cls.level, number(KEYBOARD + "/brightness"))
        return cls.level

    @classmethod
    def set(cls, level):
        cls.level = level
        runner.run("keyboard", "brightnessctl", "-q", "-d", os.path.basename(KEYBOARD), "set", str(level))


class Brightness:
    def __init__(self, box):
        self.sliders = []
        if SCREEN:
            # the same curve as the keys, -n: never completely dark
            self.sliders.append((add(box, Slider(lambda v: runner.run(
                "screen", "brightnessctl", "-q", "-c", "backlight", "-e4", "-n960", "set", "%d%%" % v))), "\uf522", self.screen))
        if KEYBOARD:
            self.sliders.append((add(box, Slider(Light.set, top=number(KEYBOARD + "/max_brightness"), step=1)), "\uf11c", Light.get))
        self.update()
        self.timer = GLib.timeout_add(500, self.update)

    def screen(self):
        return round((number(SCREEN + "/brightness") / number(SCREEN + "/max_brightness")) ** 0.25 * 100)

    def update(self):
        if not runner.busy:
            for slider, icon, value in self.sliders:
                slider.show_as(icon, value())
        return True

    def close(self):
        GLib.source_remove(self.timer)


# ---- sound ----

class Sound:
    NAMES = {"Speaker": "Lautsprecher", "Headphones": "Kopfhörer"}

    def __init__(self, box):
        self.out = add(box, Slider(lambda v: self.volume("sink", v), lambda: self.mute("sink")))
        self.mic = add(box, Slider(lambda v: self.volume("source", v), lambda: self.mute("source")))
        line(box)
        title(box, "Ausgabe")
        self.list, self.rows, self.waiting = add(box, Gtk.Box(orientation=Gtk.Orientation.VERTICAL)), {}, 0
        self.update()
        # tells when something changes
        self.events = subprocess.Popen(["pactl", "subscribe"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.watch = GLib.io_add_watch(self.events.stdout.fileno(), GLib.IO_IN | GLib.IO_HUP, self.event)

    def volume(self, kind, value):
        runner.run(kind, "pactl", "set-%s-volume" % kind, "@DEFAULT_%s@" % kind.upper(), "%d%%" % value)

    def mute(self, kind):
        runner.run("mute " + kind, "pactl", "set-%s-mute" % kind, "@DEFAULT_%s@" % kind.upper(), "toggle")

    def event(self, fd, _):
        if not os.read(fd, 65536):
            self.watch = 0
            return False
        if not self.waiting:
            self.waiting = GLib.timeout_add(80, self.update)
        return True

    def update(self):
        self.waiting = 0
        try:
            info, sinks, sources = (json.loads(output("pactl", "-f", "json", *what)) for what in (["info"], ["list", "sinks"], ["list", "sources"]))
        except ValueError:  # no sound service
            return False
        for slider, things, default, icons in (
                (self.out, sinks, info["default_sink_name"], ("\ueee8", "\uf027", "\uf028")),
                (self.mic, sources, info["default_source_name"], ("\uf131", "\uf130", "\uf130"))):
            thing = next((t for t in things if t["name"] == default and t["volume"]), None)
            slider.set_visible(thing is not None)
            if thing:
                value = min(100, int(next(iter(thing["volume"].values()))["value_percent"].rstrip("%")))
                off = thing["mute"] or not value
                slider.show_as(icons[0] if off else icons[1] if value < 50 else icons[2], value, off)

        shown = {s["name"]: s for s in sinks if s["name"] == info["default_sink_name"] or self.plugged(s)}
        for name in self.rows.keys() - shown.keys():
            self.rows.pop(name).destroy()
        for name, sink in shown.items():
            if name not in self.rows:
                self.rows[name] = add(self.list, Row(lambda name=name: runner.run("output", "pactl", "set-default-sink", name)))
            self.rows[name].show_as(self.name(sink), "\uf00c" if name == info["default_sink_name"] else "")
        return False

    def plugged(self, sink):
        ports = sink.get("ports") or []
        return not ports or any(p["availability"] != "not available" for p in ports)

    def name(self, sink):
        about = sink.get("properties", {})
        # the built-in ones are all called like the chip, a screen has its name in nick
        name = about.get("node.nick") if about.get("device.bus") == "pci" else about.get("device.description")
        return self.NAMES.get(name, name) or sink["description"]

    def close(self):
        if self.watch:
            GLib.source_remove(self.watch)
        if self.waiting:
            GLib.source_remove(self.waiting)
        self.events.kill()
        self.events.wait()


# ---- Bluetooth ----

ADAPTER, DEVICE, AGENT = "org.bluez.Adapter1", "org.bluez.Device1", "/BluetoothAgent"
PAIRING = """<node><interface name="org.bluez.Agent1"><method name="Release"/><method name="Cancel"/>
<method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
<method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
<method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
<method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
<method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
<method name="RequestAuthorization"><arg type="o" direction="in"/></method>
<method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method></interface></node>"""
FAILED = "fehlgeschlagen"


class Bluetooth:
    """Talks to the Bluetooth service, all the time. Without a window it answers what paired devices ask."""

    def __init__(self):
        self.notes = {}         # device: what is shown next to its name
        self.pairing = None     # the new device that was clicked
        self.question = None    # text, and the call that waits for an answer
        self.page = None        # while the popup is open
        self.waiting = 0
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        self.bluez = Gio.DBusObjectManagerClient.new_sync(
            self.bus, Gio.DBusObjectManagerClientFlags.DO_NOT_AUTO_START, "org.bluez", "/", None, None, None)
        for signal in ("object-added", "object-removed", "interface-added", "interface-removed",
                       "interface-proxy-properties-changed", "notify::name-owner"):
            self.bluez.connect(signal, self.changed)
        self.bus.register_object(AGENT, Gio.DBusNodeInfo.new_for_xml(PAIRING).interfaces[0], self.asked, None, None)
        # again every time the service starts
        Gio.bus_watch_name_on_connection(
            self.bus, "org.bluez", Gio.BusNameWatcherFlags.NONE,
            lambda *_: self.call("/org/bluez", "org.bluez.AgentManager1", "RegisterAgent", GLib.Variant("(os)", (AGENT, "DisplayYesNo")),
                                 lambda e: e or self.call("/org/bluez", "org.bluez.AgentManager1", "RequestDefaultAgent", GLib.Variant("(o)", (AGENT,)))), None)

    def call(self, path, interface, method, args=None, done=None):
        """Calls something without waiting. done gets the error, or None."""
        def finish(bus, result):
            error = None
            try:
                bus.call_finish(result)
            except GLib.Error as e:
                error = e
                print(method, e.message, file=sys.stderr)
            if done:
                done(error)
        self.bus.call("org.bluez", path, interface, method, args, None, Gio.DBusCallFlags.NONE, 60000, None, finish)

    def set(self, path, interface, name, value):
        self.call(path, "org.freedesktop.DBus.Properties", "Set", GLib.Variant("(ssv)", (interface, name, GLib.Variant("b", value))))

    def all(self, interface):
        """Path and properties of everything with that interface."""
        found = {}
        for thing in self.bluez.get_objects():
            proxy = thing.get_interface(interface)
            if proxy:
                found[thing.get_object_path()] = {n: proxy.get_cached_property(n).unpack() for n in proxy.get_cached_property_names() or []}
        return found

    def adapter(self):
        return next(iter(sorted(self.all(ADAPTER).items())), (None, {}))

    def changed(self, *_):
        if self.page and not self.waiting:  # many changes come at once
            self.waiting = GLib.timeout_add(100, self.update)

    def update(self):
        self.waiting = 0
        if self.page:
            self.page.update()
        return False

    def power(self, on):
        path, _ = self.adapter()
        if on:
            subprocess.run(["rfkill", "unblock", "bluetooth"], check=False)
        if path:
            self.set(path, ADAPTER, "Powered", on)

    def search(self, on):
        """Only while the popup is open and nothing connects, it disturbs that and the sound."""
        path, adapter = self.adapter()
        if adapter.get("Powered"):
            self.call(path, ADAPTER, "StartDiscovery" if on else "StopDiscovery")

    def clicked(self, path):
        device = self.all(DEVICE).get(path)
        if not device or self.pairing or self.notes.get(path, FAILED) != FAILED:
            return
        self.search(False)
        if self.page:
            self.page.searching = False  # starts again when this is done
        if not device.get("Paired"):
            self.pairing = path
            self.note(path, "wird gekoppelt …")
            self.call(path, DEVICE, "Pair", done=lambda e: self.paired(path, e))
        elif device.get("Connected"):
            self.note(path, "wird getrennt …")
            self.call(path, DEVICE, "Disconnect", done=lambda e: self.finish(path, e))
        else:
            self.connect(path)

    def paired(self, path, error):
        self.pairing = None
        self.answer(False)
        if error:
            return self.finish(path, error)
        self.set(path, DEVICE, "Trusted", True)  # may connect by itself from now on
        self.connect(path)

    def connect(self, path):
        self.note(path, "wird verbunden …")
        self.call(path, DEVICE, "Connect", done=lambda e: self.finish(path, e))

    def note(self, path, text):
        self.notes[path] = text
        self.changed()

    def finish(self, path, error):
        if error:
            self.note(path, FAILED)
        else:
            self.notes.pop(path, None)
            self.changed()

    def asked(self, _bus, _sender, _path, _interface, method, args, call):
        """Phones want a number confirmed, keyboards want one typed."""
        args = args.unpack()
        path = args[0] if args else None
        if method in ("Release", "Cancel"):
            self.answer(False)
        elif method == "AuthorizeService" and self.all(DEVICE).get(path, {}).get("Paired"):
            pass
        elif path != self.pairing or not self.page:  # nobody clicked on that one
            return call.return_dbus_error("org.bluez.Error.Rejected", "not wanted")
        elif method == "RequestPinCode":
            return call.return_value(GLib.Variant("(s)", ("0000",)))  # what old headphones use
        elif method == "RequestPasskey":
            return call.return_dbus_error("org.bluez.Error.Rejected", "no way to type it")
        elif method == "RequestConfirmation":
            self.question = "Zeigt das Gerät auch %06d an?" % args[1], call
            return self.changed()
        elif method in ("DisplayPasskey", "DisplayPinCode"):
            self.question = "Auf dem Gerät eingeben: " + ("%06d" % args[1] if method == "DisplayPasskey" else args[1]), None
            self.changed()
        call.return_value(None)

    def answer(self, yes):
        if self.question:
            call = self.question[1]
            self.question = None
            if call and yes:
                call.return_value(None)
            elif call:
                call.return_dbus_error("org.bluez.Error.Rejected", "no")
            self.changed()


class Devices:
    """The popup for it."""

    def __init__(self, box):
        self.service = bluetooth
        self.quiet, self.searching = False, False
        self.rows, self.order = {}, []

        top = Gtk.Box()
        self.name = Gtk.Label(xalign=0)
        self.switch = Gtk.Switch(can_focus=False, valign=Gtk.Align.CENTER)
        self.switch.connect("notify::active", self.switched)
        top.pack_start(self.name, True, True, 0)
        top.pack_end(self.switch, False, False, 0)
        add(box, top, "plain")

        # a number to compare or to type
        self.ask = add(box, Gtk.Box(orientation=Gtk.Orientation.VERTICAL))
        line(self.ask)
        self.text = add(self.ask, Gtk.Label(xalign=0, wrap=True), "plain")
        self.answers = add(self.ask, Gtk.Box(homogeneous=True))
        for text, yes in ("Nein", False), ("Ja", True):
            button = Gtk.Button(label=text, can_focus=False)
            button.connect("clicked", lambda _, yes=yes: bluetooth.answer(yes))
            self.answers.pack_start(button, True, True, 0)
        self.answers.show_all()

        self.known = add(box, Gtk.Box(orientation=Gtk.Orientation.VERTICAL))
        line(self.known)
        self.new = add(box, Gtk.Box(orientation=Gtk.Orientation.VERTICAL))
        line(self.new)
        self.title = title(self.new, "")
        for path in [p for p, note in bluetooth.notes.items() if note == FAILED]:
            del bluetooth.notes[path]
        bluetooth.page = self
        self.update()

    def switched(self, *_):
        if not self.quiet:
            bluetooth.power(self.switch.get_active())

    def update(self):
        path, adapter = bluetooth.adapter()
        on = adapter.get("Powered", False)
        self.name.set_text("Bluetooth" if path else "Kein Bluetooth-Adapter")
        self.switch.set_visible(path is not None)
        self.quiet = True
        self.switch.set_active(on)
        self.quiet = False

        busy = bluetooth.pairing or any(n != FAILED for n in bluetooth.notes.values())
        if on and not self.searching and not busy:
            bluetooth.search(True)
        self.searching = on and not busy

        self.ask.set_visible(bluetooth.question is not None)
        if bluetooth.question:
            self.text.set_text(bluetooth.question[0])
            self.answers.set_visible(bluetooth.question[1] is not None)

        devices = bluetooth.all(DEVICE) if on else {}
        known = {p: d for p, d in devices.items() if d.get("Paired")}
        # without a name it is only an address, that helps nobody
        new = [p for p, d in devices.items() if p not in known and d.get("Name") and ("RSSI" in d or p in bluetooth.notes)]
        new = sorted(new, key=lambda p: -devices[p].get("RSSI", -999))[:NEARBY]
        # new ones at the end, so that nothing moves away below the mouse
        self.order = [p for p in self.order if p in new] + [p for p in new if p not in self.order]

        rows = [(self.known, p) for p in sorted(known, key=lambda p: known[p].get("Alias", "").lower())] + [(self.new, p) for p in self.order]
        for key in self.rows.keys() - set(rows):
            self.rows.pop(key).destroy()
        for box, p in rows:
            if (box, p) not in self.rows:
                self.rows[box, p] = add(box, Row(lambda p=p: bluetooth.clicked(p)))
            note = bluetooth.notes.get(p, "")
            check = "\uf00c" if p in known and known[p].get("Connected") else ""
            self.rows[box, p].show_as(devices[p].get("Alias", ""), note or check, note in ("", FAILED))
        self.known.set_visible(bool(known))
        self.new.set_visible(on)
        self.title.set_text("Neue Geräte" if new or not self.searching else "Suche nach Geräten …")

    def close(self):
        bluetooth.page = None
        bluetooth.answer(False)
        if self.searching:
            bluetooth.search(False)


# ---- power button ----

class Power:
    """Nothing is selected at first, so that Enter alone does nothing. The arrow keys or moving the mouse select."""

    def __init__(self, box):
        row = add(box, Gtk.Box(homogeneous=True))
        for icon, text, action in ("\uf186", "Standby", "suspend"), ("\uf021", "Neu starten", "reboot"), ("\uf011", "Ausschalten", "poweroff"):
            inside = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            add(inside, Gtk.Label(label=icon), "icon")
            add(inside, Gtk.Label(label=text))
            button = add(row, Gtk.Button(), "power")
            row.set_child_packing(button, True, True, 0, Gtk.PackType.START)
            button.add(inside)
            inside.show()
            button.connect("clicked", lambda _, action=action: self.run(action))
            button.add_events(Gdk.EventMask.POINTER_MOTION_MASK)
            button.connect("motion-notify-event", lambda b, _: b.is_focus() or b.grab_focus())

    def run(self, action):
        popup.close()
        runner.run("power", "systemctl", action)

    def close(self):
        pass


# ---- popup ----

class Popup:
    PAGES = {"bluetooth": Devices, "sound": Sound, "brightness": Brightness, "power": Power}

    def __init__(self):
        self.win = self.page = self.name = None

    def open(self, name):
        if self.win:
            same = name == self.name
            self.close()
            if same:
                return
        self.name = name
        mouse = json.loads(output("hyprctl", "-j", "cursorpos"))
        monitor = Gdk.Display.get_default().get_monitor_at_point(mouse["x"], mouse["y"])
        area = monitor.get_geometry()

        win = self.win = Gtk.Window()
        win.set_visual(win.get_screen().get_rgba_visual())
        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_namespace(win, "popup")
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_monitor(win, monitor)
        GtkLayerShell.set_exclusive_zone(win, -1)  # over the bar too, for the clicks next to it
        GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.EXCLUSIVE)
        for edge in GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT:
            GtkLayerShell.set_anchor(win, edge, True)

        left = max(EDGE, min(mouse["x"] - area.x - WIDTH // 2, area.width - WIDTH - EDGE))
        if name == "power":
            inside = Gtk.EventBox(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        else:
            inside = Gtk.EventBox(halign=Gtk.Align.START, valign=Gtk.Align.START, margin_top=TOP, margin_start=left)
        inside.connect("button-press-event", lambda *_: True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, name="popup")
        box.set_size_request(330 if name == "power" else WIDTH, -1)
        inside.add(box)
        win.add(inside)
        win.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        win.connect("button-press-event", lambda *_: self.close())
        win.connect("key-press-event", lambda _, e: e.keyval == Gdk.KEY_Escape and self.close())
        inside.show()
        box.show()
        self.page = self.PAGES[name](box)
        win.show()
        win.set_focus(None)

    def close(self):
        self.page.close()
        self.win.destroy()
        self.win = self.page = None
        return True


def keyboard_light(tries=60):
    """The kernel tells when the key for it was pressed, the keyboard itself changes the light."""
    global KEYBOARD
    KEYBOARD = next(iter(glob.glob("/sys/class/leds/*kbd_backlight")), None)
    try:
        file = os.open(KEYBOARD + "/brightness_hw_changed", os.O_RDONLY)
    except (OSError, TypeError):
        if tries:  # not there yet, look again in a second
            GLib.timeout_add_seconds(1, lambda: keyboard_light(tries - 1))
        return

    def read():
        try:
            os.pread(file, 16, 0)
        except OSError:
            pass  # never pressed so far

    def pressed(*_):
        read()
        Light.level = number(KEYBOARD + "/brightness")
        Gio.Subprocess.new([HERE + "/osd/osd.sh", "keyboard"], Gio.SubprocessFlags.NONE).wait_async(None, lambda p, r: p.wait_finish(r))
        return True
    read()
    Light.get()
    GLib.io_add_watch(file, GLib.IO_PRI | GLib.IO_ERR, pressed)


def start(bus, _name):
    global bluetooth, popup
    bluetooth = Bluetooth()
    style = Gtk.CssProvider()
    style.load_from_data(STYLE)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), style, 900)
    popup = Popup()

    def call(_bus, _sender, _path, _interface, _method, args, call):
        name = args.unpack()[0]
        if name in popup.PAGES:
            popup.open(name)
        call.return_value(None)
    xml = '<node><interface name="local.Popups"><method name="Open"><arg type="s" direction="in"/></method></interface></node>'
    bus.register_object("/Popups", Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0], call, None, None)
    keyboard_light()


# only one at a time
Gio.bus_own_name(Gio.BusType.SESSION, "local.Popups", Gio.BusNameOwnerFlags.DO_NOT_QUEUE, None, start, lambda *_: Gtk.main_quit())
Gtk.main()
