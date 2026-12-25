#!/bin/bash
# Installs these dotfiles on Arch Linux: packages first, then the configs.
# "install.sh configs" skips the packages.
# Files that would be replaced are moved to ~/dotfiles-backup-<date> first.
set -e
cd "$(dirname "$(realpath "$0")")"

packages=(
    # desktop
    hyprland hyprlock hyprpaper xdg-desktop-portal-hyprland polkit-kde-agent
    waybar wofi kitty fastfetch nemo
    # overview.py and nextsong.py
    python-gobject python-cairo gtk3 gtk-layer-shell
    # screenshots, media keys, sound
    grim slurp wl-clipboard playerctl brightnessctl
    pipewire pipewire-pulse wireplumber
    # tray
    networkmanager network-manager-applet bluez libpulse
    # fonts
    adwaita-fonts ttf-nerd-fonts-symbols
    # neovim, the last three are for its search and syntax highlighting
    neovim git ripgrep tree-sitter-cli gcc
)
[ "$1" = configs ] || sudo pacman -S --needed "${packages[@]}"

backup=~/dotfiles-backup-$(date +%Y-%m-%d_%H-%M-%S)

# put <file in the repo> <where it goes>
put() {
    cmp -s "$1" "$2" && return
    if [ -e "$2" ] || [ -L "$2" ]; then
        mkdir -p "$backup/$(dirname "$1")"
        mv "$2" "$backup/$1"
    fi
    mkdir -p "$(dirname "$2")"
    cp -p "$1" "$2"
    echo "$2"
}

while IFS= read -r -d '' file; do
    put "$file" ~/"$file"
done < <(find .config .local -type f -print0)
put .bashrc ~/.bashrc
for file in wallpapers/*; do
    put "$file" ~/Pictures/Wallpapers/"${file##*/}"
done

[ -d "$backup" ] && echo "Your old files are in $backup"
echo "Done. Log out and start Hyprland."
