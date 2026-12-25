# YT Clip Watcher

cross platform youtube downloader: just copy the link and wait

Copy a YouTube link anywhere. A popup asks **Audio** or **Video**, and it
downloads with yt-dlp (+ ffmpeg for video merging / 3GP conversion).
Approved downloads queue up and run 2 at a time; failures retry, and
links that need sign-in (bot wall, age gate, members-only, private) are
dropped immediately with a notification instead of retrying forever.
Playlist links warn first. Manual-start only — no autostart.

## Install — Windows

**Installer (recommended):** run `YT-Clip-Watcher-Setup.exe` or
`YT-Clip-Watcher.msi`. It installs to `C:\Program Files\YT Clip Watcher`
with a Start Menu shortcut and an uninstaller. yt-dlp and ffmpeg are
bundled — nothing else to install. Launch it from the Start Menu, then
copy a YouTube link.

**From source:** install Python 3.12+ and yt-dlp + ffmpeg on PATH, then:

```bat
pip install pyperclip pillow pystray
run.bat
```

Settings: `%APPDATA%\YT Clip Watcher\settings.json`
Downloads default to `Music\YT Clip Watcher\Audio` and
`Videos\YT Clip Watcher\Video` in your user folder.

## Install — Linux

```sh
sudo apt install python3-tk ffmpeg xclip \
    python3-pyperclip python3-pil python3-pystray python3-xlib
# yt-dlp binary (keep current, old versions get HTTP 403 from YouTube):
mkdir -p ~/.local/bin
curl -L https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp \
    -o ~/.local/bin/yt-dlp && chmod +x ~/.local/bin/yt-dlp
./run.sh
```

No frozen build on Linux — plain Python, a fix is editing
`yt_clip_watcher.py` and relaunching. `run.sh` forces the console
display, guards against duplicate instances, retries early crashes,
and logs to `~/.cache/ytclip.log`.

Settings: `~/.config/yt-clip-watcher/settings.json`
Downloads default to `~/Music/YT Clip Watcher/Audio/` and
`~/Videos/YT Clip Watcher/Video/`.

## 3GP video type (older feature phones)

Video format in Settings offers **3gp**. YouTube serves no 3gp streams,
so it downloads mp4 first, then converts with ffmpeg to `.3gp`
(176x144, H.263 video, AAC audio). The mp4 is deleted after conversion
unless "Keep the MP4 alongside the 3GP" is ticked in Settings.

## Building the Windows installers

On Windows with Python 3.12, PyInstaller, Inno Setup 6 and WiX:

```bat
pip install pyinstaller pyperclip pillow pystray
pyinstaller --onedir --noconsole --noconfirm --name YT-Clip-Watcher ^
    --add-binary yt-dlp.exe;. --add-binary ffmpeg.exe;. yt_clip_watcher.py
ISCC installer\YT-Clip-Watcher.iss
wix build installer\YT-Clip-Watcher.wxs -o YT-Clip-Watcher.msi
```

(yt-dlp.exe and ffmpeg.exe sit next to the script before building.)
