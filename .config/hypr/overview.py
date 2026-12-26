#!/usr/bin/python3
# 3D overview of the workspaces in three styles, Tab goes to the next one. Runs in the background so that it opens without a delay,
# Hyprland tells it what to do: hl.dsp.event("overview toggle"), "overview up" or "overview down" for the swipes,
# and "overview player" folds the media player in the island out or in.
# Swiping down outside of the overview folds the island out, swiping up folds it in first.
# Arrows, H and L, scrolling or 3 fingers sideways move. J and K go down and up on the wall, else back and forth.
# A number brings that workspace to the front.
# Going over the edge of the wall or the end of the slabs adds a pane for a new workspace there, a number that is not there adds one at the end.
# D closes all windows of the selected workspace.
# W, SUPER, SUPER + W, Space, Enter or a click opens, Esc goes back.
# After moving with SUPER held down, letting go of it opens too.
import socket
import sys

# only one at a time
lock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
try:
    lock.bind("\0hypr-overview")
except OSError:
    sys.exit()

import ctypes as C
import json
import math
import os
import random
import struct
import subprocess
import zlib
from concurrent.futures import ThreadPoolExecutor

import cairo
import gi
gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, GtkLayerShell, Pango, PangoCairo

sys.dont_write_bytecode = True
import island
from nextsong import NextSong

CARD = 0.56         # height of the front card, as a part of the screen
STYLES = "wall", "slabs", "water"  # in the order of the Tab key
STYLE_FILE = os.path.expanduser("~/.local/state/hypr-overview-style")  # remembers the last one
ROOM = 0.92, 0.87   # wall: how much of the screen it takes up, sideways and upwards
SPACE = 0.10        # between the cards, in card heights
CURVE = 0.055       # how much it bends around you
NEARER = 0.11       # how far the selected card comes towards you
DEEP = 1.7          # water: how far below the surface the cards are
AWAY = 0.42         # wall and slabs: seconds until it has slid away
DETAIL = 0.5, 0.4   # resolution of the water and of the fish, 1 = like the screen, less is faster
# water: when the fish breaks through the surface, bites, explodes and when all of it is over
BREACH, BITE, BOOM, EATEN = 1.85, 2.15, 3.20, 4.35
SWAP = 0.36         # seconds from one style to the next
AHEAD = 7           # how many slabs are visible at most behind the front one
TURN = -36, -17     # how the slabs are turned: sideways and backwards, in degrees
STACK = 0.36, 0.27, -0.75   # from one slab to the next: in screen widths and twice in card heights
FLOAT = 0.13, 0.10  # how far the first window of the front slab floats above it, and every further one
THICK = 0.035       # of a slab
NUMBER = 0.045      # size of the number below a slab, in card heights
NUMBER_THICK = 0.015  # how deep it is
LOOK = 9            # how far the view follows the mouse, in degrees
LIFT = 0.02         # how far the windows float above the other slabs
OPEN, CLOSE = 0.8, 0.42  # seconds
WALL_OPEN, WALL_CLOSE = 0.60, 0.46  # wall: seconds
BAR = 0.70, 0.95    # when the bar on top fades in while a workspace opens, 0 = at the start, 1 = at the end
SWIPE = 12          # how far to scroll on the touchpad for the next card, higher = less sensitive
BACKGROUND = 0.07
FOV = math.radians(36)
NEAR = 0.5 / math.tan(FOV / 2)  # at this distance a card fills the screen


# ---- Hyprland ----

HYPR = "%s/hypr/%s/" % (os.environ["XDG_RUNTIME_DIR"], os.environ["HYPRLAND_INSTANCE_SIGNATURE"])


def request(command):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(HYPR + ".socket.sock")
        s.sendall(command.encode())
        return b"".join(iter(lambda: s.recv(65536), b""))


def hypr(command):
    return json.loads(request("j/" + command))


def sideways(action):
    """What 3 fingers sideways do. The old gesture has to go first, two of the same are not allowed."""
    gesture = 'hl.gesture, { fingers = 3, direction = "horizontal", action = %s }'
    return request("eval pcall(%s); assert(pcall(%s))" % (gesture % '"unset"', gesture % action))


SWITCH = '"workspace"'  # as in hyprland.lua
PAN = '{ update = function(e) hl.dispatch(hl.dsp.event("overview pan " .. e.delta.x)) end }'


def capture(window):
    """Width, height, channels and pixels of a window."""
    png = subprocess.run(["grim", "-l", "0", "-T", window["stableId"], "-"], capture_output=True).stdout
    # uncompressed and unfiltered, unpacking it here is a lot faster than an image loader
    at, data = 8, []
    while at < len(png):
        size, kind = struct.unpack(">I4s", png[at:at + 8])
        if kind == b"IHDR":
            width, height, _, color = struct.unpack(">IIBB", png[at + 8:at + 18])
        elif kind == b"IDAT":
            data.append(png[at + 8:at + 8 + size])
        at += size + 12
    if not data:
        return None  # closed in the meantime
    data = zlib.decompress(b"".join(data))
    channels = 4 if color == 6 else 3
    row = width * channels + 1  # every row starts with the number of its filter
    return width, height, channels, b"".join([data[y * row + 1:(y + 1) * row] for y in range(height)])


def wallpaper_file():
    """Path and time of the wallpaper in hyprpaper.conf."""
    try:
        with open(os.path.expanduser("~/.config/hypr/hyprpaper.conf")) as f:
            path = next(l.split("=", 1)[1].strip() for l in f if l.split("=")[0].strip() == "path")
        path = os.path.expanduser(path)
        return path, os.stat(path).st_mtime_ns
    except (OSError, StopIteration):
        return None


def load_wallpaper(file):
    try:
        return GdkPixbuf.Pixbuf.new_from_file_at_scale(file[0], 2560, -1, True)
    except (TypeError, GLib.Error):
        return None


# ---- OpenGL ----

gl = C.CDLL("libGL.so.1")
for name, args in {
    "glClearColor": [C.c_float] * 4,
    "glUniform1f": [C.c_int, C.c_float],
    "glUniform2f": [C.c_int] + [C.c_float] * 2,
    "glUniform4f": [C.c_int] + [C.c_float] * 4,
    "glTexParameterf": [C.c_uint, C.c_uint, C.c_float],
    "glTexImage2D": [C.c_uint] + [C.c_int] * 5 + [C.c_uint] * 2 + [C.c_char_p],
}.items():
    getattr(gl, name).argtypes = args

VERTEX = """#version 150
uniform mat4 matrix, model;  // from the room to the screen, from the card to the room
uniform vec4 rect;      // centre and size on the card
uniform float margin, z;
uniform vec2 flex;      // how the card is bent: curve, twist
out vec2 spot;          // from the centre of the rect
out vec3 place;
const int COLUMNS = 32;
void main() {
    vec2 corner = vec2(float(gl_VertexID >> 1) / float(COLUMNS), gl_VertexID & 1) - 0.5;
    spot = corner * (rect.zw + 2.0 * margin);
    vec2 at = rect.xy + spot;
    place = (model * vec4(at, z + flex.x * at.x * at.x + flex.y * at.x * at.y, 1.0)).xyz;
    gl_Position = matrix * vec4(place, 1.0);
}"""

