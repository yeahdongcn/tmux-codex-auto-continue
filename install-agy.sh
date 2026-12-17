#!/bin/sh
# Install the optional agy watcher from this checkout without calling tmux.
set -eu
umask 077

case "$#:${1:-}" in
    0:) action=install ;;
    1:--uninstall) action=uninstall ;;
    1:-h|1:--help) echo 'Usage: install-agy.sh [--uninstall]'; exit 0 ;;
    *) echo 'Usage: install-agy.sh [--uninstall]' >&2; exit 2 ;;
esac

script="$HOME/.local/bin/tmux-agy-auto-continue"
config=$(readlink -f "$HOME/.tmux.conf")
source_file="$(dirname "$0")/bin/tmux-agy-auto-continue"
block=''
if [ "$action" = install ]; then
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else "Python 3.10+ required")'
    block=$(cat <<'TMUX'
# >>> tmux-agy-auto-continue >>>
set -goq @agy-auto-continue on
run-shell -b 'umask 077; mkdir -p "$HOME/.cache" && exec "$HOME/.local/bin/tmux-agy-auto-continue" --socket #{q:socket_path} >> "$HOME/.cache/tmux-agy-auto-continue.log" 2>&1'
# <<< tmux-agy-auto-continue <<<
TMUX
)
fi

# Replace the block in place so later user overrides retain their precedence.
input="$config"
if [ ! -e "$input" ]; then input=/dev/null; fi
tmp=$(mktemp "$config.XXXXXX")
trap 'rm -f "$tmp"' EXIT HUP INT TERM
if ! awk -v block="$block" '
    $0 == "# >>> tmux-agy-auto-continue >>>" {
        if (seen) exit 1
        seen = managed = 1
        if (block) print block
        next
    }
    $0 == "# <<< tmux-agy-auto-continue <<<" {
        if (!managed) exit 1
        managed = 0
        next
    }
    !managed { print }
    END {
        if (managed) exit 1
        if (!seen && block) print block
    }
' "$input" > "$tmp"; then
    echo "Cannot safely update the agy block in $config" >&2
    exit 1
fi

if [ "$action" = install ]; then
    install -D -m 0755 "$source_file" "$script"
fi
if ! cmp -s "$tmp" "$input"; then
    if [ -e "$config" ]; then chmod --reference="$config" "$tmp"; fi
    mv "$tmp" "$config"
fi
if [ "$action" = uninstall ]; then
    rm -f "$script"
    echo "Removed agy autostart and $script"
else
    echo "Installed $script and enabled agy autostart for future tmux servers."
fi
echo 'Running tmux servers and watchers were left unchanged.'
