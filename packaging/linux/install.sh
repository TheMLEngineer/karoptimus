#!/bin/sh
# Installs KarOptimus for you alone: into ~/.local/opt/karoptimus, with its K in the app grid and in the dock.
# Nothing is downloaded, nothing needs root, and uninstall.sh takes all of it away again.
set -eu

APP_ID=com.karoptimus.app
MARK=X-KarOptimus-Entry=true

say() { printf '%s\n' "$*"; }
stop() { printf 'KarOptimus: %s\n' "$*" >&2; exit 1; }

# Is a program from this folder at work right now?
running() {
    ls -l /proc/[0-9]*/exe 2> /dev/null | grep -qF -- "-> $1/"
}

# The same text that karoptimus/engine/desktop_entry.py writes. tests/test_desktop_entry.py compares them.
entry() {
    plain=$(printf '%s' "$1" | sed 's/\\/\\\\/g')
    quoted=$(printf '%s' "$1" | sed -e 's/[\\"`$]/\\&/g' -e 's/\\/\\\\/g')
    printf '%s\n' '[Desktop Entry]' 'Type=Application' 'Name=KarOptimus' \
        'Comment=Test your machine. Before you trust its AI.' "Exec=\"$quoted\" %U" "TryExec=$plain" "Icon=$APP_ID" \
        'Terminal=false' 'Categories=Utility;' "StartupWMClass=$APP_ID" "$MARK"
}

# Whole or not at all.
place() {
    mkdir -p -- "$(dirname -- "$2")"
    cp -- "$1" "$2.new"
    chmod 644 "$2.new"
    mv -f -- "$2.new" "$2"
}

main() {
    [ "$(id -u)" -ne 0 ] || stop "please run this as yourself and not as root. It only writes into your own folders."
    case ${HOME:-} in /*) ;; *) stop "your home folder is not known." ;; esac
    here=$(cd -- "$(dirname -- "$0")" && pwd -P)
    target=$HOME/.local/opt/karoptimus
    command=$HOME/.local/bin/karoptimus
    case ${XDG_DATA_HOME:-} in /*) data=$XDG_DATA_HOME ;; *) data=$HOME/.local/share ;; esac
    case $target in *%* | *'
'* | *'	'*) stop "a desktop entry can't name a folder like $target" ;; esac
    [ -x "$here/karoptimus" ] && [ -d "$here/site-packages" ] ||
        stop "this script belongs beside the program. Unpack the whole archive and start it there."

    if [ ! -e "$target" ] && [ -d "$target.old" ]; then     # an earlier try was cut off in the middle
        mv -- "$target.old" "$target"
    fi
    if [ -d "$target" ] && [ "$(cd -- "$target" && pwd -P)" = "$here" ]; then
        say "KarOptimus lies in its place already."
    else
        [ ! -L "$target" ] || stop "$target is a link. Remove it first."
        if [ -e "$target" ]; then
            [ -x "$target/karoptimus" ] && [ -f "$target/uninstall.sh" ] ||
                stop "$target is there already and isn't from KarOptimus. Nothing was changed."
            ! running "$(cd -- "$target" && pwd -P)" || stop "KarOptimus is open. Close it first, then try again."
        fi
        mkdir -p -- "$(dirname -- "$target")"
        rm -rf -- "$target.new"
        trap 'rm -rf -- "$target.new"' EXIT
        trap 'exit 1' HUP INT TERM
        say "Copying KarOptimus to $target"
        cp -a -- "$here" "$target.new" || stop "the copy failed. Is there enough room on the drive?"
        rm -rf -- "$target.old"
        [ ! -e "$target" ] || mv -- "$target" "$target.old"
        mv -- "$target.new" "$target"
        rm -rf -- "$target.old"
    fi

    for icon in "$target"/share/icons/hicolor/*/apps/"$APP_ID".*; do
        place "$icon" "$data/icons/hicolor/${icon#"$target"/share/icons/hicolor/}"
    done
    touch -c -- "$data/icons/hicolor"
    mkdir -p -- "$data/applications"
    [ ! -L "$data/applications/$APP_ID.desktop" ] || rm -f -- "$data/applications/$APP_ID.desktop"
    entry "$target/karoptimus" > "$data/applications/$APP_ID.desktop.new"
    mv -f -- "$data/applications/$APP_ID.desktop.new" "$data/applications/$APP_ID.desktop"
    if command -v update-desktop-database > /dev/null; then
        update-desktop-database -q "$data/applications" 2> /dev/null || :
    fi
    if [ -f "$data/icons/hicolor/icon-theme.cache" ] && command -v gtk-update-icon-cache > /dev/null; then
        gtk-update-icon-cache -q -f -t "$data/icons/hicolor" 2> /dev/null || :
    fi

    mkdir -p -- "$(dirname -- "$command")"
    if [ -L "$command" ] && [ "$(readlink -- "$command")" = "$target/karoptimus" ]; then
        :
    elif [ -e "$command" ] || [ -L "$command" ]; then
        say "There is another $command already. It stays as it is."
    else
        ln -s -- "$target/karoptimus" "$command"
    fi

    say "KarOptimus is installed. Open it from your apps."
    [ "$here" = "$target" ] || say "You can delete the unpacked folder and the archive now."
    say "To remove it again: $target/uninstall.sh"
}

main "$@"