FRAGMENT = """#version 150
uniform sampler2D image, wallpaper;
uniform vec4 rect;
uniform vec2 crop, card;    // visible part of the wallpaper, size of the card
uniform float radius, light, soft, fade, shade;
uniform int mode;           // 0 wallpaper, 1 window, 2 shadow, 3 bottom of the pond, 4 surface of the water, 5 fishing line, 7 fish, 8 explosion, 9 a finished picture, 10 blurred wallpaper, 11 plus, 12 number
uniform float time, wet;    // wet: 1 = below the surface
uniform float size;         // height of the screen in pixels
uniform vec4 ripples[10];   // where, age, strength
uniform vec4 fish;          // where it is: x and y from the middle of the screen, height above the water, size
uniform float middle;       // of the screen, from the left
uniform mat3 stance;        // which way it looks
uniform vec2 curl;          // how its body bends to follow the head
uniform vec4 mood;          // how far the jaws are open, how much it is swollen, explosion 0 to 1, draw only what is higher than this
uniform vec4 line;          // where the hook is, where the line begins, how much it sags
in vec2 spot;
in vec3 place;
out vec4 color;
vec2 onWallpaper(vec2 p) { return vec2(0.5) + vec2(p.x, -p.y) / card * crop; }
// the slope of the water, all places in screen heights from the bottom left
vec2 slope(vec2 p) {
    vec2 g = vec2(0.0);
    float f = 5.0;
    for (int i = 0; i < 6; i++) {
        float a = float(i) * 2.4 + 0.5;
        vec2 to = vec2(cos(a), sin(a));
        vec2 w = to * cos(dot(p, to) * f + time * sqrt(f) * 0.75 + float(i) * 1.7) * 0.17;
        g += w;
        p += w * 0.12;
        f *= 1.38;
    }
    for (int i = 0; i < 10; i++) {
        if (ripples[i].w == 0.0) continue;
        vec2 v = p - ripples[i].xy;
        float r = max(length(v), 0.001), x = r - ripples[i].z * 0.5;
        g += v / r * cos(x * 42.0) * exp(-x * x * 110.0) * ripples[i].w * exp(-ripples[i].z * 1.5);
    }
    return g;
}
// the net of light on the ground: the borders between moving cells
float cells(vec2 p, float t) {
    vec2 n = floor(p), f = fract(p);
    float a = 9.0, b = 9.0;
    for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) {
        vec2 o = vec2(x, y), h = fract(sin(vec2(dot(n + o, vec2(127.1, 311.7)), dot(n + o, vec2(269.5, 183.3)))) * 43758.5);
        float d = length(o + 0.5 + 0.42 * sin(t + 6.283 * h) - f);
        if (d < a) { b = a; a = d; } else if (d < b) b = d;
    }
    return exp(-7.0 * (b - a));
}
float caustic(vec2 p) {
    p += 0.035 * vec2(sin(p.y * 9.0 + time * 0.7), cos(p.x * 8.0 - time * 0.6));
    float a = cells(p * 6.5, time * 0.8), b = cells(p * 9.5 + 17.0, time * 1.05);
    return a * b * 1.5 + 0.22 * a * a + 0.12 * b * b;
}
float chance(vec2 i) {
    vec3 v = fract(vec3(mod(i, 289.0).xyx) * vec3(0.1031, 0.1030, 0.0973));
    v += dot(v, v.yzx + 33.33);
    return fract((v.x + v.y) * v.z);
}
float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p), o = vec2(1.0, 0.0);
    f = f * f * (3.0 - 2.0 * f);
    return mix(mix(chance(i), chance(i + o), f.x), mix(chance(i + o.yx), chance(i + o.xx), f.x), f.y);
}
float cloud(vec2 p) { return noise(p) * 0.55 + noise(p * 2.1 + 5.0) * 0.28 + noise(p * 4.3 + 9.0) * 0.17; }
vec2 rotated(vec2 p, float a) { float c = cos(a), s = sin(a); return vec2(c * p.x - s * p.y, s * p.x + c * p.y); }
float ellipse(vec2 p, vec2 r) {
    float a = length(p / r), b = length(p / (r * r));
    return a * (a - 1.0) / max(b, 0.0001);
}
float join(float a, float b, float k) { float h = max(k - abs(a - b), 0.0) / k; return min(a, b) - h * h * k * 0.25; }
float egg(vec3 p, vec3 r) {
    float a = length(p / r), b = length(p / (r * r));
    return a * (a - 1.0) / max(b, 0.0001);
}
// one jaw with a row of teeth around its edge, p.y is the distance from the bite
float teeth(vec3 p, vec3 rim, float shift) {
    vec2 t = p.xz - vec2(0.0, rim.z);
    float id = clamp(floor(atan(t.x / rim.x, t.y / rim.y) / 0.25 + 0.5 + shift) - shift, -7.0, 7.0), a = id * 0.25;
    float len = 0.19 * (0.72 + 0.28 * cos(id * 2.4));
    float wide = 0.040 * (1.0 - p.y / len);
    return max(max(length(t - vec2(sin(a), cos(a)) * rim.xy) - max(wide, 0.0), p.y - len), -p.y - 0.012) * 0.7;
}
// the giant fish: distance and what it is: 1 skin, 2 mouth, 3 tooth, 4 eye, 5 fin. It looks along z, y is its back
vec2 monster(vec3 p) {
    float open = mood.x, fat = mood.y;
    float around = length(p - vec3(0.0, 0.0, clamp(p.z, -1.9, 0.45))) - 0.85 - 0.2 * fat;
    if (around > 0.15) return vec2(around, 1.0);    // far away the details do not matter
    float behind = clamp(-p.z, 0.0, 2.0);
    p.xy -= curl * behind * behind;
    p.x += 0.17 * sin(p.z * 3.2 + time * 11.0) * (1.0 - smoothstep(-1.6, -0.3, p.z));
    float side = abs(p.x);
    float body = egg(p - vec3(0.0, -0.02, -0.62), vec3(0.36, 0.44, 0.86) + fat * vec3(0.26, 0.24, 0.10));
    body = join(body, egg(p - vec3(0.0, 0.02, -1.42), vec3(0.07, 0.16, 0.42)), 0.25);
    vec3 u = p - vec3(0.0, 0.0, -0.12), l = u;      // both jaws as if they were closed
    u.yz = rotated(u.yz, open);
    l.yz = rotated(l.yz, -0.85 * open);
    float hollow = egg(p - vec3(0.0, 0.0, 0.10), vec3(0.29, 0.06 + 0.32 * sin(open), 0.44));
    float inU = egg(u - vec3(0.0, -0.04, 0.24), vec3(0.315, 0.27, 0.43)), inL = egg(l - vec3(0.0, 0.04, 0.20), vec3(0.285, 0.21, 0.39));
    float upper = max(max(egg(u - vec3(0.0, -0.02, 0.22), vec3(0.39, 0.37, 0.52)), -u.y), -inU);
    float lower = max(max(egg(l - vec3(0.0, 0.02, 0.18), vec3(0.36, 0.30, 0.47)), l.y), -inL);
    vec3 e = vec3(abs(u.x), u.yz) - vec3(0.275, 0.215, 0.27);
    vec3 b = e - vec3(-0.045, 0.062, 0.010);        // the angry brow
    b.xy = rotated(b.xy, -0.42);
    float skin = join(join(max(body, -hollow), upper, 0.05), lower, 0.05);
    skin = join(skin, egg(b, vec3(0.115, 0.036, 0.105)), 0.06);
    vec2 best = vec2(skin, min(min(inU, inL), hollow) < 0.014 ? 2.0 : 1.0);
    if (p.z > -0.5) {
    float bite = min(teeth(vec3(u.x, -u.y, u.z), vec3(0.345, 0.465, 0.22), 0.0), teeth(l, vec3(0.315, 0.42, 0.18), 0.5));
    if (bite < best.x) best = vec2(bite, 3.0);
    float eye = length(e) - 0.088 * (1.0 + 0.25 * fat);
    if (eye < best.x) best = vec2(eye, 4.0);
    }
    if (p.z > 0.25) return best;
    float saw = 0.09 * abs(fract(p.z * 5.0 + p.y) - 0.5);
    float fin = egg(p - vec3(0.0, 0.42 + 0.2 * fat, -0.62), vec3(0.030, 0.36, 0.52)) + saw;
    fin = min(fin, egg(p - vec3(0.0, 0.02, -1.80), vec3(0.028, 0.46, 0.24)) + saw * 0.6);
    vec3 f = vec3(side, p.yz) - vec3(0.46 + 0.22 * fat, -0.14, -0.42);
    f.xy = rotated(f.xy, 0.5 + 0.35 * sin(time * 9.0));
    f.xz = rotated(f.xz, 0.5);
    fin = min(fin, egg(f, vec3(0.27, 0.026, 0.16)) + saw * 0.4) * 0.8;
    if (fin < best.x) best = vec2(fin, 5.0);
    return best;
}
float glitter(vec2 p) { float a = cells(p * 7.5 + 0.25 * sin(p.yx * 9.0 + time * 0.7), time * 0.8); return a * a * 0.75; }
float stroke(float d, float w) { return clamp(0.5 - (d - w) * size, 0.0, 1.0); }
void main() {
    vec2 here = gl_FragCoord.xy / size;
    if (mode == 3) {
        vec2 g = slope(here), at = here + g * 0.03;
        vec3 c = mix(vec3(0.004, 0.035, 0.055), vec3(0.015, 0.12, 0.15), 0.5 + 0.5 * sin(at.x * 2.1 + 0.6) * cos(at.y * 2.7 - 0.4));
        c *= 1.0 + 0.9 * dot(g, vec2(-0.45, 0.7));
        color = vec4(c + vec3(0.07, 0.19, 0.19) * caustic(at), 1.0) * fade;
        return;
    }
    if (mode == 4) {
        vec2 g = slope(here);
        vec3 n = normalize(vec3(-g * 0.55, 1.0));
        float shine = pow(max(dot(n, normalize(vec3(-0.30, 0.42, 1.55))), 0.0), 260.0);
        vec3 sky = textureLod(wallpaper, vec2(here.x * 0.6, 1.0 - here.y) + g * 0.10, 4.0).rgb;
        float lit = dot(g, vec2(-0.45, 0.7));   // the sides of the waves
        color = vec4(sky * 0.13 + vec3(0.35, 0.6, 0.65) * max(lit, 0.0) * 0.16 + vec3(0.8, 0.92, 0.95) * shine * 0.5,
                     shine * 0.4 + 0.22 * max(-lit, 0.0)) * fade;
        return;
    }
    if (mode == 5) {
        vec2 q = here - line.xy;
        float t = clamp(q.y / max(1.05 - line.y, 0.01), 0.0, 1.0);
        float x = (line.z - line.x) * t + line.w * 4.0 * t * (1.0 - t);
        vec4 c = vec4(vec3(0.82), 1.0) * 0.8 * stroke(abs(q.x - x), 0.0006) * step(0.022, q.y);
        // the hook
        vec2 k = q - vec2(-0.012, -0.004);
        float d = k.y < 0.0 ? abs(length(k) - 0.012) : abs(abs(k.x) - 0.012) + max(k.y - (k.x > 0.0 ? 0.026 : 0.006), 0.0);
        c = mix(c, vec4(vec3(0.72 + 0.25 * sin(k.x * 300.0)), 1.0), stroke(d, 0.0019));
        // the float
        t = 0.085 / max(1.05 - line.y, 0.01);
        vec2 b = q - vec2((line.z - line.x) * t + line.w * 4.0 * t * (1.0 - t), 0.085);
        vec3 paint = b.y > 0.0 ? vec3(0.80, 0.10, 0.08) : vec3(0.92);
        paint *= 0.55 + 0.45 * clamp(1.0 - length(b - vec2(-0.005, 0.006)) / 0.022, 0.0, 1.0) * 1.6;
        c = mix(c, vec4(min(paint, 1.0), 1.0), stroke(length(b * vec2(1.15, 1.0)), 0.016));
        color = c * fade;
        return;
    }
    if (mode == 10) {
        vec2 at = vec2(0.5) + vec2(here.x / (2.0 * middle) - 0.5, 0.5 - here.y) * crop * 0.92;
        vec3 c = vec3(0.0);
        for (int i = 0; i < 24; i++) {
            float k = sqrt((float(i) + 0.5) / 24.0) * 0.075, a = float(i) * 2.39996;
            c += textureLod(wallpaper, at + vec2(cos(a), sin(a)) * k, 4.5).rgb;
        }
        vec2 v = vec2(here.x / (2.0 * middle), here.y) - 0.5;
        float grain = fract(sin(dot(gl_FragCoord.xy, vec2(12.99, 78.23))) * 43758.5) - 0.5;    // against bands in the dark
        color = vec4(c / 24.0 * light * (1.0 - 1.1 * dot(v, v)) + grain / 255.0, 1.0) * fade;
        return;
    }
    if (mode == 9) { color = texture(image, gl_FragCoord.xy / (size * vec2(2.0 * middle, 1.0))); return; }
    if (mode == 7) {
        // looks from above into the pond, height 0 is where the card hangs, 1 screen height is 1.0 there
        vec2 v = here - vec2(middle, 0.5) + slope(here) * 0.05 * (1.0 - smoothstep(-1.8, -0.8, fish.z));
        vec3 from = (vec3(0.0, 0.0, 1.6) - fish.xyz) * stance / fish.w, to = normalize(vec3(v, -1.6)) * stance;
        vec3 m = from - vec3(0.0, 0.0, -0.65);      // nothing to do outside of this ball
        float half_ = dot(m, to), far = half_ * half_ - dot(m, m) + 2.2 + mood.y;
        color = vec4(0.0);
        if (far < 0.0) return;
        far = sqrt(far);
        float t = max(-half_ - far, 0.0), end = -half_ + far, near = 1.0;
        float px = 1.0 / size;
        vec2 hit = vec2(1.0, 0.0);
        for (int i = 0; i < 52 && t < end; i++) {
            hit = monster(from + to * t);
            near = min(near, hit.x / (px * t));
            if (hit.x < 0.0007 * t) break;
            t += hit.x * 0.82;
        }
        if (hit.x > 0.004 * t) return;
        vec3 p = from + to * t, world = stance * p * fish.w + fish.xyz;
        if (world.z < mood.w) return;
        vec2 h = vec2(0.0025, -0.0025);
        vec3 n = normalize(h.xyy * monster(p + h.xyy).x + h.yyx * monster(p + h.yyx).x
                         + h.yxy * monster(p + h.yxy).x + h.xxx * monster(p + h.xxx).x);
        vec3 paint;
        float wetness = 0.55;
        if (hit.y < 1.5) {          // scales
            vec2 s = vec2(atan(p.x, p.y) * 7.0, p.z * 17.0);
            float row = floor(s.y), k = length(vec2(fract(s.x + 0.5 * mod(row, 2.0)) - 0.5, fract(s.y) * 0.85));
            if (k > 0.58) k = 0.3;
            paint = mix(vec3(0.52, 0.55, 0.40), vec3(0.05, 0.16, 0.14), smoothstep(-0.30, 0.12, p.y));
            paint *= mix(1.25, 0.50, smoothstep(0.25, 0.58, k)) * (0.45 + 1.1 * cloud(vec2(p.z * 5.0, p.y * 6.0 + abs(p.x) * 4.0)));
            float gill = abs(fract((p.z + 0.12 * p.y * p.y) * 9.0) - 0.5);
            if (p.z > -0.62 && p.z < -0.30 && abs(p.y) < 0.20) paint = mix(vec3(0.25, 0.02, 0.02), paint, smoothstep(0.03, 0.12, gill));
        } else if (hit.y < 2.5) {   // mouth, black down the throat
            paint = vec3(0.60, 0.09, 0.10) * smoothstep(-0.38, 0.22, p.z) * (0.75 + 0.25 * sin(p.z * 70.0));
            wetness = 0.9;
        } else if (hit.y < 3.5) {
            paint = vec3(0.95, 0.90, 0.74);
        } else if (hit.y < 4.5) {
            vec3 u = p - vec3(0.0, 0.0, -0.12);
            u.yz = rotated(u.yz, mood.x);
            vec3 e = normalize(vec3(abs(u.x), u.yz) - vec3(0.275, 0.215, 0.27));
            float k = acos(clamp(dot(e, normalize(vec3(0.42, 0.10, 0.90))), -1.0, 1.0));
            paint = mix(vec3(1.0, 0.80, 0.10), vec3(0.90, 0.15, 0.02), smoothstep(0.15, 0.75, k));
            paint = mix(vec3(0.0), paint, smoothstep(0.20, 0.24, k));
            paint = mix(paint, vec3(0.25, 0.02, 0.02), smoothstep(0.80, 0.95, k));
            wetness = 1.6;
        } else {
            paint = mix(vec3(0.34, 0.06, 0.05), vec3(0.08, 0.10, 0.08), abs(fract(p.z * 5.0 + p.y) - 0.5) * 2.0);
        }
        paint = mix(paint, vec3(1.0, 0.13, 0.04), hit.y < 1.5 || hit.y > 4.5 ? mood.y * (0.5 + 0.25 * sin(time * 38.0)) : 0.0);
        n = normalize(stance * n);
        vec3 eye = normalize(stance * -to), sun = normalize(vec3(-0.45, 0.65, 0.75));
        float light_ = max(dot(n, sun), 0.0);
        // how much of the way to the light is free
        float free = clamp(0.35 + monster(p + (sun * stance) * 0.10).x * 6.5, 0.25, 1.0);
        vec3 c3 = paint * (vec3(0.10, 0.15, 0.17) + vec3(1.05, 1.0, 0.9) * light_ * free + vec3(0.03, 0.14, 0.16) * max(-n.y, 0.0));
        c3 += vec3(0.8, 0.95, 1.0) * wetness * (pow(max(dot(reflect(-sun, n), eye), 0.0), 40.0) * free * 0.8
              + 0.16 * pow(1.0 - max(dot(n, eye), 0.0), 3.0));
        // below the surface it gets lost in the dark
        float deep = max(-0.25 - world.z, 0.0);
        c3 += vec3(0.05, 0.13, 0.13) * caustic(here + world.xy * 0.2) * smoothstep(0.0, 0.5, deep) * exp(-deep * 0.5);
        c3 = mix(vec3(0.003, 0.030, 0.045), c3, exp(-deep * 0.20));
        if (hit.y > 3.5 && hit.y < 4.5) c3 += paint * smoothstep(0.0, 1.5, deep) * 1.3;     // the eyes glow in the deep
        color = vec4(min(c3, vec3(1.0)), 1.0) * fade;
        return;
    }
    if (mode == 8) {
        float b = mood.z, t = b * 1.15;
        vec2 v = here - vec2(middle, 0.5) - fish.xy;
        float r = length(v), wide = 0.85 * (1.0 - exp(-b * 8.0));
        float n = cloud(v * 5.0 / (0.35 + b) + vec2(3.0, -time * 0.6));
        // the ball of fire turns into smoke
        float dense = (1.0 - smoothstep(wide * 0.35, wide, r + (n - 0.5) * 0.55 * wide * 1.6)) * (1.0 - smoothstep(0.22, 0.75, b));
        float hot = clamp(dense * 1.5 - b * 3.4 + n * 0.7, 0.0, 1.6);
        vec3 fire = mix(vec3(0.05, 0.055, 0.06) * (0.5 + n), vec3(0.85, 0.20, 0.02), smoothstep(0.0, 0.35, hot));
        fire = mix(fire, vec3(1.0, 0.62, 0.12), smoothstep(0.30, 0.75, hot));
        fire = mix(fire, vec3(1.0, 0.95, 0.75), smoothstep(0.80, 1.35, hot));
        vec4 c = vec4(min(fire, vec3(1.0)) * dense, dense);
        // pieces of the fish, teeth, bones and drops
        for (int i = 0; i < 64; i++) {
            float k = float(i);
            vec4 h = fract(sin(k * vec4(12.99, 78.23, 37.72, 93.11) + 4.0) * 43758.5);
            float a = h.x * 6.283, fast = 0.35 + 2.3 * h.y;
            vec2 at = vec2(cos(a), sin(a) + 0.35) * fast * (1.0 - exp(-t * 2.6)) / 2.6 * 1.7 - vec2(0.0, 0.75 * t * t);
            if (length(v - at) > 0.20) continue;    // not near this one
            vec2 q = rotated(v - at, h.z * 6.0 + t * (h.w - 0.5) * 22.0);
            float big = (0.016 + 0.038 * h.w * h.w) * (1.0 + 2.2 * t * h.y), d;     // some fly towards you
            if (length(v - at) > big * 2.0 + 0.02) continue;
            vec3 paint;
            if (i < 30) {           // skin and meat
                d = ellipse(q, vec2(big * 1.35, big * (0.6 + 0.4 * h.z))) + 0.030 * (cloud(q * 55.0 + k) - 0.5);
                paint = mix(vec3(0.07, 0.20, 0.17), vec3(0.72, 0.30, 0.26), step(0.25 * big, q.y + 0.5 * big * (cloud(q * 40.0 + k) - 0.5)));
                paint *= 0.75 + 0.5 * cloud(q * 90.0);
            } else if (i < 42) {    // teeth
                d = max(abs(q.x) - big * 0.45 * (0.5 - q.y / (big * 2.2)), abs(q.y) - big * 1.1);
                paint = vec3(0.93, 0.89, 0.74);
            } else if (i < 47) {    // bones
                q.x = abs(q.x);
                d = min(max(abs(q.y) - 0.0045, q.x - big), min(length(q - vec2(big, 0.006)), length(q - vec2(big, -0.006))) - 0.0075);
                paint = vec3(0.88, 0.86, 0.78);
            } else {                // drops of water
                d = length(q) - 0.0035 - 0.006 * h.w;
                paint = vec3(0.55, 0.80, 0.84);
            }
            float in_ = clamp(0.5 - d * size, 0.0, 1.0) * (1.0 - smoothstep(0.62, 0.95, b));
            c = mix(c, vec4(paint, 1.0), in_);
        }
        float flash = 0.75 * exp(-b * 26.0 - r * r * 5.0);
        color = min(c + vec4(1.0, 0.93, 0.78, 0.8) * flash, vec4(1.0)) * fade;
        return;
    }
    vec2 pos = spot;
    if (wet > 0.0) pos += slope(here) * 0.045 * wet;    // the water bends the light
    if (mode == 11) {
        vec2 a = abs(pos);
        a = a.x > a.y ? a : a.yx;
        float d = length(vec2(max(a.x - rect.z * 0.30, 0.0), a.y)) - 0.0085;    // round ends
        float in_ = clamp(0.5 - d / max(fwidth(d), 1e-6), 0.0, 1.0), dark = 0.35 * (1.0 - smoothstep(-0.01, 0.05, d));
        color = vec4(vec3(in_), max(in_, dark)) * light * fade;
        return;
    }
    if (mode == 12) {
        float in_ = texture(image, vec2(0.5) + vec2(pos.x, -pos.y) / rect.zw).a;
        color = vec4(vec3(light), 1.0) * in_ * fade;
        return;
    }
    vec2 q = abs(pos) - rect.zw * 0.5 + radius;
    float edge = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - radius;
    if (mode == 2) {
        float s = 1.0 - smoothstep(-soft, soft, edge);
        color = vec4(0.0, 0.0, 0.0, s * light * fade);
        return;
    }
    float cover = clamp(0.5 - edge / max(fwidth(edge), 1e-6), 0.0, 1.0);
    vec3 c;
    if (mode == 0) {
        c = texture(wallpaper, onWallpaper(pos)).rgb;
    } else {
        vec4 w = texture(image, vec2(0.5) + vec2(pos.x, -pos.y) / rect.zw);
        c = mix(textureLod(wallpaper, onWallpaper(rect.xy + pos), 2.5).rgb, w.rgb, w.a);
    }
    // surfaces that turn away get darker, that makes the bend visible
    vec3 side = cross(dFdx(place), dFdy(place));
    float facing = abs(side.z) / max(length(side), 1e-12);
    c *= light * mix(1.0, 0.55 + 0.45 * facing, shade);
    if (wet > 0.0)
        c = mix(c, vec3(0.01, 0.10, 0.13), 0.42 * wet) + vec3(0.07, 0.16, 0.16) * glitter(here) * wet;
    color = vec4(c, 1.0) * cover * fade;
}"""


