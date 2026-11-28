# YT Clip Watcher — Linux port

Benson's clipboard → YouTube downloader, ported from the Windows build
(`deepseek_python_ef1.py`, built 2026-11-26 on the Win11 VM). Same app,
same behaviour: copy a YouTube link, a popup asks Audio or Video, it
downloads with yt-dlp (+ ffmpeg for video merging). Playlist links are
blocked by default.

## Run it

Click **YT Clip Watcher** in the app menu, or from a terminal:

```sh
~/x/yt-clip-watcher/run.sh
```

No autostart: start it by hand when you want it, same as the other
utilities on this machine (CopyQ, Flameshot, Telegram are the exceptions).

## Where things live

- App: `~/x/yt-clip-watcher/` (this repo)
- Settings: `~/.config/yt-clip-watcher/settings.json`
  (created on first run; edit folders/formats in the app's Settings ⚙)
- Audio downloads: `~/Music/YT Clip Watcher/Audio/`
- Video downloads: `~/Videos/YT Clip Watcher/Video/`
- yt-dlp: `~/.local/bin/yt-dlp` (2026.11.23 — old versions get HTTP 403
  from YouTube, keep this one current: `yt-dlp -U`)
- ffmpeg: system `/usr/bin/ffmpeg`

## Dependencies (Debian 13, all via apt)

```sh
sudo apt install python3-tk ffmpeg xclip \
    python3-pyperclip python3-pil python3-pystray python3-xlib
```

Plus the yt-dlp binary above. No PyInstaller / frozen build on Linux —
plain Python, so a fix is just editing `yt_clip_watcher.py` and
relaunching. Tray icon needs the Xfce panel's AppIndicator support
(`libayatana-appindicator3`, already installed); if the tray ever fails,
the app still runs — it falls back to a small on-screen indicator window.

## Windows version

Untouched, still on the Win11 VM at
`C:\Program Files\YT Clip Watcher\`. This Linux port is a separate copy;
changes here don't affect it.
