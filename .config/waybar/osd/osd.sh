#!/bin/bash
# Shows the popup for the volume, the brightness or the keyboard light: osd.sh volume|brightness|keyboard
# "osd.sh start" only starts it in the background, hidden.
dir=$(realpath "${0%/*}")
state=$XDG_RUNTIME_DIR/osd
osd="^waybar -c .*/osd/config.jsonc"

start() {
    exec 9> "$state.lock"
    flock 9
    if ! pgrep -f "$osd" > /dev/null; then
        [ -e "$state" ] || printf ' \n{"text": " "}\n' > "$state"
        setsid waybar -c "$dir/config.jsonc" -s "$dir/style.css" > /dev/null 2>&1 9>&- &
        sleep 0.7
    fi
    exec 9>&-
}

case $1 in
    volume)
        read -r _ value muted < <(LC_ALL=C wpctl get-volume @DEFAULT_AUDIO_SINK@)
        level=$((10#${value/./}))
        if [ -n "$muted" ] || [ "$level" = 0 ]; then icon=$'\ueee8' level=0
        elif [ "$level" -lt 50 ]; then icon=$'\uf027'
        else icon=$'\uf028'; fi ;;
    brightness)
        # the curve of brightnessctl -e4, so that every press is the same step
        level=$(LC_ALL=C awk '{ v[NR] = $1 } END { printf "%d", (v[1] / v[2]) ^ 0.25 * 100 + 0.5 }' \
            /sys/class/backlight/intel_backlight/{brightness,max_brightness})
        icon=$'\uf522' ;;
    keyboard)
        light=(/sys/class/leds/*kbd_backlight)
        level=$(($(< "$light/brightness") * 100 / $(< "$light/max_brightness")))
        icon=$'\uf11c' ;;
    *) start; exit ;;
esac

start
level=$(((level + 2) / 5 * 5))
[ "$level" -gt 100 ] && level=100
printf '%s\n{"text": " ", "class": "l%s"}\n' "$icon" "$level" > "$state.$$"
mv "$state.$$" "$state"
echo $$ > "$state.last"
pkill -RTMIN+8 -f "$osd"
sleep 0.04
pkill -USR1 -f "$osd"

# only the last key press hides it again
sleep 1.5
[ "$(< "$state.last")" = $$ ] && pkill -USR2 -f "$osd"
exit 0
