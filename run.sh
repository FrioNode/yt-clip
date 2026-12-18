#!/bin/sh
# Launch YT Clip Watcher on Linux.
# Run from the desktop launcher, or from a terminal:
#   ~/x/yt-clip-watcher/run.sh
# If DISPLAY / DBUS aren't set (e.g. launched over plain SSH), try to pick
# them up from the running Xfce session so the GUI and tray can start.
if [ -z "$DISPLAY" ] || [ -z "$DBUS_SESSION_BUS_ADDRESS" ]; then
    for pid in $(pgrep -u "$USER" xfce4-session 2>/dev/null); do
        env_file="/proc/$pid/environ"
        [ -r "$env_file" ] || continue
        if [ -z "$DISPLAY" ]; then
            DISPLAY=$(tr '\0' '\n' < "$env_file" | grep '^DISPLAY=' | cut -d= -f2-)
            export DISPLAY
        fi
        if [ -z "$DBUS_SESSION_BUS_ADDRESS" ]; then
            DBUS_SESSION_BUS_ADDRESS=$(tr '\0' '\n' < "$env_file" | grep '^DBUS_SESSION_BUS_ADDRESS=' | cut -d= -f2-)
            export DBUS_SESSION_BUS_ADDRESS
        fi
        [ -n "$DISPLAY" ] && [ -n "$DBUS_SESSION_BUS_ADDRESS" ] && break
    done
fi
cd "$(dirname "$0")" || exit 1
exec python3 -u yt_clip_watcher.py "$@"
