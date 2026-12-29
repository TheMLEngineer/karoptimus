#!/bin/sh
# Takes away everything that install.sh put on this computer.
#
#   uninstall.sh                 removes the app. Your reports, settings and downloaded AI models stay
#   uninstall.sh --everything    removes those too
set -eu

APP_ID=com.karoptimus.app
MARK=X-KarOptimus-Entry=true
TIMER_MARK='# written by karoptimus schedule'

say() { printf '%s\n' "$*"; }
stop() { printf 'KarOptimus: %s\n' "$*" >&2; exit 1; }

running() {
    ls -l /proc/[0-9]*/exe 2> /dev/null | grep -qF -- "-> $1/"
}

main() {
    everything=
    case ${1:-} in
        '') ;;
        --everything) everything=yes ;;
        *) stop "I only know --everything." ;;
    esac
    [ "$(id -u)" -ne 0 ] || stop "please run this as yourself and not as root."
    case ${HOME:-} in /*) ;; *) stop "your home folder is not known." ;; esac
    cd /        # the folder of this script is about to go
    target=$HOME/.local/opt/karoptimus
    command=$HOME/.local/bin/karoptimus
    case ${XDG_DATA_HOME:-} in /*) data=$XDG_DATA_HOME ;; *) data=$HOME/.local/share ;; esac
    case ${XDG_CONFIG_HOME:-} in /*) config=$XDG_CONFIG_HOME ;; *) config=$HOME/.config ;; esac
    case ${XDG_STATE_HOME:-} in /*) state=$XDG_STATE_HOME ;; *) state=$HOME/.local/state ;; esac
    case ${XDG_CACHE_HOME:-} in /*) cache=$XDG_CACHE_HOME ;; *) cache=$HOME/.cache ;; esac

    if [ -d "$target" ] && [ ! -L "$target" ]; then
        [ -x "$target/karoptimus" ] && [ -f "$target/uninstall.sh" ] || stop "$target isn't from KarOptimus."
        ! running "$(cd -- "$target" && pwd -P)" || stop "KarOptimus is open. Close it first, then try again."
    fi

    # The checks that start by themselves would find nothing to start any more.
    gone=
    for service in "$config"/systemd/user/karoptimus-schedule-*.service; do
        [ -f "$service" ] && grep -qxF "$TIMER_MARK" "$service" && grep -qF "$target/" "$service" || continue
        timer=${service%.service}.timer
        ! command -v systemctl > /dev/null ||
            systemctl --user disable --now "$(basename -- "$timer")" > /dev/null 2>&1 || :
        rm -f -- "$timer" "$service"
        gone=yes
    done
    if [ -n "$gone" ]; then
        rm -f -- "$state/karoptimus/schedule.json"
        ! command -v systemctl > /dev/null || systemctl --user daemon-reload > /dev/null 2>&1 || :
    fi

    if [ -L "$command" ] && [ "$(readlink -- "$command")" = "$target/karoptimus" ]; then
        rm -f -- "$command"
    fi
    entry=$data/applications/$APP_ID.desktop
    ours=$(printf '%s' "TryExec=$target/karoptimus" | sed 's/\\/\\\\/g')
    if [ -f "$entry" ] && grep -qxF -- "$MARK" "$entry" && grep -qxF -- "$ours" "$entry"; then
        rm -f -- "$entry"
    fi
    if [ ! -e "$entry" ]; then      # else another copy of the app still shows its K
        for icon in "$data"/icons/hicolor/*/apps/"$APP_ID".png "$data"/icons/hicolor/scalable/apps/"$APP_ID".svg; do
            [ ! -f "$icon" ] || rm -f -- "$icon"
        done
        [ ! -d "$data/icons/hicolor" ] || touch -c -- "$data/icons/hicolor"
        if [ -f "$data/icons/hicolor/icon-theme.cache" ] && command -v gtk-update-icon-cache > /dev/null; then
            gtk-update-icon-cache -q -f -t "$data/icons/hicolor" 2> /dev/null || :
        fi
    fi
    if [ -d "$data/applications" ] && command -v update-desktop-database > /dev/null; then
        update-desktop-database -q "$data/applications" 2> /dev/null || :
    fi
    [ -L "$target" ] || rm -rf -- "$target" "$target.old" "$target.new"
    # The frame of the window makes a folder for itself. It goes if nothing is in it.
    rmdir -- "$data/$APP_ID/data" "$data/$APP_ID" "$cache/$APP_ID" 2> /dev/null || :
    say "KarOptimus is removed."

    for folder in "$state/karoptimus" "$cache/karoptimus"; do
        [ -d "$folder" ] && [ ! -L "$folder" ] || continue
        size=$(du -sh -- "$folder" 2> /dev/null | cut -f 1)
        if [ -n "$everything" ]; then
            rm -rf -- "$folder"
            say "Deleted: $folder ($size)"
        else
            say "Still here: $folder ($size)"
            left=yes
        fi
    done
    [ -z "${left:-}" ] || say "These are your reports, settings and AI models. Delete the folders if you don't need them."
}

main "$@"
