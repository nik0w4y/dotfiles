#
# ~/.bashrc
#

# If not running interactively, don't do anything
[[ $- != *i* ]] && return

alias ls='ls --color=auto'
alias grep='grep --color=auto'
PS1='\[\e[1;35m\]\u\[\e[0;2m\]@\[\e[0;36m\]\h\[\e[0m\] \[\e[1;34m\]\w\[\e[0m\] \[\e[32m\]❯\[\e[0m\] '
export PATH="$HOME/.local/bin:$PATH"
. ~/.config/fastfetch/start.bash