def program():
    p = gl.glCreateProgram()
    for kind, source in ((0x8B31, VERTEX), (0x8B30, FRAGMENT)):
        s = gl.glCreateShader(kind)
        gl.glShaderSource(s, 1, C.byref(C.c_char_p(source.encode())), None)
        gl.glCompileShader(s)
        gl.glAttachShader(p, s)
    gl.glLinkProgram(p)
    ok = C.c_int()
    gl.glGetProgramiv(p, 0x8B82, C.byref(ok))
    if not ok.value:
        log = C.create_string_buffer(4096)
        gl.glGetProgramInfoLog(p, 4096, None, log)
        sys.exit("overview: " + log.value.decode())
    return p


def texture(width, height, channels, pixels, align=1):
    t = C.c_uint()
    gl.glGenTextures(1, C.byref(t))
    gl.glBindTexture(0x0DE1, t)
    gl.glPixelStorei(0x0CF5, align)
    gl.glTexImage2D(0x0DE1, 0, 0x8058, width, height, 0, 0x1908 if channels == 4 else 0x1907, 0x1401, pixels)
    gl.glGenerateMipmap(0x0DE1)
    gl.glTexParameteri(0x0DE1, 0x2801, 0x2703)  # trilinear
    gl.glTexParameteri(0x0DE1, 0x2802, 0x812F)  # clamp to the edge
    gl.glTexParameteri(0x0DE1, 0x2803, 0x812F)
    gl.glTexParameterf(0x0DE1, 0x84FE, 8.0)     # sharp at an angle
    return t


def written(words):
    """A picture of the words in white and its size, 1 = the size of the font."""
    font = Pango.FontDescription("Adwaita Sans")
    font.set_absolute_size(96 * Pango.SCALE)
    font.set_weight(Pango.Weight.MEDIUM)
    layout = PangoCairo.create_layout(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)))
    layout.set_font_description(font)
    layout.set_text(words, -1)
    width, height = (n + 16 for n in layout.get_pixel_size())  # with an empty edge
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 1, 1)
    cr.move_to(8, 8)
    PangoCairo.show_layout(cr, layout)
    surface.flush()
    return texture(width, height, 4, bytes(surface.get_data())), width / 96, height / 96


def mix(a, b, t):
    return a + (b - a) * t


