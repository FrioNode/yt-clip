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

## 3GP video type (older feature phones)

Video format in Settings now offers **3gp**. YouTube serves no 3gp
streams, so picking it downloads the video as mp4 first, then converts
it automatically with ffmpeg to a `.3gp`: 176x144, H.263 video,
AAC audio. That plays on old feature phones and on newer phones too.
The mp4 is deleted after the conversion, so only the 3gp stays on disk
(a cyber customer comes once — no need to keep two versions of the
same video). If you ever want both, tick "Keep the MP4 alongside the
3GP" in Settings.

One limit: this machine's ffmpeg has no AMR audio encoder (decoder
only), so the 3gp uses AAC, not AMR. The very oldest AMR-only phones
would need a different ffmpeg build.

The one-shot watcher script `/home/frio/3gp-watch.sh` from Dec 6 is
superseded by this — no need to run it anymore.

## Windows version

Untouched, still on the Win11 VM at
`C:\Program Files\YT Clip Watcher\`. This Linux port is a separate copy;
changes here don't affect it.
