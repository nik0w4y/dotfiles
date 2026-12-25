#!/bin/bash
# Writes the cover of the current song to cover.css, waybar then reloads its style.
cd "${0%/*}" || exit
exec 9> "$XDG_RUNTIME_DIR/waybar-cover.lock"
flock 9

css=
url=$(playerctl -p playerctld metadata mpris:artUrl 2> /dev/null)
if [ -n "$url" ]; then
    img=$XDG_RUNTIME_DIR/waybar-cover-$(md5sum <<< "$url" | head -c 12)
    [ -s "$img" ] || { curl -sfLm 10 --proto =file,http,https -o "$img.part" "$url" && mv "$img.part" "$img"; }
    [ -s "$img" ] && css="#card #mpris.cover { background-image: url(\"$img\"); color: transparent; }"
fi
[ "$css" = "$(< cover.css)" ] || echo "$css" > cover.css
find "$XDG_RUNTIME_DIR" -maxdepth 1 -name 'waybar-cover-*' ! -path "${img:-}" -delete
