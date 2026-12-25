# Folds the media player in the island out and in, for overview.py.
# Waybar can only do that with a click, so this clicks on it with a virtual mouse.
import os
import socket
import struct
import subprocess

HEIGHT = 24  # of the closed player in waybar's config


class Mouse:
    """A virtual mouse, spoken directly in the Wayland protocol."""

    def __init__(self):
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(1)
        self.socket.connect(os.path.join(os.environ["XDG_RUNTIME_DIR"], os.environ["WAYLAND_DISPLAY"]))
        # objects: 1 display, 2 registry, 3 callback, 4 mouse manager, 5 mouse
        self.send(1, 1, struct.pack("=I", 2))
        self.sync()
        wanted = b"zwlr_virtual_pointer_manager_v1"
        name = next(n for n, interface in self.globals if interface == wanted)
        self.send(2, 0, struct.pack("=II", name, len(wanted) + 1) + wanted.ljust(32, b"\0") + struct.pack("=II", 1, 4))
        self.send(4, 0, struct.pack("=II", 0, 5))
        self.sync()

    def send(self, thing, request, data=b""):
        self.socket.sendall(struct.pack("=IHH", thing, request, len(data) + 8) + data)

    def sync(self):
        """Waits until Hyprland has handled everything."""
        self.globals = []
        self.send(1, 0, struct.pack("=I", 3))
        data = b""
        while True:
            while len(data) >= 8 and len(data) >= struct.unpack("=H", data[6:8])[0]:
                thing, event, size = struct.unpack("=IHH", data[:8])
                body, data = data[8:size], data[size:]
                if thing == 1 and event == 0:
                    raise OSError("wayland error %r" % body)
                if thing == 2 and event == 0:
                    name, length = struct.unpack("=II", body[:8])
                    self.globals.append((name, body[8:7 + length]))
                if thing == 3:
                    return
            more = self.socket.recv(65536)
            if not more:
                raise OSError("wayland connection closed")
            data += more

    def click(self, dx, dy):
        """Clicks this far away from the cursor and goes back at once."""
        def move(x, y):
            return self.message(0, struct.pack("=Iii", 0, round(x * 256), round(y * 256)))
        frame = self.message(4)
        press, release = (self.message(2, struct.pack("=III", 0, 0x110, state)) for state in (1, 0))
        # in one piece, so that the cursor is back before the next frame
        self.socket.sendall(move(dx, dy) + frame + press + frame + release + frame + move(-dx, -dy) + frame)
        self.sync()

    @staticmethod
    def message(request, data=b""):
        return struct.pack("=IHH", 5, request, len(data) + 8) + data


def toggle(hypr, unfold):
    """Folds the player out on the monitor in use, or in where it is open. True if there was something to do."""
    layers = hypr("layers")
    for monitor in sorted(hypr("monitors"), key=lambda m: not m["focused"]):
        levels = layers.get(monitor["name"], {}).get("levels", {})
        player = next((l for l in levels.get("2", []) if l["namespace"] == "player"), None)
        if not player or (player["h"] > HEIGHT + 4) == unfold:
            if unfold:
                return False
            continue
        x, y = player["x"] + player["w"] / 2, player["y"] + HEIGHT / 2
        # the click must not land on something else that covers the island
        workspace = next(w for w in hypr("workspaces") if w["id"] == monitor["activeWorkspace"]["id"])
        if workspace.get("hasfullscreen") or any(
                l["x"] <= x < l["x"] + l["w"] and l["y"] <= y < l["y"] + l["h"] for l in levels.get("3", [])):
            return False
        if unfold:
            status = subprocess.run(["playerctl", "-p", "playerctld", "status"], capture_output=True, text=True).stdout
            if status.strip() not in ("Playing", "Paused"):
                return False
        cursor = hypr("cursorpos")
        Mouse().click(x - cursor["x"], y - cursor["y"])
        return True
    return False
