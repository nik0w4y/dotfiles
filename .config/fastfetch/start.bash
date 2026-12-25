# Sourced by ~/.bashrc: fastfetch that fits into the window.
_ff_show() {
    # lines that are too long end in … and do not wrap
    fastfetch --pipe false | awk -v max="$COLUMNS" '{
        out = ""; n = 0; rest = $0; plain = $0
        gsub(/\033\[[0-9;?]*[A-Za-z]/, "", plain)
        sub(/ +$/, "", plain)
        if (length(plain) <= max) { print; next }
        while (rest != "" && n < max - 1) {
            if (match(rest, /^\033\[[0-9;?]*[A-Za-z]/)) {
                out = out substr(rest, 1, RLENGTH); rest = substr(rest, RLENGTH + 1)
            } else { out = out substr(rest, 1, 1); rest = substr(rest, 2); n++ }
        }
        print out "\033[m…"
    }'
}

# Draws it again when the window changes its size, until the first command is run.
_ff_resize() {
    [ "$_ff_fresh" = 1 ] || { trap - WINCH; return; }
    local size
    size=$(stty size < /dev/tty) || return
    [ "$size" = "$_ff_size" ] && return
    _ff_size=$size
    LINES=${size% *} COLUMNS=${size#* }
    printf '\033[H\033[2J\033[3J'
    _ff_show
    # The terminal answers this with \e[0n, which is bound below to draw the prompt
    # again, with what is already typed.
    printf '\033[5n'
}

if [ -t 1 ]; then
    read -r LINES COLUMNS < <(stty size < /dev/tty)
    _ff_size="$LINES $COLUMNS"
    _ff_fresh=1
    PS0='${_ff_off[_ff_fresh=0]}'"$PS0"
    bind '"\e[0n": redraw-current-line'
    trap _ff_resize WINCH
    _ff_show
fi