def times(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def rotation(pitch, yaw, roll):
    (a, b), (c, d), (e, f) = ((math.cos(v), math.sin(v)) for v in (pitch, yaw, roll))
    return times(times([[e, -f, 0], [f, e, 0], [0, 0, 1]], [[c, 0, d], [0, 1, 0], [-d, 0, c]]),
                 [[1, 0, 0], [0, a, -b], [0, b, a]])


# ---- Overview ----

class Overview:
    def __init__(self):
        self.visible = False
        self.closing = False
        self.small = {}         # where water and fish are drawn first
        self.stirred = 0
        self.wet = 0.0          # of the card that is being drawn
        self.again = False      # open again as soon as it is closed
        self.quads = []
        self.textures = {}
        self.numbers = {}       # pictures of them
        self.wall = self.wall_file = None
        self.pool = ThreadPoolExecutor(8)

        win = self.win = Gtk.Window()
        win.set_visual(win.get_screen().get_rgba_visual() or win.get_visual())  # can be transparent, for the bar
        win.set_app_paintable(True)
        GtkLayerShell.init_for_window(win)
        GtkLayerShell.set_namespace(win, "overview")
        GtkLayerShell.set_layer(win, GtkLayerShell.Layer.OVERLAY)
        GtkLayerShell.set_keyboard_mode(win, GtkLayerShell.KeyboardMode.EXCLUSIVE)
        GtkLayerShell.set_exclusive_zone(win, -1)
        for e in (GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.BOTTOM, GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.RIGHT):
            GtkLayerShell.set_anchor(win, e, True)

        self.area = Gtk.GLArea()
        self.area.set_has_alpha(True)
        self.area.set_auto_render(False)
        self.area.connect("realize", self.realize)
        self.area.connect("render", self.render)
        win.add(self.area)
        win.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK)
        win.connect("key-press-event", self.key)
        win.connect("button-press-event", self.click)
        win.connect("scroll-event", self.scroll)
        win.connect("motion-notify-event", self.motion)
        self.area.show()
        self.area.realize()  # prepares OpenGL and the wallpaper, nothing is visible yet

        self.events = socket.socket(socket.AF_UNIX)
        self.events.connect(HYPR + ".socket2.sock")
        self.pending = b""
        self.next_song = NextSong(hypr, lambda: not self.visible)
        request("eval overviewOpen = false")
        sideways(SWITCH)  # in case the last run ended while it was open
        GLib.io_add_watch(self.events.fileno(), GLib.IO_IN | GLib.IO_HUP, self.on_event)

    def show(self):
        if self.visible:
            if self.closing:
                self.again = True
            return
        request("eval overviewStill:set_enabled(true)")
        request("eval overviewOpen = true")  # SUPER + H/J/K/L move in here now
        monitors = {m["id"]: m for m in hypr("monitors")}
        self.monitor = next(m for m in monitors.values() if m["focused"])
        self.rounding = hypr("getoption decoration:rounding").get("int", 0)
        clients = [c for c in hypr("clients") if c["mapped"] and not c["hidden"]]

        self.cards = []
        for ws in sorted((w for w in hypr("workspaces") if not w["name"].startswith("special")),
                         key=lambda w: (w["id"] < 0, abs(w["id"]))):
            m = monitors.get(ws["monitorID"])
            if not m:
                continue
            width, height = m["width"] / m["scale"], m["height"] / m["scale"]
            if m["transform"] % 2:
                width, height = height, width
            windows = [c for c in clients if c["workspace"].get("id") == ws["id"]]
            # what lies on top is drawn last
            windows.sort(key=lambda c: (c["fullscreen"] > 0, c["floating"], -c["focusHistoryID"]))
            self.cards.append({"id": ws["id"], "name": ws["name"], "monitor": m, "windows": windows,
                               "h": height, "aspect": width / height})

        active = self.monitor["activeWorkspace"]["id"]
        self.home = next((i for i, c in enumerate(self.cards) if c["id"] == active), 0)
        self.target = self.home
        self.pos = float(self.home)
        self.speed = 0.0
        try:
            with open(STYLE_FILE) as f:
                self.style = f.read().strip()
        except OSError:
            self.style = ""
        if self.style not in STYLES:
            self.style = STYLES[0]
        # water: how far every card is out of it, the ripples, the hook and the card on it
        self.haul = {self.home: (1.0, 0.0)}
        self.gone = None        # the card that is being deleted
        self.fresh = None       # wall and slabs: how much of the pane for a new workspace is there, if it stays, and its place
        self.rise = {}          # wall: how far every card has come forward, and its speed
        self.expected = None    # the workspace that Hyprland goes to because of that
        self.ripples = [[0.8, 0.5, 0.0, 1.2]]  # opening lands on the water
        self.hook, self.hook_speed, self.hooked = None, (0.0, 0.0), self.home
        self.swing = 0.0, 0.0   # angle and speed of the card on the hook
        self.places = {}        # centre and upper edge of the cards on the screen
        self.water = 0.0        # time
        self.drip = 0.0
        self.lifts = {}         # of the windows above the water: height and speed
        self.shown = 1.0
        self.swap = None        # when the change to the next style began
        self.aim = self.look = (0.0, 0.0)  # where the mouse is and where the view is, -1 to 1
        self.open = 0.0         # 0 = the card fills the screen, 1 = overview
        self.start = None       # time and value at the start of the opening or closing
        self.closing = self.again = False
        self.bar = 0.0          # how much of the real bar can be seen already
        self.last = None
        self.stepped = False    # with SUPER held down, then letting go of it opens
        self.scrolled = 0.0
        self.tooth = None       # time of the last turn of the mouse wheel
        self.quads = []

        self.area.make_current()
        if wallpaper_file() != self.wall_file:
            self.load_wall()
        # only the current workspace has to be ready for the first frame,
        # the others show their last picture until the new one is there
        self.forget(self.textures.keys() - {c["address"] for c in clients})
        now = self.cards[self.home]["windows"]
        for c, image in zip(now, self.pool.map(capture, now)):
            self.update(c, image)
        for i, card in enumerate(self.cards):
            for c in card["windows"] if i != self.home else ():
                self.pool.submit(capture, c).add_done_callback(
                    lambda job, c=c: GLib.idle_add(self.update, c, job.result()))

        self.visible = True
        GtkLayerShell.set_monitor(self.win, Gdk.Display.get_default().get_monitor_at_point(
            self.monitor["x"] + 5, self.monitor["y"] + 5))
        self.win.show()
        sideways(PAN)
        self.panned = 0  # time of the last movement
        self.area.add_tick_callback(self.tick)

    def update(self, window, image):
        if image:
            self.area.make_current()
            self.forget({window["address"]} & self.textures.keys())
            self.textures[window["address"]] = texture(*image)
            self.area.queue_render()

    def forget(self, addresses):
        for a in addresses:
            gl.glDeleteTextures(1, C.byref(self.textures.pop(a)))

    def hide(self):
        self.visible = False
        request("eval overviewOpen = false; overviewStill:set_enabled(false)")  # fades into the real windows
        self.win.hide()
        sideways(SWITCH)
        if self.again:
            self.show()

    # -- input --

    def on_event(self, *_):
        data = self.events.recv(4096)
        if not data:
            Gtk.main_quit()  # Hyprland is gone
            return False
        *lines, self.pending = (self.pending + data).split(b"\n")
        for line in lines:
            if line == b"custom>>overview up":
                if self.visible or not self.fold(False):
                    self.show()
            elif line == b"custom>>overview down":
                self.again = False
                if not self.visible:
                    self.fold(True)
                else:
                    self.close(self.target)  # swiping down opens the card in front
            elif line.startswith(b"custom>>overview pan ") and self.visible:
                now = GLib.get_monotonic_time()
                if now - self.panned > 150000:
                    self.scrolled = 0.0  # a new swipe
                self.panned = now
                self.advance(-float(line[21:]) / 10 / SWIPE)  # scrolling counts in steps of 10
            elif line == b"custom>>overview player":
                if not self.visible and not self.fold(False):
                    self.fold(True)
            elif line == b"custom>>overview toggle":
                if self.visible and not self.closing:
                    self.close(self.target)
                else:
                    self.show()
            elif line in (b"custom>>overview left", b"custom>>overview right", b"custom>>overview row down", b"custom>>overview row up"):
                if self.visible:
                    self.step(line.split()[-1].decode())
                    self.stepped = True
            elif line == b"custom>>overview released":
                if self.visible and self.stepped:
                    self.close(self.target)
            elif line == b"custom>>overview super":
                if self.visible:
                    self.close(self.target)
            elif line.startswith(b"destroyworkspacev2>>") and self.visible:
                for card in self.cards:
                    if card["id"] == int(line[20:].split(b",")[0]):
                        card["dead"] = True
            elif line.startswith(b"changeworkspaceid>>") and self.visible:
                old, new = map(int, line[19:].split(b","))
                for card in self.cards:
                    if card["id"] == old and not card.get("dead"):
                        card["id"] = new
                        break
            elif line.startswith(b"workspacev2>>") and self.visible and not self.closing:
                # switching with SUPER + number works in here too
                ws = int(line[13:].split(b",")[0])
                if ws == self.expected:
                    self.expected = None
                    continue
                card = next((i for i, c in enumerate(self.cards) if c["id"] == ws), None)
                if card is None:
                    self.hide()  # a new empty workspace
                else:
                    self.close(self.nearest(card), switch=False)
        return True

    def fold(self, out):
        self.next_song.hide()
        # with SUPER held down the click would drag a window instead
        request("eval dragWindow:set_enabled(false)")
        try:
            return island.toggle(hypr, out)
        except (OSError, StopIteration) as error:
            print("island:", repr(error), file=sys.stderr)
            return False
        finally:
            request("eval dragWindow:set_enabled(true)")

    def key(self, _, event):
        key = Gdk.keyval_name(event.keyval)
        if key in ("Left", "Right", "Up", "Down", "d", "D") and event.state & Gdk.ModifierType.MOD4_MASK:
            self.stepped = True
        if key == "Escape":
            self.close()
        elif key in ("Return", "KP_Enter", "space", "w", "W"):
            self.close(self.target)
        elif key in ("Left", "h", "H"):
            self.move(-1)
        elif key in ("Right", "l", "L"):
            self.move(1)
        elif key in ("Up", "Down") and self.style == "wall":
            self.step(key.lower())
        elif key in ("j", "J", "k", "K"):
            self.step("down" if key in "jJ" else "up")
        elif key in ("d", "D"):
            self.delete()
        elif key and key.removeprefix("KP_").isdigit():
            self.select(int(key.removeprefix("KP_")) or 10)  # 0 is 10, as with SUPER
        elif key == "Tab" and not self.closing and not self.gone and self.swap is None:
            self.drop()
            self.swap = GLib.get_monotonic_time() / 1e6
            self.swapped = False
        return True

    def go(self, i, front=False):
        """Wall and slabs: selects a card, or the pane for a new workspace (None) at the end or the front. That one disappears when it is left."""
        if self.closing or self.gone:
            return
        if i is None:
            if self.fresh and (self.fresh[2] == 0) != front:
                self.drop()  # it was on the other side
            if not self.fresh:
                now = self.cards[self.home]
                i = 0 if front else len(self.cards)
                self.cards.insert(i, {"id": None, "name": "", "monitor": self.monitor, "windows": [], "h": now["h"], "aspect": now["aspect"]})
                self.fresh = [0.0, True, i]
                if front:
                    self.home += 1
                    self.pos += 1
                    self.rise = {k + 1: v for k, v in self.rise.items()}
            i = self.fresh[2]
        if self.fresh:
            self.fresh[1] = i == self.fresh[2]
        self.target = i
        if self.style == "wall":
            self.pos, self.speed = float(i), 0.0

    def beside(self):
        """The card next to the pane for a new workspace."""
        return 1 if self.fresh[2] == 0 else self.fresh[2] - 1

    def drop(self):
        """Takes the pane for a new workspace away at once."""
        if self.fresh:
            i, self.target = self.fresh[2], self.target % len(self.cards)
            jump = self.style == "wall" or self.target == i
            if self.target == i:
                self.target = self.beside()
            self.cards.pop(i)
            self.home -= self.home > i
            self.target -= self.target > i
            self.rise = {k - (k > i): v for k, v in self.rise.items() if k != i}
            self.pos = float(self.target) if jump else min(self.pos - (i == 0), len(self.cards) - 1.0)
            self.fresh = None

    def grow(self, step):
        """The pane for a new workspace comes or goes. True while it moves."""
        amount, stays, _ = self.fresh
        self.fresh[0] = amount = max(0.0, min(1.0, amount + (step if stays else -step) / 0.32))
        if amount == 0 and not stays:
            self.drop()
            return True
        return amount < 1

    def step(self, where):
        """Up and down go from row to row on the wall, in the other styles there is only back and forth."""
        if self.style == "wall" and where in ("up", "down"):
            self.upwards(1 if where == "up" else -1)
        else:
            self.move(1 if where in ("right", "up") else -1)

    def upwards(self, way):
        """On the wall: to the nearest card in the row above (1) or below (-1)."""
        if self.style != "wall" or self.closing or self.gone:
            return
        places, _ = self.grid(len(self.cards))
        x, y = places[self.target % len(self.cards)]
        there = [(abs(b - y), abs(a - x), i) for i, (a, b) in enumerate(places) if (b - y) * way > 0.1]
        self.go(min(there)[2] if there else None, front=way > 0)

    def select(self, number):
        """Brings the workspace with this number to the front without opening it."""
        card = next((i for i, c in enumerate(self.cards) if c["id"] == number), None)
        if self.style != "water":
            self.go(card)
        elif card is not None and not self.closing and not self.gone:
            self.target = self.nearest(card)

    def delete(self):
        """Closes all windows of the selected workspace. It slides away, or a fish comes and eats it."""
        if self.closing or self.gone or self.swap is not None:
            return
        if self.fresh and self.fresh[1]:
            return self.go(self.beside())  # only the pane for a new one, nothing to close
        self.drop()
        i, n = self.target % len(self.cards), len(self.cards)
        card = self.cards[i]
        if self.style == "water" and self.hooked != i:
            return  # not on the hook yet
        windows = [c for c in hypr("clients") if c["workspace"].get("id") == card["id"]]
        self.gone = {"card": i, "time": 0.0, "gap": 0.0, "back": False, "asked": 0.0, "left": None, "open": False}
        if i == self.home:
            # Hyprland keeps the workspace in use, so go to the next one on this screen first
            others = [(i + step) % n for step in range(1, n)]
            if self.style == "slabs":  # the one that is in front afterwards
                others = [*range(i + 1, n), *reversed(range(i))]
            other = next((k for k in others if self.cards[k]["monitor"]["id"] == card["monitor"]["id"]), None)
            if other is not None:
                self.home, self.expected = other, self.cards[other]["id"]
                request("dispatch hl.dsp.focus({ workspace = %d })" % self.expected)
        for c in windows:
            request('dispatch hl.dsp.window.close({ window = "address:%s" })' % c["address"])

    def swim(self, t):
        """The way of the fish: along the bottom of the pond first, then in a curve up to the card."""
        ease = lambda a, b: (lambda v: v * v * (3 - 2 * v))(max(0.0, min(1.0, (t / BITE - a) / (b - a))))
        way = max(-0.4, min(1.0, t / BITE))
        height = -7.0 + 6.78 * max(0.0, way) ** 1.5
        around, wide = 0.5 - 3.3 * way, 1 - ease(0.42, 0.96)
        far = (1.6 - height) / 1.6  # what is further away has to move more
        return (0.60 * math.cos(around) * wide * far, (0.34 * math.sin(around) * wide - 0.05) * far + 0.10 * ease(0.6, 1.0), height)

    def monster(self, above=-99.0):
        """Tells the graphics card where the fish is. It comes up from the bottom of the pond, only what is above is drawn."""
        u, t = self.uniform, self.gone["time"]
        ease = lambda a, b: (lambda v: v * v * (3 - 2 * v))(max(0.0, min(1.0, (t - a) / (b - a))))
        jaws = 0.12 + 1.08 * ease(BITE * 0.66, BITE * 0.90)
        if t > BITE - 0.09:  # snaps shut and chews
            jaws = 1.20 * (1 - ease(BITE - 0.09, BITE)) + (t > BITE) * 0.24 * abs(math.sin((t - BITE) * 9.5)) * (1 - ease(BITE + 0.4, BITE + 0.65))
        fat = ease(BITE + 0.42, BOOM)
        size = 1.18 + 0.10 * fat

        # it looks where it swims, with its back up
        at = min(t, BITE - 0.01)
        here, before = self.swim(at), self.swim(at - 0.02)
        ahead = [a - b for a, b in zip(here, before)]
        length = math.hypot(*ahead) or 1.0
        ahead = [v / length for v in ahead]
        up = [(k == 1) - ahead[1] * v for k, v in enumerate(ahead)]
        length = math.hypot(*up) or 1.0
        up = [v / length for v in up]
        side = [up[1] * ahead[2] - up[2] * ahead[1], up[2] * ahead[0] - up[0] * ahead[2], up[0] * ahead[1] - up[1] * ahead[0]]
        turn = [[side[k], up[k], ahead[k]] for k in range(3)]

        # the body is where the head was before
        back, past = 0.0, here
        while back < 1.0 and math.dist(past, here) < 1.5 * size:
            back += 0.03
            past = self.swim(at - back)
        local = [sum(turn[k][i] * (past[k] - here[k]) for k in range(3)) / size for i in range(3)]
        calm = 1 - ease(BITE - 0.1, BITE + 0.3)
        curl = [max(-0.24, min(0.24, v / max(0.5, local[2] ** 2))) * calm for v in local[:2]]

        # leans into the curve, the head swings along with the tail. After the bite it looks around
        after = ease(BITE, BITE + 0.4)
        turn = times(turn, rotation(0.10 * ease(BITE - 0.4, BITE) + 0.20 * after,
                                    0.07 * math.sin(self.water * 11 + 1.5) * (1 - after) + 0.16 * math.sin((t - BITE) * 4.5) * after,
                                    -1.6 * curl[0]))
        dx, dy = self.shake()
        gl.glUniform4f(u["fish"], here[0] + dx + 0.012 * fat * math.sin(t * 95), here[1] + 0.04 * after + dy + 0.010 * fat * math.sin(t * 83),
                       here[2] - 0.45 * ease(BITE, BITE + 0.5), size)
        gl.glUniform2f(u["curl"], *curl)
        gl.glUniformMatrix3fv(u["stance"], 1, 0, (C.c_float * 9)(*(turn[k][i] for i in range(3) for k in range(3))))
        gl.glUniform4f(u["mood"], jaws, fat, 0, above)

    def shake(self):
        """How the picture shakes when it bites and explodes."""
        if not self.gone or self.style != "water" or self.gone["back"]:
            return 0.0, 0.0
        t = self.gone["time"]
        hits = (BREACH, 0.012), (BITE, 0.02), (BOOM, 0.045)
        power = sum(p * math.exp(-(t - at) * 7) for at, p in hits if t >= at)
        return power * math.sin(t * 71), power * math.cos(t * 59)

    def vanish(self, step):
        """The deleted card disappears and the others close the gap. If a window did not want to close it comes back."""
        gone, i = self.gone, self.gone["card"]
        card = self.cards[i]
        length = EATEN if self.style == "water" else AWAY
        slide = self.style != "water"  # the next ones move up while it slides away
        if gone["back"]:
            gone["time"] = max(0.0, min(gone["time"], length) - step * (1 if slide else 2.5))
            gone["gap"] = max(0.0, gone["gap"] - step / AWAY)
            if gone["time"] <= 0 and gone["gap"] <= 0:
                self.gone = None
                if gone["left"]:  # something asks if it may close: go there to answer
                    self.target = self.nearest(i)
                    self.close(self.target)
                    request('dispatch hl.dsp.focus({ window = "address:%s" })' % gone["left"])
                elif i == self.home or gone["open"]:
                    self.close()  # it was the only one, now it is empty
            return
        before = gone["time"]
        gone["time"] += step
        if self.style == "water":
            x = self.screen / 2
            for when, waves in ((0.10, ((0, 0.12, 0.7),)), (1.30, ((0.45, 0.3, 0.8), (0.55, 0.45, 0.8))),
                                (BREACH, ((-0.35, 0.45, 1.8), (0.35, 0.5, 1.8), (0, 0.45, 2.2))),
                                (BITE, ((-0.3, 0.3, 1.4), (0.3, 0.3, 1.4))),
                                (BOOM, ((0, 0.45, 3.0), (-0.3, 0.35, 2.0), (0.3, 0.55, 2.0))),
                                (BOOM + 0.45, ((-0.55, 0.3, 1.0), (0.5, 0.2, 1.0), (0.2, 0.75, 0.8)))):
                if before < when <= gone["time"]:
                    for dx, y, strength in waves:
                        self.ripple(x + dx, y, strength)
        if slide and gone["time"] > 0.10 and len(self.cards) > 1:
            gone["gap"] = min(1.0, gone["gap"] + step / 0.45)
        if gone["time"] < length:
            return
        if not card.get("dead"):
            if gone["time"] > length + 0.25 and gone["time"] - gone["asked"] > 0.25:
                gone["asked"] = gone["time"]
                open_ones = [c for c in hypr("clients") if c["workspace"].get("id") == card["id"] and c["mapped"] and not c["hidden"]]
                # still in use on a screen and empty, or something wants to stay open
                if not card.get("dead") and (not open_ones or gone["time"] > max(length + 0.3, 1.5)):
                    card["windows"] = sorted(open_ones, key=lambda c: (c["fullscreen"] > 0, c["floating"], -c["focusHistoryID"]))
                    if open_ones:
                        gone["left"] = min(open_ones, key=lambda c: c["focusHistoryID"])["address"]
                    for c in open_ones:  # with the question in the picture
                        self.pool.submit(capture, c).add_done_callback(
                            lambda job, c=c: GLib.idle_add(self.update, c, job.result()))
                    gone["back"] = True
            return
        if len(self.cards) == 1:
            return self.hide()
        if not slide:
            gone["gap"] = min(1.0, gone["gap"] + step / 0.4)
        if gone["gap"] < 1 or self.closing:
            return
        self.cards.pop(i)
        self.home -= self.home > i
        self.target = min(i, len(self.cards) - 1) if self.style == "slabs" else i % len(self.cards)
        self.pos, self.speed, self.gone = float(self.target), 0.0, None
        self.haul = {k - (k > i): v for k, v in self.haul.items() if k != i}
        self.rise = {k - (k > i): v for k, v in self.rise.items() if k != i}
        self.places = {k - (k > i): v for k, v in self.places.items() if k != i}
        self.hook, self.hook_speed, self.hooked = (self.screen / 2, 1.2), (0.0, 0.0), None  # comes back from above
        self.swing = 0.0, 0.0
        if gone["open"]:
            self.close(self.target)

    def next_style(self):
        self.drop()
        self.target %= len(self.cards)  # the slabs do not repeat
        self.pos, self.speed = float(self.target), 0.0
        self.style = STYLES[(STYLES.index(self.style) + 1) % len(STYLES)]
        try:
            os.makedirs(os.path.dirname(STYLE_FILE), exist_ok=True)
            with open(STYLE_FILE, "w") as f:
                f.write(self.style + "\n")
        except OSError as error:
            print("overview:", repr(error), file=sys.stderr)

    def scroll(self, _, event):
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            if event.is_scroll_stop_event():
                self.scrolled = 0.0  # fingers lifted, the next swipe starts fresh
                return True
            _, dx, dy = event.get_scroll_deltas()
            amount = -dx if abs(dx) > abs(dy) else dy  # sideways the cards follow the fingers
            device = event.get_source_device()
            wheel = device and device.get_source() == Gdk.InputSource.MOUSE
            if not wheel:
                self.advance(amount / SWIPE)
                return True
        else:
            amount = 1 if event.direction in (Gdk.ScrollDirection.DOWN, Gdk.ScrollDirection.LEFT) else -1
        # one tooth of the wheel is one card, however far it scrolls and even if it comes as two events
        if amount and event.time != self.tooth:
            self.tooth = event.time
            self.move(1 if amount > 0 else -1)
        return True

    def advance(self, amount):
        self.scrolled += amount
        steps = int(self.scrolled)
        self.scrolled -= steps
        if steps:
            self.move(steps)

    def motion(self, _, event):
        self.aim = (2 * event.x / max(1, self.area.get_allocated_width()) - 1,
                    2 * event.y / max(1, self.area.get_allocated_height()) - 1)
        now = GLib.get_monotonic_time()
        if self.style == "water" and self.visible and now - self.stirred > 90000:  # the mouse stirs the water
            self.stirred = now
            height = max(1, self.area.get_allocated_height())
            self.ripple(event.x / height, 1 - event.y / height, 0.3)
        return True

    def click(self, _, event):
        if event.type != Gdk.EventType.BUTTON_PRESS or event.button != 1:
            return True
        for index, quad in reversed(self.quads):  # the front card is the last one
            inside = False
            for a, b in zip(quad, quad[1:] + quad[:1]):
                if (a[1] > event.y) != (b[1] > event.y) and \
                        event.x < a[0] + (event.y - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
                    inside = not inside
            if inside:
                if self.style == "water" and (index - self.target) % len(self.cards):
                    if not self.closing and not self.gone:
                        self.target = index  # still in the water: fish it first
                    return True
                self.close(index)
                return True
        self.close()
        return True

    def move(self, step):
        if self.style != "water":
            to = self.target % len(self.cards) + step
            self.go(to if 0 <= to < len(self.cards) else None, front=to < 0)
        elif not self.closing and not self.gone and len(self.cards) > 1:
            self.target += step  # counts on without an end

    def nearest(self, index):
        """The shortest way to a card. The slabs have a first and a last one, there it is always the same."""
        if self.style == "slabs":
            return index
        count = len(self.cards)
        return index + count * round((self.pos - index) / count)

    def close(self, index=None, switch=True):
        if self.closing or not self.visible:
            return
        if index is not None and self.gone and index % len(self.cards) == self.gone["card"]:
            self.gone["open"] = True  # when it is gone, the next one opens
            return
        if index is None:
            index = self.nearest(self.home)
        self.closing = True
        request("eval overviewOpen = false")
        card = self.cards[index % len(self.cards)]
        if switch and index % len(self.cards) != self.home:
            if card["id"] is None:  # makes a new one
                there = sorted(w["id"] for w in hypr("workspaces") if w["id"] > 0)
                if self.fresh[2] == 0:  # as the first one, all others move up
                    for ws in reversed(there):
                        request("dispatch hl.dsp.workspace.change_id({ workspace = %d, id = %d })" % (ws, ws + 1))
                    card["id"] = 1
                else:
                    card["id"] = max(there + [0]) + 1
            ws = str(card["id"]) if card["id"] > 0 else json.dumps("name:" + card["name"])
            request("dispatch hl.dsp.focus({ workspace = %s })" % ws)
        if card["monitor"]["id"] != self.monitor["id"]:
            index = self.nearest(self.home)  # it opens on the other screen, so this one goes back to what it showed
        self.target = index
        self.start = None

    # -- animation --

    def tick(self, _, clock):
        if not self.visible:
            return False
        now = clock.get_frame_time() / 1e6
        if self.last is None and not self.quads:  # nothing drawn yet
            self.area.queue_render()
            return True
        if self.start is None:
            self.start = (now, self.open, self.pos)
        begin, was_open, was_pos = self.start
        before = self.open, self.pos
        step = min(now - (self.last or now), 0.05)
        looked = self.look
        self.look = tuple(a if abs(a - b) < 0.001 else mix(b, a, 1 - math.exp(-7 * step))
                          for a, b in zip(self.aim, self.look))

        if self.closing:
            t = min((now - begin) / (WALL_CLOSE if self.style == "wall" else CLOSE), 1)
            self.bar = max(0.0, min(1.0, (t - BAR[0]) / (BAR[1] - BAR[0])))
            self.speed *= math.exp(-15 * step)
            ease = 1 - (1 - t) ** 3
            if self.style == "wall":
                ease = self.glide(was_open, 0, t)
            else:
                self.open = mix(was_open, 0, ease)
            self.pos = mix(was_pos, self.target, ease)
            if t == 1 and before == (self.open, self.pos):
                self.hide()  # the last frame is on the screen, the real windows are below it
                return False
        else:
            if self.style == "wall":
                self.glide(was_open, 1, min((now - begin) / WALL_OPEN, 1))
            else:
                self.open = mix(was_open, 1, 1 - (1 - min((now - begin) / OPEN, 1)) ** 4)
            # a spring that does not swing over
            away, decay = self.pos - self.target, math.exp(-15 * step)
            push = (self.speed + 15 * away) * step
            self.pos = self.target + (away + push) * decay
            self.speed = (self.speed - 15 * push) * decay
            if abs(self.pos - self.target) < 0.0005 and abs(self.speed) < 0.01:
                self.pos, self.speed = float(self.target), 0.0
        self.last = now
        swapping = self.swap is not None
        if swapping:  # fades out, changes the style and fades in
            t = (now - self.swap) / SWAP
            if t >= 0.5 and not self.swapped:
                self.swapped = True
                self.next_style()
            self.shown = min(1.0, abs(2 * t - 1))
            if t >= 1:
                self.swap, self.shown = None, 1.0
        if self.gone:
            self.vanish(step)
            if not self.visible:
                return False
        if self.style == "water":
            self.fish(step)
            self.spring(step)
        moving = self.style == "wall" and self.lift(step)
        if self.fresh and not self.closing:
            moving = self.grow(step) or moving
        if self.style == "water" or moving or self.gone or swapping or before != (self.open, self.pos) or looked != self.look:
            self.area.queue_render()
        return True

    def glide(self, was, to, t):
        """Wall: a camera that starts and stops softly and gets closer by the same factor in every moment."""
        t = 1 - (1 - t) ** 1.35     # a little quicker at the start than at the end
        ease = t * t * t * (t * (6 * t - 15) + 10)
        seen = self.arranged()[1]
        way = mix(math.log(1 + (seen - 1) * was) / math.log(seen), to, ease)
        self.open = float(to) if t == 1 else (seen ** way - 1) / (seen - 1)
        return ease

    def ripple(self, x, y, strength):
        self.ripples = self.ripples[-9:] + [[x, y, 0.0, strength]]

    def fish(self, step):
        """The hook goes to the selected card and pulls it out of the water, the one before falls back in."""
        self.water += step
        for one in self.ripples:
            one[2] += step
        self.ripples = [one for one in self.ripples if one[2] < 3]
        n = len(self.cards)
        wanted = self.target % n
        if self.hooked != wanted:
            self.hooked = None
        if wanted in self.places and step:
            goal = self.places[wanted][1]
            if self.hook is None or self.hooked is not None:
                old = self.hook or goal
                push = (goal[0] - old[0]) / step
                self.hook = goal
            else:
                push = 0.0
                speed = [v + (260 * (g - h) - 29 * v) * step for v, g, h in zip(self.hook_speed, goal, self.hook)]
                self.hook_speed = tuple(speed)
                self.hook = tuple(h + v * step for h, v in zip(self.hook, speed))
                if math.dist(self.hook, goal) < 0.03:
                    self.hooked, self.hook_speed = wanted, (0.0, 0.0)
                    self.ripple(*goal, 0.6)
            angle, speed = self.swing
            speed += (-30 * angle - 2.6 * speed - 2.2 * max(-2.0, min(2.0, push))) * step
            self.swing = max(-0.5, min(0.5, angle + speed * step)), speed
        for i in range(n):
            height, speed = self.haul.get(i, (0.0, 0.0))
            goal = 1.0 if i == self.hooked or (self.closing and i == wanted) else 0.0
            before = height
            for _ in range(4):
                speed += (64 * (goal - height) - 12 * speed) * step / 4
                height += speed * step / 4
            self.haul[i] = height, speed
            if (before < 0.4) != (height < 0.4) and i in self.places:  # through the surface
                self.ripple(*self.places[i][0], 1.3 if goal else 1.7)
                self.drip = self.water + 2.0
        if self.hooked is not None and self.water < self.drip and random.random() < step * 6 and self.hooked in self.places:
            (x, y), (_, top) = self.places[self.hooked]
            self.ripple(x + random.uniform(-0.4, 0.4), 2 * y - top - random.uniform(0.02, 0.08), 0.5)

    def out(self, i):
        """How far this card is out of the water, 0 to 1. The one that opens is always out in the end."""
        height = self.haul.get(i, (0.0, 0.0))[0]
        return mix(1.0, height, self.open) if i == self.target % len(self.cards) else height

    def grid(self, n):
        """Wall: where the middle of every card is, and how many card heights the screen is high, so that all are to be seen."""
        aspect = max(c["aspect"] for c in self.cards)
        wide, high = aspect + SPACE, 1 + SPACE
        def seen(columns):
            return max(-(-n // columns) * high / ROOM[1], columns * wide / ROOM[0] / self.screen, 1 / 0.62)
        columns = min(range(1, n + 1), key=lambda k: seen(k) * (1 + 0.08 * -(-n // k)))  # rather wide than high
        rows = -(-n // columns)
        places = []
        for i in range(n):
            row, column = divmod(i, columns)
            full = columns if row < rows - 1 else n - columns * (rows - 1)  # the last row is in the middle
            places.append(((column - (full - 1) / 2) * wide, ((rows - 1) / 2 - row) * high))
        return places, seen(columns)

    def arranged(self):
        """Where the cards are right now, also while a deleted one makes room for the others."""
        places, seen = self.grid(len(self.cards))
        if self.gone and self.gone["gap"] and len(self.cards) > 1:
            gap, i = self.gone["gap"] ** 2 * (3 - 2 * self.gone["gap"]), self.gone["card"]
            then, later = self.grid(len(self.cards) - 1)
            then.insert(i, places[i])
            places = [(mix(a, c, gap), mix(b, d, gap)) for (a, b), (c, d) in zip(places, then)]
            seen = mix(seen, later, gap)
        elif self.fresh and len(self.cards) > 1:  # they make room for the new one
            much = self.fresh[0] ** 2 * (3 - 2 * self.fresh[0])
            then, before = self.grid(len(self.cards) - 1)
            then.insert(self.fresh[2], places[self.fresh[2]])
            places = [(mix(a, c, much), mix(b, d, much)) for (a, b), (c, d) in zip(then, places)]
            seen = mix(before, seen, much)
        return places, seen

    def lift(self, step):
        """Wall: the selected card comes forward and its windows rise. False when everything is still."""
        if self.closing:
            return False  # stays as it is while the camera moves
        count, moving = len(self.cards), False
        chosen = ((self.gone["card"] + 1) if self.gone and not self.gone["back"] else self.target) % count
        seen = self.grid(count)[1]
        for i, card in enumerate(self.cards):
            goals = [(self.rise, i, float(i == chosen), 13.0, 1.5)]
            up = 0.42 * seen if i == chosen and self.open > 0.55 else 0.0
            goals += [(self.lifts, c["address"], up * (FLOAT[0] + FLOAT[1] * n), max(8.0, 14 - 1.5 * n), 1.25)
                      for n, c in enumerate(card["windows"])]
            for where, what, goal, pull, brake in goals:
                height, speed = where.get(what, (0.0, 0.0))
                for _ in range(4):
                    speed += (pull * pull * (goal - height) - brake * pull * speed) * step / 4
                    height += speed * step / 4
                if abs(goal - height) < 0.0005 and abs(speed) < 0.005:
                    height, speed = goal, 0.0
                else:
                    moving = True
                where[what] = height, speed
        return moving

    def spring(self, step):
        """The windows of the card on the hook rise one after the other and swing a little, the others go down."""
        for i, card in enumerate(self.cards):
            front = 0.6 * max(0.0, self.haul.get(i, (0.0, 0.0))[0] * 2 - 1)
            up = front if self.open > 0.45 and not self.closing else 0.0
            for n, c in enumerate(card["windows"]):
                height, speed = self.lifts.get(c["address"], (0.0, 0.0))
                goal = up * 1.4 * (FLOAT[0] + FLOAT[1] * n)
                pull = max(7.0, 13 - 1.8 * n)  # the higher ones are slower
                for _ in range(4):  # small steps, so that it stays stable
                    speed += (pull * pull * (goal - height) - 1.05 * pull * speed) * step / 4
                    height += speed * step / 4
                self.lifts[c["address"]] = height, speed

    # -- drawing --

    def realize(self, area):
        area.make_current()
        if area.get_error():
            sys.exit("overview: " + area.get_error().message)
        self.program = program()
        self.uniform = {n: gl.glGetUniformLocation(self.program, n.encode()) for n in (
            "matrix", "rect", "margin", "z", "image", "wallpaper", "crop", "card", "radius", "light", "soft", "mode", "fade", "shade", "model",
            "flex", "time", "wet", "size", "ripples", "line", "fish", "mood", "stance", "curl", "middle")}
        vao = C.c_uint()
        gl.glGenVertexArrays(1, C.byref(vao))
        self.vao = vao
        self.load_wall()

    def load_wall(self):
        self.wall_file = wallpaper_file()
        if self.wall:
            gl.glDeleteTextures(1, C.byref(self.wall))
        image = load_wallpaper(self.wall_file)
        if image:
            width, height, channels = image.get_width(), image.get_height(), image.get_n_channels()
            # rows can be padded, depending on what loaded the image
            align = next(n for n in (1, 2, 4, 8) if -(-width * channels // n) * n == image.get_rowstride())
            self.wall = texture(width, height, channels, image.read_pixel_bytes().get_data(), align)
        else:
            width = height = 1
            self.wall = texture(1, 1, 3, b"\x20\x20\x20")
        self.wall_aspect = width / height

    def order(self):
        """The visible cards from the back to the front. Except for the slabs they count on without an end."""
        n = len(self.cards)
        if n == 1:
            return [self.home]
        if self.style == "wall":  # what is on the way to or from the whole screen is on top
            top = self.target if self.closing or self.gone else self.home if self.open < 0.9 else self.target
            if self.gone:
                top = self.gone["card"]
            return sorted((self.nearest(i) for i in range(n)), key=lambda i: (i % n == top % n, self.rise.get(i % n, (0, 0))[0]))
        if self.style == "slabs":
            first = math.floor(self.pos)
            if self.gone and self.gone["card"] == n - 1:
                first -= 1  # nothing behind it, so the one before comes back
            return list(range(min(first + AHEAD, n - 1), max(first, 0) - 1, -1))
        return sorted((self.nearest(i) for i in range(n)), key=lambda i: self.out(i % n))

    def place(self, index):
        """Where a card is: x, y, z, its rotation, brightness and opacity."""
        d = index - self.pos
        gap = 0.0  # the others move together while a card is being deleted
        if self.gone and index % len(self.cards) != self.gone["card"]:
            gap = self.gone["gap"] * self.gone["gap"] * (3 - 2 * self.gone["gap"])
            if d > 0:
                d = max(0.0, d - gap)
            elif self.gone["card"] == len(self.cards) - 1:  # the last slab: the one before comes back
                d = min(0.0, d + gap)
        n = len(self.cards) - gap
        if self.style == "water":
            i, t = index % len(self.cards), self.water
            out = self.out(i)
            z = -(DEEP + 0.12 * max(0, n - 5)) * (1 - out)
            seen = (NEAR / CARD * 1.16 - z) / NEAR  # how much of the room is on the screen at this depth
            angle = math.pi * (1 - 2 * (i - (gap if gap and i > self.gone["card"] else 0)) / n)  # every card has its own place in the pond
            x = (math.cos(angle) * 0.345 * self.screen + 0.012 * math.sin(t * 0.7 + i * 2.1)) * seen
            y = (math.sin(angle) * 0.29 + 0.014 * math.sin(t * 0.9 + i * 1.3)) * seen
            roll = 0.10 * math.sin(i * 2.7 + 1) + 0.05 * math.sin(t * 0.6 + i)
            down = 1 - out
            # on the hook it hangs from the middle of its upper edge
            hang = self.swing[0] * min(1.0, max(0.0, out)) * self.open
            up, there = 0.0, 1.0
            fear = 0.0
            if self.gone:
                t = self.gone["time"]
                fear = max(0.0, min(1.0, t / 0.9)) * max(0.0, min(1.0, (EATEN - t) / 0.8))
                fear = fear * fear * (3 - 2 * fear)
            if self.gone and self.gone["card"] != i:
                x, y = x * (1 + 0.45 * fear), y * (1 + 0.45 * fear)
                roll += 0.05 * fear * math.sin(self.water * 13 + i * 2)
            if self.gone and self.gone["card"] == i:  # trembles, then it is swallowed
                t = self.gone["time"]
                hang += 0.03 * math.sin(t * 47) * min(1.0, max(0.0, t / 0.4))
                inside = max(0.0, min(1.0, (t - BITE + 0.20) / 0.20))
                z -= 2.2 * inside * inside
                up = 0.26 * fear * (1 - 0.6 * inside)
                there = 1.0 if t < BITE else 0.0001
            return (x * down + 0.5 * math.sin(hang), up + y * down - 0.10 * out * self.open + 0.5 * (1 - math.cos(hang)), z,
                    rotation(0.7 * math.sin(math.pi * min(1.0, max(0.0, out))) * self.open + 0.08 * math.sin(t * 0.8 + i) * down,
                             0.10 * math.sin(t * 0.5 + i * 1.7) * down, roll * down + hang),
                    mix(0.85, 1, min(1.0, out)), there)
        if self.style == "wall":
            i, o = index % len(self.cards), self.open
            places, seen = self.arranged()
            x, y = places[i]
            depth, half = NEAR * seen, seen * self.screen / 2
            rise = self.rise.get(i, (0.0, 0.0))[0]
            z = depth * (CURVE * (x / half) ** 2 + NEARER * rise)
            turn = rotation(0, -math.atan(2 * CURVE * depth * x / half ** 2) * (1 - 0.6 * rise) * o, 0)
            x, y = (v * (1 - 1.35 * NEARER * rise * o) for v in (x, y))  # not when it fills the screen
            # the camera starts in front of the card that fills the screen, and goes to the one that opens
            a, b = places[self.home], places[self.target % len(self.cards)]
            way = 1 - o / max(0.001, self.start[1]) if self.closing and self.start else 0.0
            x, y = (v - mix(a[k], b[k], way) * (1 - o) for k, v in enumerate((x, y)))
            fade = 1.0
            if self.gone and self.gone["card"] == i:  # up and away
                t = min(1.0, self.gone["time"] / AWAY)
                y, z = y + 0.55 * t * t, z - 0.9 * t * t
                fade = max(0.0001, 1 - t) ** 1.3
            if self.fresh and i == self.fresh[2]:  # comes from behind
                much = self.fresh[0] ** 2 * (3 - 2 * self.fresh[0])
                z -= 0.8 * (1 - much)
                fade = mix(1, max(0.0001, much), o)
            return x, y, z * o, turn, mix(1, mix(0.80, 1, min(1.0, max(0.0, rise))), o), fade
        there = 1.0
        if self.fresh and index == self.fresh[2]:
            there = mix(1, max(0.0001, self.fresh[0] ** 2 * (3 - 2 * self.fresh[0])), self.open)
        yaw, pitch = (math.radians(v) * self.open for v in TURN)
        x, y = -0.053 * self.open, 0.004 * self.open  # the front slab is in the middle, turned as it is
        if d < 0:  # swings open like a door and past the camera
            swing = d * d * (3 + 2 * d)
            return ((x - 0.75 * swing) * self.screen, y - 0.15 * swing, 0.7 * swing, rotation(pitch, yaw - 1.1 * swing, 0.12 * swing), 1.0,
                    there * min(1.0, max(0.0, (0.75 + d) / 0.45)))
        if self.gone and self.gone["card"] == index % len(self.cards):  # up and out of the picture
            t = min(1.0, self.gone["time"] / AWAY)
            return (x * self.screen, y + 1.75 * t * t * (1.6 - 0.6 * t), 0.0, rotation(pitch, yaw, 0), 1.0, min(1.0, (1 - t) * 3.5) or 0.0001)
        apart = mix(1.8, 1, self.open)
        light = mix(0.35, 1, math.exp(-0.45 * d))
        fade = there * min(1.0, max(0.0, (AHEAD - d) / 3))
        return ((x + STACK[0] * d * apart) * self.screen, y + STACK[1] * d * apart, STACK[2] * d * apart,
                rotation(pitch, yaw, 0), light, fade)

    def quad(self, mode, rect, z=0.0, radius=0.0, light=1.0, soft=0.0, image=None):
        u = self.uniform
        gl.glUniform1i(u["mode"], mode)
        gl.glUniform4f(u["rect"], *rect)
        gl.glUniform1f(u["z"], z)
        gl.glUniform1f(u["radius"], max(radius, soft))
        gl.glUniform1f(u["soft"], soft)
        gl.glUniform1f(u["light"], light)
        gl.glUniform1f(u["margin"], soft or 0.012 * self.open + 0.05 * self.wet)
        if image:
            gl.glBindTexture(0x0DE1, image)
        gl.glDrawArrays(5, 0, 66)  # 32 columns, so that it can bend

    def flat(self, mode, rect, matrix, fade):
        """Draws right on the screen instead of in the room."""
        u = self.uniform
        one = (C.c_float * 16)(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
        gl.glUniformMatrix4fv(u["matrix"], 1, 0, one)
        gl.glUniformMatrix4fv(u["model"], 1, 0, one)
        gl.glUniform2f(u["flex"], 0, 0)
        gl.glUniform1f(u["fade"], fade)
        gl.glUniform1f(u["margin"], 0)
        gl.glUniform1f(u["z"], 0)
        gl.glUniform4f(u["rect"], *rect)
        gl.glUniform1i(u["mode"], mode)
        gl.glDrawArrays(5, 0, 66)
        gl.glUniformMatrix4fv(u["matrix"], 1, 0, (C.c_float * 16)(*matrix))

    def fullscreen(self, mode, matrix, fade=1.0):
        """Water, fish and explosion are a lot of work, so they are drawn smaller first."""
        u, area = self.uniform, self.area
        gl.glUniform1f(u["middle"], self.screen / 2)
        full = [n * area.get_scale_factor() for n in (area.get_allocated_width(), area.get_allocated_height())]
        detail = DETAIL[mode == 7]
        width, height = (max(1, int(n * detail)) for n in full)
        if self.small.get(detail, (0, 0))[:2] != (width, height):
            for _, _, buffer, picture in filter(None, [self.small.pop(detail, None)]):
                gl.glDeleteFramebuffers(1, C.byref(buffer))
                gl.glDeleteTextures(1, C.byref(picture))
            buffer = C.c_uint()
            gl.glGenFramebuffers(1, C.byref(buffer))
            gl.glBindFramebuffer(0x8D40, buffer)
            picture = texture(width, height, 4, None)
            gl.glTexParameteri(0x0DE1, 0x2801, 0x2601)  # without smaller versions of it
            gl.glFramebufferTexture2D(0x8D40, 0x8CE0, 0x0DE1, picture, 0)
            self.small[detail] = width, height, buffer, picture
        _, _, buffer, picture = self.small[detail]
        gl.glBindFramebuffer(0x8D40, buffer)
        gl.glViewport(0, 0, width, height)
        gl.glClearColor(0.0, 0.0, 0.0, 0.0)
        gl.glClear(0x4000)
        gl.glUniform1f(u["size"], height)
        self.flat(mode, (0, 0, 2, 2), matrix, fade)
        area.attach_buffers()
        gl.glViewport(0, 0, *full)
        gl.glUniform1f(u["size"], full[1])
        gl.glBindTexture(0x0DE1, picture)
        self.flat(9, (0, 0, 2, 2), matrix, 1.0)

    def render(self, area, _):
        width, height = area.get_allocated_width(), area.get_allocated_height()
        screen = self.screen = width / height
        u = self.uniform
        gl.glClearColor(BACKGROUND, BACKGROUND, BACKGROUND, 1.0)
        gl.glClear(0x4000)
        gl.glDisable(0x0B71)
        gl.glEnable(0x0BE2)
        gl.glBlendFunc(1, 0x0303)
        gl.glUseProgram(self.program)
        gl.glBindVertexArray(self.vao)
        gl.glUniform1i(u["image"], 0)
        gl.glUniform1i(u["wallpaper"], 1)
        gl.glActiveTexture(0x84C1)
        gl.glBindTexture(0x0DE1, self.wall)
        gl.glActiveTexture(0x84C0)

        water, surface = self.style == "water", False
        wall = self.style == "wall"
        distance = mix(NEAR, NEAR * self.arranged()[1] if wall else NEAR / CARD * (1.16 if water else 1), self.open)
        near, far = 0.1, 50.0
        focal = 2 * NEAR
        reach = math.radians(LOOK * (0.6 if wall else 1)) * self.open
        view = rotation(self.look[1] * reach, self.look[0] * reach, 0)
        a, b = (far + near) / (near - far), 2 * far * near / (near - far)
        # projection * view, column by column
        matrix = []
        for px, py, pz in zip(*view):
            matrix += [focal / screen * px, focal * py, a * pz, -pz]
        matrix += [0, 0, b - a * distance, distance]
        shake = self.shake()
        matrix[12], matrix[13] = shake[0] * distance * 2 / screen, shake[1] * distance * 2
        gl.glUniformMatrix4fv(u["matrix"], 1, 0, (C.c_float * 16)(*matrix))
        gl.glUniform1f(u["shade"], self.open if water else 0.0)
        self.quads = []

        count = len(self.cards)
        gl.glUniform1f(u["wet"], 0.0)
        if water:
            gl.glUniform1f(u["time"], self.water)
            gl.glUniform1f(u["size"], height * area.get_scale_factor())
            waves = [v for one in self.ripples for v in one]
            gl.glUniform4fv(u["ripples"], 10, (C.c_float * 40)(*waves))
            self.fullscreen(3, matrix, self.shown)
            eaten = self.gone["time"] if self.gone else None
            if eaten is not None and eaten < BREACH:
                self.monster()
                self.fullscreen(7, matrix, self.shown * self.open * min(1.0, eaten / 0.2))
        if wall:
            gl.glUniform1f(u["size"], height * area.get_scale_factor())
            gl.glUniform2f(u["crop"], min(screen / self.wall_aspect, 1), min(self.wall_aspect / screen, 1))
            gl.glUniform1f(u["light"], 0.55)
            self.fullscreen(10, matrix, self.shown)
        for index in self.order():
            card = self.cards[index % count]
            aspect = card["aspect"]
            x, y, z, turn, light, fade = self.place(index)
            fade *= self.shown
            wet = max(0.0, min(1.0, 1 - 2 * self.out(index % count))) if water else 0.0
            if water and not surface and self.out(index % count) > 0.4:
                surface = True  # what comes now is above the water
                self.fullscreen(4, matrix, self.shown)
                if eaten is not None and BREACH <= eaten < BITE:
                    self.monster()
                    self.fullscreen(7, matrix, self.shown * self.open)
            gl.glUniform1f(u["wet"], wet)
            self.wet = wet
            if not fade:
                continue
            model = []
            for column in zip(*turn):
                model += [*column, 0]
            model += [x, y, z, 1]
            gl.glUniformMatrix4fv(u["model"], 1, 0, (C.c_float * 16)(*model))
            # the water bends and twists the cards
            gl.glUniform2f(u["flex"], 0.10 * math.sin(self.water * 0.9 + index % count) * wet,
                           0.12 * math.sin(self.water * 0.7 + 2 * (index % count)) * wet)
            gl.glUniform1f(u["fade"], fade)

            corners = []
            for cx, cy in ((-.5, .5), (0, .5), (.5, .5), (.5, -.5), (0, -.5), (-.5, -.5)):
                point = [row[0] * cx * aspect + row[1] * cy + v for row, v in zip(turn, (x, y, z))]
                px, py, pz = (sum(p * q for p, q in zip(row, point)) for row in view)
                depth = max(near, distance - pz)
                corners.append(((px * focal / screen / depth + 1) / 2 * width, (1 - py * focal / depth) / 2 * height))
            self.quads.append((index, corners))
            if water:
                spots = [((a[0] + b[0]) / 2 / height, 1 - (a[1] + b[1]) / 2 / height)
                         for a, b in ((corners[1], corners[4]), (corners[1], corners[1]))]
                self.places[index % count] = spots

            crop = min(aspect / self.wall_aspect, 1), min(self.wall_aspect / aspect, 1)
            gl.glUniform2f(u["crop"], *crop)
            gl.glUniform2f(u["card"], aspect, 1.0)

            if wall:  # its shadow on what is behind it
                up = max(0.0, self.rise.get(index % count, (0.0, 0.0))[0])
                self.quad(2, (0, -0.05 - 0.05 * up, aspect, 1), z=-0.12, light=(0.45 + 0.2 * up) * self.open, soft=0.07 + 0.09 * up)
            if water and not wet:  # its shadow on the water
                self.quad(2, (0.10, -0.16, aspect, 1), z=-0.25, light=0.55 * self.open, soft=0.14)
            # the side of the slab, layer by layer from the back
            for n in range(10 if self.style == "slabs" else 4, 0, -1) if self.open and not wet else ():
                self.quad(0, (0, 0, aspect, 1), z=-THICK * self.open * n / 10, radius=0.022 * self.open, light=light * 0.45)
            self.quad(0, (0, 0, aspect, 1), radius=0.022 * self.open, light=light)
            front = max(0.0, 1 - 1.3 * abs(index - self.pos))
            front = front * front * (3 - 2 * front) * self.open ** 3
            if self.fresh and index % count == self.fresh[2]:  # it vanishes on the way to the whole screen
                up = max(0.0, self.rise.get(index % count, (0.0, 0.0))[0]) if wall else front
                gl.glUniform1f(u["fade"], fade * min(1.0, max(0.0, 2 * self.open - 0.6)))
                self.quad(11, (0, 0, 0.32, 0.32), z=LIFT + 0.12 * up * self.open, light=0.55 + 0.45 * min(1.0, up))
                gl.glUniform1f(u["fade"], fade)
            for n, c in enumerate(card["windows"]):
                if c["address"] not in self.textures:
                    continue
                w, h = c["size"][0] / card["h"], c["size"][1] / card["h"]
                cx = (c["at"][0] - card["monitor"]["x"]) / card["h"] + w / 2 - aspect / 2
                cy = 0.5 - (c["at"][1] - card["monitor"]["y"]) / card["h"] - h / 2
                lift = LIFT * self.open * (2 if c["floating"] else 1) + front * (FLOAT[0] + FLOAT[1] * n)
                if water or wall:
                    lift = max(0.0, LIFT + self.lifts.get(c["address"], (0.0, 0.0))[0]) * self.open
                radius = 0 if c["fullscreen"] else self.rounding / card["h"]
                self.quad(2, (cx, cy - 0.3 * lift, w, h), z=lift * 0.05, light=0.5, soft=0.025 + lift * 0.35)
                self.quad(1, (cx, cy, w, h), z=lift, radius=radius, light=light, image=self.textures[c["address"]])
            if self.style == "slabs" and self.open and card["id"] is not None:  # its number, below the right corner, where no other slab or window covers it
                name = str(card["id"]) if card["id"] > 0 else card["name"]
                if name not in self.numbers:
                    self.numbers[name] = written(name)
                image, w, h = self.numbers[name]
                w, h = w * NUMBER, h * NUMBER
                gl.glUniform1f(u["fade"], fade * self.open ** 3)
                for n in range(12, -1, -1):  # its sides layer by layer from the back, like the slab
                    self.quad(12, ((aspect - w) / 2 - 0.01, -0.515 - h / 2, w, h), z=-NUMBER_THICK * self.open * n / 12,
                              light=light * (0.3 if n else 1), image=image)
        if water:
            if not surface:
                self.fullscreen(4, matrix, self.shown)
            if self.hook and (eaten is None or eaten < BITE):  # it bites through the line
                x, y = self.hook
                begin = x * 0.85 + screen / 2 * 0.15 - self.swing[0] * 0.1
                gl.glUniform4f(u["line"], x, y, begin, -self.swing[0] * 0.05)
                left, right = min(x, begin) - 0.05, max(x, begin) + 0.05
                self.flat(5, ((left + right) / screen - 1, 0, (right - left) * 2 / screen, 2), matrix,
                          self.shown * max(0.0, min(1.0, self.open * 3 - 1.5)))
            if eaten is not None and BREACH <= eaten < BOOM:
                # before the bite only the part of it that is already higher than the card
                self.monster(-0.5 * max(0.0, (eaten - BITE + 0.20) / 0.20) if eaten < BITE else -99.0)
                self.fullscreen(7, matrix, self.shown * self.open)
            elif eaten is not None and BOOM <= eaten < BOOM + 1.15:
                gl.glUniform4f(u["fish"], *shake, 0, 1)
                gl.glUniform4f(u["mood"], 0, 0, (eaten - BOOM) / 1.15, 0)
                self.fullscreen(8, matrix, self.shown * self.open)
        if self.closing and self.bar:  # the strip with the bar becomes transparent
            high = 2 * self.monitor["reserved"][1] / height
            gl.glBlendFunc(0, 0x0303)
            gl.glUniform1f(u["wet"], 0.0)
            gl.glUniform1f(u["light"], 1.0)
            gl.glUniform1f(u["soft"], 0.004)
            gl.glUniform1f(u["radius"], 0.004)
            self.flat(2, (0, 1.0, 4, 2 * high), matrix, self.bar * self.bar * (3 - 2 * self.bar))
        return True


Overview()
Gtk.main()
