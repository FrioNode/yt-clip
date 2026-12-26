# YT Clip Watcher

cross platform youtube downloader: just copy the link and wait

Copy a YouTube link anywhere. A popup asks **Audio** or **Video**, and it
downloads with yt-dlp (+ ffmpeg for video merging / 3GP conversion).
Approved downloads queue up and run 2 at a time; failures retry, and
links that need sign-in (bot wall, age gate, members-only, private) are
dropped immediately with a notification instead of retrying forever.
Playlist links warn first. Manual-start only — no autostart.

## Install — Windows

**Main method — download from Releases:** grab `YT-Clip-Watcher.msi`
or `YT-Clip-Watcher-Setup.exe` from the
[Releases page](https://github.com/FrioNode/yt-clip/releases) and run it.
It installs to `C:\Program Files\YTClipWatcher` with a Start Menu
shortcut and an uninstaller. yt-dlp and ffmpeg are bundled — nothing
else to install. Launch it from the Start Menu, then copy a YouTube link.

**Alternative — from source:** install Python 3.12+, Git, and yt-dlp +
ffmpeg on PATH, then clone this repo and run it:

```bat
git clone https://github.com/FrioNode/yt-clip.git
cd yt-clip
pip install pyperclip pillow pystray
run.bat
```

Settings: `%APPDATA%\YTClipWatcher\settings.json`
Downloads default to `Music\YTClipWatcher\Audio` and
`Videos\YTClipWatcher\Video` in your user folder.

## Install — Linux

No binary — plain Python from a clone of this repo:

```sh
git clone https://github.com/FrioNode/yt-clip.git
cd yt-clip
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
Downloads default to `~/Music/YTClipWatcher/Audio/` and
`~/Videos/YTClipWatcher/Video/`.

## 3GP video type (older feature phones)

Video format in Settings offers **3gp**. YouTube serves no 3gp streams,
so it downloads mp4 first, then converts with ffmpeg to `.3gp`
(176x144, H.263 video, AAC audio). The mp4 is deleted after conversion
unless "Keep the MP4 alongside the 3GP" is ticked in Settings.

## Building the Windows installers (alternative method)

Clone the repo first (`git clone https://github.com/FrioNode/yt-clip.git`,
then `cd yt-clip`). On Windows with Python 3.12, PyInstaller, Inno
Setup 6 and WiX:

```bat
pip install pyinstaller pyperclip pillow pystray
pyinstaller --onedir --noconsole --noconfirm --name YT-Clip-Watcher ^
    --icon assets\icon.ico ^
    --add-data assets\icon.png;assets --add-data assets\icon.ico;assets ^
    --add-binary yt-dlp.exe;. --add-binary ffmpeg.exe;. yt_clip_watcher.py
ISCC installer\YT-Clip-Watcher.iss
wix build installer\YT-Clip-Watcher.wxs -o YT-Clip-Watcher.msi
```

(yt-dlp.exe and ffmpeg.exe sit next to the script before building.)
