#!/usr/bin/bash
# Lock the screen before the laptop goes to sleep (closing the lid suspends it).
# Sleep is held back until hyprlock is up, so the desktop is never visible after waking.

if [[ $1 == wait ]]; then
    # prints "b true" before sleeping and "b false" after waking
    signal=$(busctl --system wait /org/freedesktop/login1 org.freedesktop.login1.Manager PrepareForSleep) || exit 1
    [[ $signal == *true* ]] || exit 0
    pidof -q hyprlock || hyprlock --immediate-render --no-fade-in &>/dev/null &
    for ((i = 0; i < 60; i++)); do
        hyprctl -j locked | grep -q true && break
        sleep 0.05
    done
    sleep 0.2    # time for the first frame
    exit 0
fi

# ends together with Hyprland
while hyprctl -j locked &>/dev/null; do
    systemd-inhibit --what=sleep --mode=delay --who=hyprlock --why="Lock the screen first" "$0" wait
    sleep 1
done
