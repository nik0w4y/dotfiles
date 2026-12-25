#!/bin/bash
# Screenshot of an area (drag) or a window (click). Esc or the key again cancels.
# "screenshot.sh screen" takes the whole screen right away.
# It lands in the clipboard and in ~/Pictures/Screenshots.
pkill -x slurp && exit

if [ "$1" = screen ]; then
    # the monitor in use
    what=(-o "$(hyprctl -j monitors | python3 -c '
import json, sys
print(next(m["name"] for m in json.load(sys.stdin) if m["focused"]))')")
else
    # the windows on the visible workspaces, for the click
    windows=$(hyprctl -j monitors | python3 -c '
import json, subprocess, sys
shown = {w.get("id") for m in json.load(sys.stdin) for w in (m["activeWorkspace"], m["specialWorkspace"])}
for c in json.loads(subprocess.check_output(["hyprctl", "-j", "clients"])):
    if c["workspace"]["id"] in shown and c["mapped"] and not c["hidden"]:
        print("%d,%d %dx%d" % (*c["at"], *c["size"]))')

    area=$(slurp -b 00000066 -B 00000066 -c ffffffff -w 1 < <(printf %s "$windows")) || exit
    sleep 0.05  # until the selection is gone from the screen
    what=(-g "$area")
fi

dir=~/Pictures/Screenshots
file=$dir/$(date +%Y-%m-%d_%H-%M-%S).png
mkdir -p "$dir"
grim -l 1 "${what[@]}" "$file" && wl-copy --type image/png < "$file"

# whole screen: dims for a moment with a white edge (never visible in the picture)
if [ "$1" = screen ] && [ -s "$file" ]; then
    shader() { hyprctl eval "hl.config({ decoration = { screen_shader = \"$1\" } })" > /dev/null; }
    trap 'shader ""' EXIT
    shader ~/.config/hypr/flash.frag
    sleep 0.2
fi
