# fish completion for kite-droid
set -l commands run stop logs install remove list info setup remove-android doctor settings
complete -c kite-droid -n "not __fish_seen_subcommand_from $commands" -f -a "$commands"
set -l data $XDG_DATA_HOME
test -n "$data"; or set data $HOME/.local/share
complete -c kite-droid -n "__fish_seen_subcommand_from run stop logs remove info settings" -f \
    -a "(command ls $data/kite-droid/apps 2>/dev/null)"
