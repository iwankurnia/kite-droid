#!/bin/sh
# Puts kite-droid under a folder of your choice, or takes it away again. It needs no root for the default
# place. The packages of the distributions are laid out by this script too.
#
#   install.sh [--prefix DIR]            default: ~/.local
#   install.sh [--without-microg]        leave microG out, where the archive has it
#   install.sh [--prefix DIR] --remove   your apps, their data and Android stay
set -eu

usage() {
    echo "usage: install.sh [--prefix DIR] [--remove] [--without-microg] [--destdir DIR] [--zsh-dir DIR]" >&2
    exit 2
}

here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
prefix="${HOME:-}/.local"
destdir=
zsh=share/zsh/site-functions
remove=
microg=yes
while [ $# -gt 0 ]; do
    case "$1" in
        --prefix) [ $# -gt 1 ] || usage; prefix=$2; shift 2 ;;
        --destdir) [ $# -gt 1 ] || usage; destdir=$2; shift 2 ;;
        --zsh-dir) [ $# -gt 1 ] || usage; zsh=$2; shift 2 ;;
        --remove) remove=yes; shift ;;
        --without-microg) microg=; shift ;;
        *) usage ;;
    esac
done
case "$prefix" in
    /*) ;;
    *) echo "install.sh: --prefix takes a full path" >&2; exit 2 ;;
esac

root="$destdir$prefix"
lib="$root/lib/kite-droid"
doc="$root/share/doc/kite-droid"
unit="$root/lib/systemd/user"
bash_file="$root/share/bash-completion/completions/kite-droid"
zsh_file="$root/$zsh/_kite-droid"
fish_file="$root/share/fish/vendor_completions.d/kite-droid.fish"

if [ -n "$remove" ]; then
    [ -L "$root/bin/kite-droid" ] && rm -f "$root/bin/kite-droid"
    rm -rf "$lib" "$doc"
    rm -f "$unit/kite-droidd.service" "$unit/kite-droidd.socket" "$bash_file" "$zsh_file" "$fish_file"
    echo "kite-droid is removed. Your apps, their data and the fetched Android stay in"
    echo "\$HOME/.local/share/kite-droid; delete it, with .config/kite-droid and .local/state/kite-droid,"
    echo "to free the room."
    exit 0
fi

mkdir -p "$lib" "$doc" "$unit" "$root/bin" "$(dirname "$bash_file")" "$(dirname "$zsh_file")" \
    "$(dirname "$fish_file")"
cp -R "$here/lib/." "$lib/"
if [ -n "$microg" ] && [ -d "$here/microg" ]; then
    mkdir -p "$lib/microg"
    cp "$here/microg/"* "$lib/microg/"
fi
cp -R "$here/doc/." "$doc/"
ln -sfn ../lib/kite-droid/host/kite-droid "$root/bin/kite-droid"
sed "s|/usr/lib/kite-droid|$prefix/lib/kite-droid|" "$here/systemd/kite-droidd.service" \
    >"$unit/kite-droidd.service"
cp "$here/systemd/kite-droidd.socket" "$unit/kite-droidd.socket"
cp "$here/completions/kite-droid.bash" "$bash_file"
cp "$here/completions/_kite-droid" "$zsh_file"
cp "$here/completions/kite-droid.fish" "$fish_file"
