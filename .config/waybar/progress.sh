#!/bin/bash
# How much of the current song has played, as a class from p0 to p100 for style.css.
# Hidden for things without a length, like a live stream.
playerctl -p playerctld metadata --follow --format '{{position}} {{mpris:length}}' 2> /dev/null |
    awk '{
        line = "{\"text\": \"\"}"
        if ($2 > 0) {
            p = int($1 / $2 * 100 + 0.5)
            line = "{\"text\": \" \", \"class\": \"p" (p > 100 ? 100 : p) "\"}"
        }
        if (line != last) { print line; fflush(); last = line }
    }'
