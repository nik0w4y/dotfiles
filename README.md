# dotfiles

My Arch Linux setup with Hyprland, on a Dell XPS 15 9530.

![Desktop](screenshots/desktop.webp)

## Workspace overview

`SUPER + W` or three fingers up shows all workspaces in 3D. There are three styles, and Tab switches between them.

**Wall**: all workspaces at once in a slightly curved grid.

![Wall](screenshots/wall.webp)

**Slabs**: a stack, one behind the other, with the selected one in the middle of the screen.

![Slabs](screenshots/slabs.webp)

**Water**: the workspaces lie in a pond and a fishing hook pulls out the selected one.

![Water](screenshots/water.webp)

On the wall and in the slabs, going past the first or last workspace shows a pane with a plus. Opening it makes a new workspace there.

`D` closes all windows of the selected workspace. In the water, a fish takes care of that.

![Fish](screenshots/fish.webp)

## Island

The black island in the bar shows the workspaces as dots. It grows for a moment when the next song starts, and a click or `SUPER + E` folds out a media player.

![Island](screenshots/island.webp)

## More

| | |
| --- | --- |
| ![Neovim and a terminal](screenshots/windows.webp) | ![Launcher](screenshots/launcher.webp) |
| ![Lock screen](screenshots/lock.webp) | ![Volume popup](screenshots/volume.webp) |

## What's in here

| Path | What it is |
| --- | --- |
| `.config/hypr` | Hyprland (Lua config), hyprlock, hyprpaper, workspace overview, screenshots |
| `.config/waybar` | Bar, island with media player, popups for Bluetooth, sound and brightness, power menu |
| `.config/wofi` | App launcher |
| `.config/kitty` | Terminal |
| `.config/nvim` | Neovim with LSP, debugger and a colorscheme that uses the terminal's 16 colors |
| `.config/fastfetch` | System info when a terminal opens, redrawn to fit when the window is resized |
| `.local/share` | Dark theme for Nemo |
| `.bashrc` | Prompt, starts fastfetch |
| `wallpapers` | Wallpaper for the desktop and the lock screen |

## Keys

| Key | Action |
| --- | --- |
| `SUPER + Q` | Terminal |
| `SUPER + R` | Launcher |
| `SUPER + C` | Close window |
| `SUPER + V` | Float window |
| `SUPER + H/J/K/L` | Move focus |
| `SUPER + 1-0` | Go to workspace |
| `SUPER + SHIFT + 1-0` | Move window to workspace |
| `SUPER + S` | Scratchpad |
| `SUPER + W` | Workspace overview |
| `SUPER + E` | Media player |
| `SUPER + M` | Lock screen |
| Power button | Standby, restart or shut down |
| `Print` | Screenshot of an area or window |
| `SHIFT + Print` | Screenshot of the whole screen |

Touchpad, with three fingers: sideways switches workspaces, up opens the overview, down opens the media player.

In the overview:

| Key | Action |
| --- | --- |
| `H/J/K/L` or arrows | Select a workspace |
| `1-0` | Select by number |
| `Enter`, `Space` or `W` | Open it |
| `D` | Close all its windows |
| `Tab` | Next style |
| `Esc` | Go back |

## Install

On Arch Linux:

```sh
git clone https://github.com/nik0w4y/dotfiles.git
cd dotfiles
./install.sh
```

It installs the packages and copies the configs into your home folder. Files that would be replaced are moved to `~/dotfiles-backup-<date>` first. `./install.sh configs` skips the packages.

Neovim downloads its plugins on the first start. Language servers are not installed, each one is used as soon as its program is there.

### Change these for your machine

- **Keyboard**: `kb_layout` in `.config/hypr/hyprland.lua` is German.
- **Scale**: the monitor scale in `.config/hypr/hyprland.lua` is 1.33.
- **Battery and backlight**: `BAT0` and `AC` in `.config/waybar/config.jsonc`, `BAT0` in `.config/hypr/hyprlock.conf`, `intel_backlight` in `.config/waybar/osd/osd.sh`.
- **Lock screen**: Hyprland locks right after it starts, because my login manager logs in without a password. Remove the `hyprlock` line under AUTOSTART in `hyprland.lua` if you don't want that.
- **Power button**: by default the system shuts down as soon as it is pressed. For the menu, set `HandlePowerKey=ignore` in `/etc/systemd/logind.conf` and restart.
- **Language**: some texts in the bar, launcher and lock screen are in German.

## Credits

The wallpaper is a photo by Clay Banks on [Unsplash](https://unsplash.com/photos/u27Rrbs9Dwc).
