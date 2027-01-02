#!/bin/sh
# Launch YT Clip Watcher on the active desktop session display.
# Manual-start only (Benson, 2026-12-23): no autostart.
# Repairs 2026-12-25: launcher died silently (Gtk theme assertion abort,
# no log, duplicate instances). Now: session env taken from xfce4-session,
# single-instance guard, retry on early crash, log kept.
# Repair 2027-01-02: DISPLAY was hardcoded :0; when Benson is on RDP (:10)
# and :0 is only the LightDM greeter, restart crashed with X authorization
# error. Take DISPLAY/DBUS from xfce4-session, fall back to :0.
export XAUTHORITY="$HOME/.Xauthority"
DISPLAY=""
DBUS_SESSION_BUS_ADDRESS=""
for pid in $(pgrep -u "$USER" xfce4-session 2>/dev/null); do
    env_file="/proc/$pid/environ"
    [ -r "$env_file" ] || continue
    DISPLAY=$(tr '\0' '\n' < "$env_file" | grep '^DISPLAY=' | cut -d= -f2-)
    DBUS_SESSION_BUS_ADDRESS=$(tr '\0' '\n' < "$env_file" | grep '^DBUS_SESSION_BUS_ADDRESS=' | cut -d= -f2-)
    [ -n "$DISPLAY" ] && break
done
export DISPLAY="${DISPLAY:-:0}"
export DBUS_SESSION_BUS_ADDRESS
cd "$(dirname "$0")" || exit 1
# Single instance: a second launch does nothing.
if pgrep -u "$USER" -f "python3 -u yt_clip_watcher.py" >/dev/null 2>&1; then
    exit 0
fi
mkdir -p "$HOME/.cache"
attempt=0
while [ $attempt -lt 3 ]; do
    attempt=$((attempt + 1))
    start=$(date +%s)
    python3 -u yt_clip_watcher.py "$@" >>"$HOME/.cache/ytclip.log" 2>&1
    code=$?
    ran=$(( $(date +%s) - start ))
    # Clean quit, or ran long enough that a crash is a real exit: stop.
    if [ $code -eq 0 ] || [ $ran -ge 10 ]; then
        exit $code
    fi
    echo "ytclip: early crash (exit $code after ${ran}s), retry $attempt" >>"$HOME/.cache/ytclip.log"
    sleep 2
done
exit $code
