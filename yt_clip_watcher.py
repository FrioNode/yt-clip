# ============================================
# YT CLIP WATCHER - CROSS PLATFORM
# cross platform youtube downloader: just copy the link and wait
# ============================================
# Windows and Linux, one file.
#   - settings: %APPDATA%\YTClipWatcher\settings.json on Windows,
#     ~/.config/yt-clip-watcher/settings.json on Linux
#   - downloads default to ~/Music/YTClipWatcher/Audio and
#     ~/Videos/YTClipWatcher/Video
#   - Windows installer bundles yt-dlp.exe + ffmpeg.exe next to the exe
#     (resolved via sys._MEIPASS when frozen); Linux uses system yt-dlp
#     (~/.local/bin/yt-dlp) and ffmpeg
#   - clipboard via pyperclip, tray via pystray
# Linux: run straight with python3 (run.sh). Windows: installer, or
# python yt_clip_watcher.py (run.bat).
# ============================================

import shutil
import pyperclip
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from threading import Thread
import time
import sys
import os
import json
import threading
import re
import tempfile
import glob
from queue import Queue, Empty

UI_FONT = "Segoe UI" if sys.platform == "win32" else "DejaVu Sans"

# pystray / PIL (for tray icon)
try:
    import pystray
    from PIL import Image, ImageDraw
    TRAY_AVAILABLE = True
except ImportError:
    TRAY_AVAILABLE = False

# ============================================
# PATHS AND SETTINGS
# ============================================

IS_WINDOWS = sys.platform == "win32"
# Frozen (PyInstaller): helpers ship in sys._MEIPASS / next to the exe.
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
    _bundle_dir = getattr(sys, "_MEIPASS", BASE_DIR)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    _bundle_dir = BASE_DIR
if IS_WINDOWS:
    _config_dir = os.path.join(
        os.environ.get("APPDATA") or os.path.expanduser("~"), "YTClipWatcher")
else:
    _config_dir = os.environ.get("XDG_CONFIG_HOME") or os.path.join(
        os.path.expanduser("~"), ".config")
    _config_dir = os.path.join(_config_dir, "yt-clip-watcher")
os.makedirs(_config_dir, exist_ok=True)
SETTINGS_FILE = os.path.join(_config_dir, "settings.json")
_home = os.path.expanduser("~")
_audio_default = os.path.join(_home, "Music", "YTClipWatcher", "Audio")
_video_default = os.path.join(_home, "Videos", "YTClipWatcher", "Video")

DEFAULT_SETTINGS = {
    "audio_dir": _audio_default,
    "video_dir": _video_default,
    "ytdlp_path": "yt-dlp",
    "auto_close_seconds": 30,
    "audio_format": "mp3",
    "video_format": "mp4",
    "video_quality": "720p",
    "keep_mp4_with_3gp": False,
    "popup_x": None,
    "popup_y": None,
    "warn_playlists": True,
}

def load_settings():
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r") as f:
                data = json.load(f)
            for k, v in DEFAULT_SETTINGS.items():
                data.setdefault(k, v)
            return data
        except Exception:
            pass
    return dict(DEFAULT_SETTINGS)

def save_settings(s):
    with open(SETTINGS_FILE, "w") as f:
        json.dump(s, f, indent=2)

settings = load_settings()

# ============================================
# GLOBAL STATE
# ============================================

last_link = ""
link_queue = []
popup_open = False
active_downloads = []
download_cancel = False
convert_lock = threading.Lock()  # one 3GP conversion at a time

# Approved downloads queue here and run a few at a time. Before this,
# every approval spawned its own thread: copy 10 links and 10 yt-dlp
# runs fought over bandwidth/CPU, most failed silently (return code
# was never checked), and nothing told the user (2026-12-18).
MAX_PARALLEL_DOWNLOADS = 2
download_queue = Queue()
_workers_started = False
_workers_lock = threading.Lock()
job_stats = {"queued": 0, "active": 0, "done": 0, "failed": 0}

# Failures no retry can fix: the link needs a signed-in session (bot wall,
# age gate, members-only) or is gone/private. Retrying these three times
# just wastes minutes and bandwidth (2026-12-23: 9JqtHKqBRHY bot-walled).
# Matched against yt-dlp stderr, lowercased. First hit wins; the label is
# what the notification says.
PERMANENT_FAILURES = [
    ("sign in to confirm", "needs sign-in"),
    ("not a bot", "needs sign-in"),
    ("confirm your age", "age-restricted, needs sign-in"),
    ("age-restricted", "age-restricted, needs sign-in"),
    ("join this channel", "members-only"),
    ("members-only", "members-only"),
    ("private video", "private video"),
    ("video unavailable", "video unavailable"),
    ("removed by the uploader", "removed by uploader"),
    ("account associated with this video has been terminated", "channel terminated"),
    ("blocked it in your country", "blocked in this country"),
    ("not available in your country", "blocked in this country"),
]

def _permanent_reason(stderr_text):
    low = (stderr_text or "").lower()
    for needle, label in PERMANENT_FAILURES:
        if needle in low:
            return label
    return None
job_stats_lock = threading.Lock()

def _notify(title, body):
    if IS_WINDOWS:
        # pystray balloon/toast; notify-send does not exist here.
        try:
            if _tray_icon is not None:
                _tray_icon.notify(body, title)
        except Exception:
            pass
        return
    ns = shutil.which("notify-send")
    if ns:
        try:
            subprocess.run([ns, "-a", "ytclip", title, body],
                           capture_output=True, timeout=10)
        except Exception:
            pass

_failure_popup_count = 0

def show_failure_popup(link, reason):
    """Visible popup for a dropped/failed download (Benson 2027-01-02).

    notify-send alone was silence in practice: sign-in/bot-check drops
    vanished with no sign anything happened. This dialog stays until
    dismissed, is not modal, and never blocks the download queue.
    Must run on the Tk main thread (call via root.after from workers).
    """
    global _failure_popup_count
    if root is None:
        return
    try:
        win = tk.Toplevel(root)
    except Exception:
        return
    _apply_window_icon(win)
    sign_in = "sign-in" in reason
    win.title("ytclip: sign-in required" if sign_in else "ytclip: download failed")
    win.configure(bg="#181818")
    win.attributes("-topmost", True)
    win.resizable(False, False)
    w, h = 480, 210
    _failure_popup_count += 1
    offset = ((_failure_popup_count - 1) % 5) * 28
    win.update_idletasks()
    x = (win.winfo_screenwidth() // 2) - (w // 2) + offset
    y = (win.winfo_screenheight() // 2) - (h // 2) + offset
    win.geometry(f"{w}x{h}+{x}+{y}")

    heading = ("\u26a0 Sign-in required \u2014 download skipped" if sign_in
               else "\u26a0 Download failed \u2014 skipped")
    tk.Label(win, text=heading, font=(UI_FONT, 12, "bold"),
             fg="#ffaa00", bg="#181818").pack(padx=20, pady=(18, 8), anchor="w")
    detail = ("YouTube wants a signed-in session for this link "
              "(bot-check / age gate). ytclip has no cookies, so it "
              "cannot download it." if sign_in else
              f"Reason: {reason}. The link was skipped.")
    tk.Label(win, text=detail, font=(UI_FONT, 9), fg="#cccccc",
             bg="#181818", wraplength=w - 40, justify="left").pack(
                 padx=20, anchor="w")
    link_box = tk.Entry(win, font=(UI_FONT, 8), bg="#222222",
                        fg="#88ccff", relief="flat")
    link_box.insert(0, link)
    link_box.configure(state="readonly")
    link_box.pack(fill="x", padx=20, pady=(12, 14))
    tk.Button(win, text="OK", font=(UI_FONT, 10, "bold"), bg="#ffaa00",
              fg="#000000", relief="flat", padx=28, pady=6,
              command=win.destroy).pack()
    win.lift()
    win.focus_force()

def _failure_popup_async(link, reason):
    """Schedule the popup on the Tk thread from a download worker."""
    if root is None:
        return
    try:
        root.after(0, lambda l=link, r=reason: show_failure_popup(l, r))
    except Exception:
        pass

settings_window_open = False
_tray_icon = None  # set by run_tray(); used for Windows notifications
root = None  # Will be initialized later

# ============================================
# HELPER FUNCTIONS
# ============================================

def truncate_url(url, max_len=55):
    return url if len(url) <= max_len else url[:max_len - 3] + "..."

def _bundled(name):
    """Path to a helper shipped inside the app bundle, or None.
    Checks the PyInstaller bundle dir and the exe's own folder."""
    names = [name + ".exe", name] if IS_WINDOWS else [name]
    for d in (_bundle_dir, BASE_DIR):
        for n in names:
            p = os.path.join(d, n)
            if os.path.exists(p):
                return p
    return None

def _asset_path(name):
    """Path to a shipped asset (icon), frozen or from source, or None."""
    for d in (_bundle_dir, BASE_DIR):
        for sub in ("assets", os.path.join("_internal", "assets"), ""):
            p = os.path.join(d, sub, name) if sub else os.path.join(d, name)
            if os.path.exists(p):
                return p
    return None

def _apply_window_icon(win):
    """Set the app icon on a window; silently keep the default if absent."""
    try:
        ico = _asset_path("icon.ico")
        if IS_WINDOWS and ico:
            win.iconbitmap(ico)
            return
        png = _asset_path("icon.png")
        if png:
            photo = tk.PhotoImage(file=png)
            win._icon_photo = photo  # keep a reference or Tk drops it
            win.iconphoto(True, photo)
    except Exception:
        pass

def get_ytdlp():
    # A path the user picked in Settings wins if it exists.
    configured = settings.get("ytdlp_path", "yt-dlp")
    if configured and configured != "yt-dlp" and os.path.exists(configured):
        return configured
    bundled = _bundled("yt-dlp")
    if bundled:
        return bundled
    found = shutil.which("yt-dlp")
    if found:
        return found
    # Launched over SSH / from a bare session, PATH may lack ~/.local/bin
    # where yt-dlp lives; every download then fails "not found"
    # (2026-12-18, whole queue lost). Check the known location directly.
    if not IS_WINDOWS:
        local = os.path.join(os.path.expanduser("~"), ".local", "bin", "yt-dlp")
        if os.path.exists(local):
            return local
    return configured

def get_node():
    """Node binary for yt-dlp's JS challenge solver, or None.
    Without a JS runtime YouTube extraction degrades and downloads
    die with HTTP 403 (2026-12-18: several per batch)."""
    bundled = _bundled("node")
    if bundled:
        return bundled
    found = shutil.which("node")
    if found:
        return found
    if IS_WINDOWS:
        for cand in (os.path.join(os.environ.get("ProgramFiles", ""), "nodejs", "node.exe"),
                     os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "nodejs", "node.exe")):
            if cand and os.path.exists(cand):
                return cand
        return None
    candidates = sorted(glob.glob(os.path.join(
        os.path.expanduser("~"), ".local", "node-*", "bin", "node")))
    return candidates[-1] if candidates else None

def get_ffmpeg():
    """Path to a bundled ffmpeg, else the system one, else None (yt-dlp uses PATH)."""
    bundled = _bundled("ffmpeg")
    if bundled:
        return bundled
    return shutil.which("ffmpeg")

def get_audio_dir():
    d = settings.get("audio_dir", DEFAULT_SETTINGS["audio_dir"])
    os.makedirs(d, exist_ok=True)
    return d

def get_video_dir():
    d = settings.get("video_dir", DEFAULT_SETTINGS["video_dir"])
    os.makedirs(d, exist_ok=True)
    return d

def get_auto_close():
    return int(settings.get("auto_close_seconds", 30))

def get_audio_format():
    return settings.get("audio_format", "mp3")

def get_video_format():
    return settings.get("video_format", "mp4")

def get_video_height():
    """Max video height for downloads, from the Settings quality choice.
    720p by default: the old uncapped 'best' pick grabbed 1080p and
    doubled mixtape sizes (2 GB / 3.2 GB). None means Best (no cap)."""
    q = settings.get("video_quality", "720p")
    if q == "Best":
        return None
    return {"360p": 360, "480p": 480, "720p": 720, "1080p": 1080}.get(q, 720)

# 3GP: for older feature phones. YouTube serves no 3gp streams, so a
# "3gp" download is really an mp4 download + an ffmpeg conversion.
# 176x144 H.263 video + AAC audio: plays on old feature phones and on
# newer phones too. (AMR audio would be the oldest-phone choice, but
# this machine's ffmpeg has no AMR encoder, only a decoder.)
GP3_SIZE = "176x144"
GP3_VIDEO_BITRATE = "128k"
GP3_AUDIO_BITRATE = "64k"

# yt-dlp intermediate stream files, e.g. "title.f298.mp4" (video-only,
# pre-merge). Never convert these: they have no audio and the merged
# mp4 is the real download. Converting them was the 2026-12-17 bug:
# junk .f298.3gp files, real mp4s never converted or deleted.
INTERMEDIATE_RE = re.compile(r"\.f\d+\.mp4$", re.IGNORECASE)

def _duration_seconds(path):
    """Media duration via ffprobe, or None if ffprobe is unavailable."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", path],
            capture_output=True, text=True, timeout=60)
        return float(r.stdout.strip())
    except Exception:
        return None

def convert_to_3gp(src_mp4):
    """Convert a downloaded mp4 to a .3gp, then delete the mp4 (unless the
    Settings checkbox "Keep the MP4 alongside the 3GP" is on).
    Returns the 3gp path or None. One conversion at a time: parallel
    ffmpeg runs on this 4-thread CPU starve everything else."""
    if INTERMEDIATE_RE.search(src_mp4):
        print(f"3GP conversion skipped, intermediate stream file: {src_mp4}")
        return None
    with convert_lock:
        return _convert_to_3gp_locked(src_mp4)

def _convert_to_3gp_locked(src_mp4):
    ffmpeg = get_ffmpeg()
    if not ffmpeg:
        print("3GP conversion skipped: no ffmpeg found")
        return None
    dst = os.path.splitext(src_mp4)[0] + ".3gp"
    cmd = [ffmpeg, "-y", "-i", src_mp4, "-threads", "2",
           "-s", GP3_SIZE, "-c:v", "h263", "-b:v", GP3_VIDEO_BITRATE,
           "-c:a", "aac", "-b:a", GP3_AUDIO_BITRATE, dst]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0 and os.path.exists(dst):
            print(f"Converted to 3GP: {dst}")
            d_src = _duration_seconds(src_mp4)
            d_dst = _duration_seconds(dst)
            if (d_src and d_dst and abs(d_dst - d_src) / d_src >= 0.05):
                print(f"3GP duration mismatch (mp4 {d_src:.0f}s, "
                      f"3gp {d_dst:.0f}s); keeping the mp4")
                return dst
            if not settings.get("keep_mp4_with_3gp", False):
                try:
                    os.remove(src_mp4)
                    print(f"Removed the mp4, 3GP only: {src_mp4}")
                except Exception as e:
                    print(f"Could not remove mp4 {src_mp4}: {e}")
            return dst
        print(f"3GP conversion failed for {src_mp4}: {result.stderr[-500:]}")
        # Never leave a partial .3gp behind: it looks like a finished
        # conversion and blocks nothing but trust.
        try:
            if os.path.exists(dst):
                os.remove(dst)
        except Exception:
            pass
    except Exception as e:
        print(f"3GP conversion error: {e}")
    return None

def is_playlist_link(url):
    """Check if URL is a playlist or contains a playlist parameter"""
    playlist_patterns = [
        r"&list=",
        r"\?list=",
        r"playlist\?",
        r"&index=",
    ]
    for pattern in playlist_patterns:
        if re.search(pattern, url):
            return True
    return False

def cancel_all_downloads():
    """Stop active downloads AND drop everything still queued."""
    global download_cancel, active_downloads
    download_cancel = True
    dropped = 0
    while True:
        try:
            download_queue.get_nowait()
            download_queue.task_done()
            dropped += 1
        except Empty:
            break
    for process in active_downloads:
        try:
            process.terminate()
        except:
            pass
    active_downloads.clear()
    download_cancel = False
    if dropped:
        print(f"Stopped: dropped {dropped} queued download(s)")
        _notify("ytclip downloads stopped",
                f"Dropped {dropped} queued download(s).")

def download_single(link, download_type):
    """Download a single video/audio with playlist protection"""
    global download_cancel, active_downloads
    
    ytdlp = get_ytdlp()
    ffmpeg = get_ffmpeg()
    want_3gp = False
    out_file_list = None
    existing_mp4s = set()

    if download_type == "audio":
        out = get_audio_dir()
        fmt = get_audio_format()
        cmd = [ytdlp, "--no-playlist", "-x", "--audio-format", fmt, 
               "-o", os.path.join(out, "%(title)s.%(ext)s"), link]
    else:
        out = get_video_dir()
        fmt = get_video_format()
        # 3gp is not a YouTube format: download mp4, then convert below.
        want_3gp = (fmt == "3gp")
        dl_fmt = "mp4" if want_3gp else fmt
        h = get_video_height()
        # Prefer H.264 (avc1): the codec non-smart TVs play. Fall back to any
        # codec at the same height cap when a video has no H.264 stream.
        if h:
            fmt_spec = (f"bestvideo[vcodec^=avc1][height<={h}]+bestaudio[ext=m4a]"
                        f"/bestvideo[height<={h}]+bestaudio[ext=m4a]"
                        f"/best[height<={h}]")
        else:
            fmt_spec = ("bestvideo[vcodec^=avc1]+bestaudio[ext=m4a]"
                        "/bestvideo+bestaudio[ext=m4a]/best")
        cmd = [ytdlp, "--no-playlist", "-f", fmt_spec,
               "--merge-output-format", dl_fmt, "-o", os.path.join(out, "%(title)s.%(ext)s"), link]
        # Snapshot for the fallback path below: which mp4s already exist.
        existing_mp4s = {f for f in os.listdir(out)
                         if f.lower().endswith(".mp4")}

    if ffmpeg:
        cmd += ["--ffmpeg-location", ffmpeg]

    node = get_node()
    if node:
        cmd += ["--js-runtimes", f"node:{node}",
                "--remote-components", "ejs:github"]

    if download_type == "video" and want_3gp:
        # Ask yt-dlp to record the exact final filepath. Guessing "newest
        # mp4 in the folder" converts the wrong file whenever downloads
        # run in parallel (2026-12-17: .f298 intermediates converted,
        # real episodes skipped, mp4s never deleted).
        fd, out_file_list = tempfile.mkstemp(prefix="ytclip-out-",
                                             suffix=".txt")
        os.close(fd)
        cmd += ["--print-to-file", "after_move:filepath", out_file_list]

    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    
    started_at = time.time()
    try:
        process = subprocess.Popen(cmd, creationflags=creationflags,
                                   stderr=subprocess.PIPE, text=True,
                                   errors="replace")
        active_downloads.append(process)
        _, stderr_text = process.communicate()
        if stderr_text:
            print(stderr_text, end="" if stderr_text.endswith("\n") else "\n")
        if process in active_downloads:
            active_downloads.remove(process)
        if download_type == "video" and want_3gp and process.returncode == 0:
            # Convert the exact file this download wrote, per yt-dlp.
            target = None
            if out_file_list and os.path.exists(out_file_list):
                with open(out_file_list, "r", encoding="utf-8",
                          errors="replace") as f:
                    for line in f:
                        cand = line.strip()
                        if (cand.lower().endswith(".mp4")
                                and not INTERMEDIATE_RE.search(cand)
                                and os.path.exists(cand)):
                            target = cand
            if target is None:
                # Fallback: mp4s that appeared during this download,
                # intermediates excluded, newest first.
                fresh = [os.path.join(out, f) for f in os.listdir(out)
                         if f.lower().endswith(".mp4")
                         and f not in existing_mp4s
                         and not INTERMEDIATE_RE.search(f)]
                if fresh:
                    target = max(fresh, key=os.path.getmtime)
            if target:
                if convert_to_3gp(target) is None:
                    print(f"3GP conversion failed, mp4 kept: {target}")
                    return "fail"
            else:
                print("3GP conversion skipped: no mp4 found from this download")
                return "fail"
        if out_file_list:
            try:
                os.remove(out_file_list)
            except Exception:
                pass
        if process.returncode != 0:
            reason = _permanent_reason(stderr_text)
            if reason:
                print(f"DROPPED ({reason}, no retry): {link}")
                return f"drop:{reason}"
            print(f"yt-dlp failed (exit {process.returncode}): {link}")
            return "retry"
        return "ok"
    except Exception as e:
        print(f"Download error: {e}")
        return "retry"

def _download_worker():
    while True:
        link, download_type, attempt = download_queue.get()
        with job_stats_lock:
            job_stats["queued"] -= 1
            job_stats["active"] += 1
            active, queued = job_stats["active"], job_stats["queued"]
        print(f"Downloading ({active} active, {queued} queued): {link}")
        try:
            result = download_single(link, download_type)
        except Exception as e:
            print(f"Download worker error: {e}")
            result = "retry"
        with job_stats_lock:
            job_stats["active"] -= 1
        if result == "ok":
            with job_stats_lock:
                job_stats["done"] += 1
            print(f"Done: {link}")
        elif result.startswith("drop:"):
            reason = result[5:]
            with job_stats_lock:
                job_stats["failed"] += 1
            print(f"DROPPED: {link} ({reason})")
            _notify(f"ytclip dropped: {reason}", link)
            _failure_popup_async(link, reason)
        elif result == "retry" and attempt < 2:
            delay = 20 if attempt == 0 else 60
            print(f"Retrying in {delay}s (attempt {attempt + 2}/3): {link}")
            # Count it as queued now, so the queue never looks empty
            # during the wait. Bind values as defaults: a bare closure
            # would read whatever job this worker runs next.
            with job_stats_lock:
                job_stats["queued"] += 1
            def _requeue(link=link, download_type=download_type,
                         attempt=attempt, delay=delay):
                time.sleep(delay)
                download_queue.put((link, download_type, attempt + 1))
            Thread(target=_requeue, daemon=True).start()
        else:
            with job_stats_lock:
                job_stats["failed"] += 1
            print(f"FAILED: {link}")
            _notify("ytclip download failed", link)
            _failure_popup_async(link, "failed after retries")
        download_queue.task_done()
        with job_stats_lock:
            idle = job_stats["active"] == 0 and job_stats["queued"] == 0
            done, failed = job_stats["done"], job_stats["failed"]
            if idle and (done or failed):
                job_stats["done"] = 0
                job_stats["failed"] = 0
        if idle and (done or failed):
            msg = f"{done} done" + (f", {failed} failed" if failed else "")
            print(f"Queue empty: {msg}")
            _notify("ytclip queue empty", msg)

def _ensure_workers():
    global _workers_started
    with _workers_lock:
        if _workers_started:
            return
        _workers_started = True
        for _ in range(MAX_PARALLEL_DOWNLOADS):
            Thread(target=_download_worker, daemon=True).start()

def _enqueue_download(link, download_type):
    _ensure_workers()
    with job_stats_lock:
        job_stats["queued"] += 1
        position = job_stats["queued"] + job_stats["active"]
    download_queue.put((link, download_type, 0))
    print(f"Queued #{position}: {link}")

def download_audio(link):
    _enqueue_download(link, "audio")

def download_video(link):
    _enqueue_download(link, "video")

def process_queue():
    global popup_open
    if popup_open or not link_queue:
        return
    link = link_queue.pop(0)
    popup_open = True
    show_popup(link)

def enqueue(link):
    link_queue.append(link)
    process_queue()

# ============================================
# UI COMPONENTS
# ============================================

def show_floating_button():
    btn_win = tk.Toplevel(root)
    btn_win.overrideredirect(True)
    btn_win.attributes("-topmost", True)
    btn_win.configure(bg="#1a1a1a")
    btn_win.attributes("-alpha", 0.85)

    sw = btn_win.winfo_screenwidth()
    sh = btn_win.winfo_screenheight()
    w, h = 76, 38  # Wider to fit both buttons side by side
    btn_win.geometry(f"{w}x{h}+{sw - w - 12}+{sh - h - 60}")

    outer = tk.Frame(btn_win, bg="#333333", padx=1, pady=1)
    outer.pack(fill="both", expand=True)
    inner = tk.Frame(outer, bg="#1a1a1a")
    inner.pack(fill="both", expand=True)

    # Buttons side by side
    btn_frame = tk.Frame(inner, bg="#1a1a1a")
    btn_frame.pack(expand=True, fill="both")
    
    # Stop button
    stop_btn = tk.Button(btn_frame, text="⏹", font=(UI_FONT, 11),
                         bg="#1a1a1a", fg="#ff4444", relief="flat",
                         activebackground="#282828", activeforeground="#ff0000",
                         cursor="hand2", command=lambda: cancel_all_downloads())
    stop_btn.pack(side="left", expand=True, fill="both")
    
    # Settings button
    settings_btn = tk.Button(btn_frame, text="⚙", font=(UI_FONT, 11),
                             bg="#1a1a1a", fg="#aaaaaa", relief="flat",
                             activebackground="#282828", activeforeground="#00e5ff",
                             cursor="hand2", command=open_settings)
    settings_btn.pack(side="left", expand=True, fill="both")

    # Drag functionality
    btn_win._drag_x = 0
    btn_win._drag_y = 0

    def start_drag(e):
        btn_win._drag_x = e.x_root - btn_win.winfo_x()
        btn_win._drag_y = e.y_root - btn_win.winfo_y()

    def do_drag(e):
        btn_win.geometry(f"+{e.x_root - btn_win._drag_x}+{e.y_root - btn_win._drag_y}")

    # Bind drag to the entire window
    btn_win.bind("<ButtonPress-1>", start_drag)
    btn_win.bind("<B1-Motion>", do_drag)
    inner.bind("<ButtonPress-1>", start_drag)
    inner.bind("<B1-Motion>", do_drag)
    btn_frame.bind("<ButtonPress-1>", start_drag)
    btn_frame.bind("<B1-Motion>", do_drag)
    stop_btn.bind("<ButtonPress-1>", start_drag)
    stop_btn.bind("<B1-Motion>", do_drag)
    settings_btn.bind("<ButtonPress-1>", start_drag)
    settings_btn.bind("<B1-Motion>", do_drag)

def show_startup_toast():
    toast = tk.Toplevel(root)
    toast.overrideredirect(True)
    toast.attributes("-topmost", True)
    toast.configure(bg="#1a1a1a")

    sw = toast.winfo_screenwidth()
    sh = toast.winfo_screenheight()
    w, h = 360, 100
    toast.geometry(f"{w}x{h}+{sw - w - 18}+{sh - h - 110}")

    outer = tk.Frame(toast, bg="#FF0000", padx=1, pady=1)
    outer.pack(fill="both", expand=True)
    inner = tk.Frame(outer, bg="#1a1a1a")
    inner.pack(fill="both", expand=True)

    row = tk.Frame(inner, bg="#1a1a1a")
    row.pack(fill="x", expand=True, padx=12, pady=(10, 4))

    dot = tk.Canvas(row, width=10, height=10, bg="#1a1a1a", highlightthickness=0)
    dot.pack(side="left", padx=(0, 8), anchor="center")
    dot.create_oval(1, 1, 9, 9, fill="#1db954", outline="")

    textblock = tk.Frame(row, bg="#1a1a1a")
    textblock.pack(side="left", fill="x", expand=True)

    tk.Label(textblock, text="YT Clip Watcher is running",
             font=(UI_FONT, 10, "bold"), fg="#ffffff", bg="#1a1a1a",
             anchor="w").pack(anchor="w")
    tk.Label(textblock, text="Watching clipboard for YouTube links…",
             font=(UI_FONT, 8), fg="#888888", bg="#1a1a1a",
             anchor="w").pack(anchor="w")
    tk.Label(textblock, text="⚠️ Playlist links will be blocked!",
             font=(UI_FONT, 7), fg="#ffaa00", bg="#1a1a1a",
             anchor="w").pack(anchor="w")

    hint_row = tk.Frame(inner, bg="#1a1a1a")
    hint_row.pack(fill="x", padx=12, pady=(0, 6))
    tk.Label(hint_row, text="Click anywhere to dismiss",
             font=(UI_FONT, 7), fg="#555555", bg="#1a1a1a",
             anchor="w").pack(side="left")

    def dismiss(e=None):
        if toast.winfo_exists():
            toast.destroy()

    for widget in [toast, outer, inner, row, textblock, hint_row]:
        widget.bind("<Button-1>", dismiss)

def show_playlist_warning(link):
    """Show warning dialog for playlist detection"""
    warn_win = tk.Toplevel(root)
    _apply_window_icon(warn_win)
    warn_win.title("⚠️ PLAYLIST DETECTED!")
    warn_win.geometry("500x250")
    warn_win.configure(bg="#181818")
    warn_win.attributes("-topmost", True)
    warn_win.resizable(False, False)
    
    warn_win.update_idletasks()
    x = (warn_win.winfo_screenwidth() // 2) - 250
    y = (warn_win.winfo_screenheight() // 2) - 125
    warn_win.geometry(f"+{x}+{y}")
    
    header = tk.Frame(warn_win, bg="#181818")
    header.pack(fill="x", padx=20, pady=(20, 10))
    
    warn_label = tk.Label(header, text="⚠️", font=(UI_FONT, 48), 
                          fg="#ffaa00", bg="#181818")
    warn_label.pack()
    
    msg = "PLAYLIST DETECTED!\n"
    msg += "playlist links are BLOCKED by default.\n"
    
    tk.Label(warn_win, text=msg, font=(UI_FONT, 9),
             fg="#ffffff", bg="#181818", justify="center").pack(pady=(0, 20))
    
    btn_frame = tk.Frame(warn_win, bg="#181818")
    btn_frame.pack(pady=10)
    
    def download_single_from_playlist():
        warn_win.destroy()
        # Use root as parent instead of warn_win since warn_win is destroyed
        confirm = messagebox.askyesno(
            "Confirm Single Download",
            "This will download ONLY THE FIRST ITEM from playlist.\nContinue?",
            parent=root  # FIXED: use root instead of warn_win
        )
        if confirm:
            show_popup(link, force_single=True)
    
    def cancel():
        global popup_open
        warn_win.destroy()
        popup_open = False
        process_queue()
    
    tk.Button(btn_frame, text="📹 Download First Item Only", 
              font=(UI_FONT, 9, "bold"),
              bg="#ffaa00", fg="#000000", 
              command=download_single_from_playlist,
              relief="flat", padx=12, pady=6).pack(pady=5)
    
    tk.Button(btn_frame, text="❌ Cancel (Safe Choice)", 
              font=(UI_FONT, 9),
              bg="#333333", fg="#ffffff", 
              command=cancel,
              relief="flat", padx=12, pady=6).pack(pady=5)

def show_popup(link, force_single=False):
    global popup_open
    
    if not force_single and settings.get("warn_playlists", True) and is_playlist_link(link):
        show_playlist_warning(link)
        return

    popup = tk.Toplevel(root)
    _apply_window_icon(popup)
    popup.title("YouTube Downloader")
    popup.geometry("500x240")
    popup.configure(bg="#181818")
    popup.attributes("-topmost", True)
    popup.resizable(False, False)

    sw = popup.winfo_screenwidth()
    px = settings.get("popup_x")
    py = settings.get("popup_y")
    if px is None or py is None:
        px, py = sw - 518, 18
    popup.geometry(f"500x240+{px}+{py}")

    # Drag support
    popup._drag_x = 0
    popup._drag_y = 0
    popup._dragging = False

    def start_drag(e):
        popup._drag_x = e.x_root - popup.winfo_x()
        popup._drag_y = e.y_root - popup.winfo_y()
        popup._dragging = True

    def do_drag(e):
        if popup._dragging:
            popup.geometry(f"+{e.x_root - popup._drag_x}+{e.y_root - popup._drag_y}")

    def stop_drag(e):
        popup._dragging = False
        settings["popup_x"] = popup.winfo_x()
        settings["popup_y"] = popup.winfo_y()
        save_settings(settings)

    # Bind drag to popup and all children
    def bind_drag_recursive(widget):
        widget.bind("<ButtonPress-1>", start_drag, add="+")
        widget.bind("<B1-Motion>", do_drag, add="+")
        widget.bind("<ButtonRelease-1>", stop_drag, add="+")
        for child in widget.winfo_children():
            bind_drag_recursive(child)

    bind_drag_recursive(popup)

    # Header
    header = tk.Frame(popup, bg="#181818")
    header.pack(fill="x", padx=14, pady=(12, 4))

    icon_canvas = tk.Canvas(header, width=28, height=28,
                             bg="#181818", highlightthickness=0)
    icon_canvas.pack(side="left", padx=(0, 8))
    icon_canvas.create_rectangle(1, 5, 27, 23, fill="#FF0000", outline="")
    icon_canvas.create_polygon(11, 9, 11, 19, 20, 14, fill="white")

    title_block = tk.Frame(header, bg="#181818")
    title_block.pack(side="left", fill="x", expand=True)

    tk.Label(title_block, text="YouTube link detected",
             font=(UI_FONT, 11, "bold"),
             fg="#ffffff", bg="#181818", anchor="w").pack(anchor="w")
    tk.Label(title_block, text=truncate_url(link),
             font=(UI_FONT, 9), fg="#00e5ff",
             bg="#181818", anchor="w", cursor="hand2").pack(anchor="w")
    
    if is_playlist_link(link):
        tk.Label(header, text="⚠️ PLAYLIST - First item only!",
                 font=(UI_FONT, 7, "bold"), fg="#ffaa00",
                 bg="#282828", padx=5, pady=2).pack(side="right", anchor="ne")

    if link_queue:
        tk.Label(header, text=f"+{len(link_queue)} queued",
                 font=(UI_FONT, 8), fg="#aaaaaa",
                 bg="#282828", padx=5, pady=2).pack(side="right", anchor="ne", padx=(0, 5))

    # Info label
    info_frame = tk.Frame(popup, bg="#181818")
    info_frame.pack(fill="x", padx=14, pady=(4, 8))
    
    if is_playlist_link(link):
        tk.Label(info_frame, text="⚠️ Playlist detected: Only the first video will be downloaded",
                 font=(UI_FONT, 8), fg="#ffaa00", bg="#181818").pack()
    
    # Buttons
    btn_frame = tk.Frame(popup, bg="#181818")
    btn_frame.pack(fill="x", padx=14, pady=(8, 8))

    cancelled = [False]
    start_time = [time.time()]

    def cancel_auto_close():
        cancelled[0] = True

    def on_closed():
        global popup_open
        popup_open = False
        root.after(200, process_queue)

    def download_audio_action():
        cancel_auto_close()
        popup.destroy()
        on_closed()
        download_audio(link)

    def download_video_action():
        cancel_auto_close()
        popup.destroy()
        on_closed()
        download_video(link)

    def skip():
        cancel_auto_close()
        popup.destroy()
        on_closed()

    # Audio button
    tk.Button(btn_frame, text="🎵  Download Audio",
              font=(UI_FONT, 9, "bold"), command=download_audio_action,
              bg="#1db954", fg="white", activebackground="#17a349",
              activeforeground="white", borderwidth=0,
              relief="flat", padx=10, pady=7, cursor="hand2",
              width=24).pack(pady=3)

    # Video button
    tk.Button(btn_frame, text="🎬  Download Video",
              font=(UI_FONT, 9, "bold"), command=download_video_action,
              bg="#FF0000", fg="white", activebackground="#CC0000",
              activeforeground="white", borderwidth=0,
              relief="flat", padx=10, pady=7, cursor="hand2",
              width=24).pack(pady=3)

    # Skip and Cancel buttons row
    bottom_btn_frame = tk.Frame(popup, bg="#181818")
    bottom_btn_frame.pack(fill="x", padx=14, pady=(0, 8))
    
    tk.Button(bottom_btn_frame, text="✕  Skip",
              font=(UI_FONT, 9), command=skip,
              bg="#333333", fg="#bbbbbb", activebackground="#444444",
              activeforeground="white", borderwidth=0,
              relief="flat", padx=10, pady=6, cursor="hand2",
              width=12).pack(side="left")
    
    tk.Button(bottom_btn_frame, text="⏹ Stop All Downloads",
              font=(UI_FONT, 9), command=lambda: [cancel_all_downloads(), skip()],
              bg="#442222", fg="#ff8888", activebackground="#553333",
              activeforeground="white", borderwidth=0,
              relief="flat", padx=10, pady=6, cursor="hand2",
              width=20).pack(side="right")

    countdown_label = tk.Label(bottom_btn_frame, text=f"auto-skip in {get_auto_close()}s",
                                font=(UI_FONT, 8), fg="#666666", bg="#181818")
    countdown_label.pack(side="right", padx=(0, 8))

    # Progress bar
    bar_bg = tk.Frame(popup, bg="#282828", height=4)
    bar_bg.pack(fill="x", side="bottom")
    bar_fill = tk.Frame(bar_bg, bg="#FF0000", height=4)
    bar_fill.place(x=0, y=0, relwidth=1.0, height=4)

    def tick():
        if cancelled[0] or not popup.winfo_exists():
            return
        elapsed = time.time() - start_time[0]
        remaining = get_auto_close() - elapsed
        if remaining <= 0:
            cancel_auto_close()
            if popup.winfo_exists():
                popup.destroy()
            on_closed()
            return
        bar_fill.place(relwidth=remaining / get_auto_close())
        countdown_label.config(text=f"auto-skip in {int(remaining)+1}s")
        popup.after(80, tick)

    popup.after(80, tick)
    popup.protocol("WM_DELETE_WINDOW", skip)

# ============================================
# SETTINGS WINDOW
# ============================================

def open_settings():
    global settings_window_open
    if settings_window_open:
        return
    settings_window_open = True

    win = tk.Toplevel(root)
    _apply_window_icon(win)
    win.title("Settings — YT Clip Watcher")
    win.geometry("600x540")
    win.configure(bg="#181818")
    win.resizable(False, False)
    win.attributes("-topmost", True)

    def capture_settings_position():
        settings["popup_x"] = win.winfo_x()
        settings["popup_y"] = win.winfo_y()
        save_settings(settings)

    win.after(200, capture_settings_position)

    def on_move(e):
        settings["popup_x"] = win.winfo_x()
        settings["popup_y"] = win.winfo_y()
        save_settings(settings)

    win.bind("<Configure>", on_move)

    def on_close():
        global settings_window_open
        settings_window_open = False
        win.destroy()

    win.protocol("WM_DELETE_WINDOW", on_close)

    # Styles
    label_cfg  = dict(font=(UI_FONT, 9), fg="#aaaaaa", bg="#181818", anchor="w")
    entry_cfg  = dict(font=(UI_FONT, 9), bg="#282828", fg="#ffffff",
                      insertbackground="white", relief="flat",
                      highlightthickness=1, highlightbackground="#444444",
                      highlightcolor="#00e5ff")
    section_cfg = dict(font=(UI_FONT, 10, "bold"), fg="#00e5ff", bg="#181818")

    pad = dict(padx=20)

    # Title
    tk.Label(win, text="⚙  Settings", **section_cfg).pack(anchor="w", padx=20, pady=(16, 10))

    # No scrolling: the settings are few, the window is sized to fit them all
    scrollable_frame = tk.Frame(win, bg="#181818")
    scrollable_frame.pack(fill="both", expand=True)

    # Audio Output directory
    tk.Label(scrollable_frame, text="Audio Output folder", **label_cfg).pack(anchor="w", **pad)
    audio_out_row = tk.Frame(scrollable_frame, bg="#181818")
    audio_out_row.pack(fill="x", **pad, pady=(2, 10))
    audio_out_var = tk.StringVar(value=settings["audio_dir"])
    audio_out_entry = tk.Entry(audio_out_row, textvariable=audio_out_var, width=48, **entry_cfg)
    audio_out_entry.pack(side="left", ipady=4)

    def browse_audio_out():
        d = filedialog.askdirectory(initialdir=audio_out_var.get())
        if d:
            audio_out_var.set(d)

    tk.Button(audio_out_row, text="Browse", font=(UI_FONT, 8),
              bg="#333333", fg="#cccccc", relief="flat", padx=8, pady=4,
              borderwidth=0, cursor="hand2",
              activebackground="#444444", activeforeground="white", command=browse_audio_out).pack(side="left", padx=(6, 0))

    # Video Output directory
    tk.Label(scrollable_frame, text="Video Output folder", **label_cfg).pack(anchor="w", **pad)
    video_out_row = tk.Frame(scrollable_frame, bg="#181818")
    video_out_row.pack(fill="x", **pad, pady=(2, 10))
    video_out_var = tk.StringVar(value=settings["video_dir"])
    video_out_entry = tk.Entry(video_out_row, textvariable=video_out_var, width=48, **entry_cfg)
    video_out_entry.pack(side="left", ipady=4)

    def browse_video_out():
        d = filedialog.askdirectory(initialdir=video_out_var.get())
        if d:
            video_out_var.set(d)

    tk.Button(video_out_row, text="Browse", font=(UI_FONT, 8),
              bg="#333333", fg="#cccccc", relief="flat", padx=8, pady=4,
              borderwidth=0, cursor="hand2",
              activebackground="#444444", activeforeground="white", command=browse_video_out).pack(side="left", padx=(6, 0))

    # yt-dlp path
    tk.Label(scrollable_frame, text="yt-dlp executable path", **label_cfg).pack(anchor="w", **pad)
    ytdlp_row = tk.Frame(scrollable_frame, bg="#181818")
    ytdlp_row.pack(fill="x", **pad, pady=(2, 10))
    ytdlp_var = tk.StringVar(value=settings["ytdlp_path"])
    ytdlp_entry = tk.Entry(ytdlp_row, textvariable=ytdlp_var, width=48, **entry_cfg)
    ytdlp_entry.pack(side="left", ipady=4)

    def browse_ytdlp():
        f = filedialog.askopenfilename(
            initialdir=os.path.dirname(ytdlp_var.get()) if os.path.exists(os.path.dirname(ytdlp_var.get())) else BASE_DIR,
            filetypes=[("Executable", "*"), ("All files", "*")]
        )
        if f:
            ytdlp_var.set(f)

    tk.Button(ytdlp_row, text="Browse", font=(UI_FONT, 8),
              bg="#333333", fg="#cccccc", relief="flat", padx=8, pady=4,
              borderwidth=0, cursor="hand2",
              activebackground="#444444", activeforeground="white", command=browse_ytdlp).pack(side="left", padx=(6, 0))

    # Settings row
    row1 = tk.Frame(scrollable_frame, bg="#181818")
    row1.pack(fill="x", **pad, pady=(0, 10))

    left = tk.Frame(row1, bg="#181818")
    left.pack(side="left", fill="x", expand=True, padx=(0, 20))
    tk.Label(left, text="Auto-skip delay (seconds)", **label_cfg).pack(anchor="w")
    delay_var = tk.StringVar(value=str(settings["auto_close_seconds"]))
    tk.Entry(left, textvariable=delay_var, width=8, **entry_cfg).pack(anchor="w", ipady=4, pady=(2, 0))

    mid = tk.Frame(row1, bg="#181818")
    mid.pack(side="left", fill="x", expand=True, padx=(0, 20))
    tk.Label(mid, text="Audio format", **label_cfg).pack(anchor="w")
    fmt_var = tk.StringVar(value=settings["audio_format"])
    fmt_menu = ttk.Combobox(mid, textvariable=fmt_var, width=10,
                             values=["mp3", "m4a", "opus", "flac", "wav"],
                             state="readonly", font=(UI_FONT, 9))
    fmt_menu.pack(anchor="w", pady=(2, 0))

    right = tk.Frame(row1, bg="#181818")
    right.pack(side="left", fill="x", expand=True)
    tk.Label(right, text="Video format", **label_cfg).pack(anchor="w")
    vid_fmt_var = tk.StringVar(value=settings["video_format"])
    vid_fmt_menu = ttk.Combobox(right, textvariable=vid_fmt_var, width=10,
                                 values=["mp4", "mkv", "webm", "avi", "3gp"],
                                 state="readonly", font=(UI_FONT, 9))
    vid_fmt_menu.pack(anchor="w", pady=(2, 0))
    tk.Label(right, text="Video quality", **label_cfg).pack(anchor="w", pady=(6, 0))
    quality_var = tk.StringVar(value=settings.get("video_quality", "720p"))
    quality_menu = ttk.Combobox(right, textvariable=quality_var, width=10,
                                values=["720p", "480p", "360p", "1080p", "Best"],
                                state="readonly", font=(UI_FONT, 9))
    quality_menu.pack(anchor="w", pady=(2, 0))

    # Playlist protection, with Save beside it so it is always in view
    playlist_row = tk.Frame(scrollable_frame, bg="#181818")
    playlist_row.pack(fill="x", **pad, pady=(10, 5))
    tk.Label(playlist_row, text="Playlist Protection", **section_cfg).pack(side="left")
    save_btn = tk.Button(playlist_row, text="✓  Save settings",
              font=(UI_FONT, 9, "bold"),
              bg="#1db954", fg="white", activebackground="#17a349",
              activeforeground="white", borderwidth=0,
              relief="flat", padx=16, pady=8,
              cursor="hand2", command=lambda: save())
    save_btn.pack(side="right")
    
    warn_playlists_var = tk.BooleanVar(value=settings.get("warn_playlists", True))
    tk.Checkbutton(scrollable_frame, text="Warn about playlist links", 
                   variable=warn_playlists_var,
                   font=(UI_FONT, 9), fg="#ffffff", bg="#181818",
                   selectcolor="#181818").pack(anchor="w", **pad)

    keep_mp4_var = tk.BooleanVar(value=settings.get("keep_mp4_with_3gp", False))
    tk.Checkbutton(scrollable_frame, text="Keep the MP4 alongside the 3GP",
                   variable=keep_mp4_var,
                   font=(UI_FONT, 9), fg="#ffffff", bg="#181818",
                   selectcolor="#181818").pack(anchor="w", **pad)
    tk.Label(scrollable_frame, text="Off (default): a 3GP download deletes the mp4 after converting,\nso only the 3GP stays on disk.",
             font=(UI_FONT, 7), fg="#888888", bg="#181818",
             justify="left").pack(anchor="w", **pad, pady=(0, 10))
    
    info_text = "⚠️ When enabled, playlist links will show a warning\n"
    info_text += "   and require confirmation before downloading\n"
    info_text += "   (Only first video will be downloaded if confirmed)"
    tk.Label(scrollable_frame, text=info_text, 
             font=(UI_FONT, 7), fg="#888888", bg="#181818",
             justify="left").pack(anchor="w", **pad, pady=(0, 10))

    # Save button
    def save():
        try:
            delay = int(delay_var.get())
            assert 3 <= delay <= 300
        except Exception:
            messagebox.showerror("Bad value", "Auto-skip delay must be a number between 3 and 300.")
            return
        settings["audio_dir"]          = audio_out_var.get().strip()
        settings["video_dir"]          = video_out_var.get().strip()
        settings["ytdlp_path"]         = ytdlp_var.get().strip()
        settings["auto_close_seconds"] = delay
        settings["audio_format"]       = fmt_var.get()
        settings["video_format"]       = vid_fmt_var.get()
        settings["video_quality"]      = quality_var.get()
        settings["warn_playlists"]     = warn_playlists_var.get()
        settings["keep_mp4_with_3gp"]  = keep_mp4_var.get()
        save_settings(settings)
        on_close()


# ============================================
# TRAY ICON AND CLIPBOARD WATCHER
# ============================================

def make_tray_image():
    png = _asset_path("icon.png")
    if png:
        try:
            return Image.open(png).convert("RGBA").resize((64, 64))
        except Exception:
            pass
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([2, 2, 62, 62], radius=14, fill="#181818")
    d.rounded_rectangle([10, 18, 54, 46], radius=8, fill="#FF0000")
    d.polygon([(27, 25), (27, 39), (41, 32)], fill="white")
    return img

def run_tray():
    if not TRAY_AVAILABLE:
        return

    def on_settings(icon, item):
        root.after(0, open_settings)

    def on_quit(icon, item):
        cancel_all_downloads()
        icon.stop()
        root.after(0, root.destroy)

    menu = pystray.Menu(
        pystray.MenuItem("Settings", on_settings),
        pystray.MenuItem("Stop All Downloads", lambda i, i2: cancel_all_downloads()),
        pystray.MenuItem("Quit", on_quit),
    )
    global _tray_icon
    icon = pystray.Icon("yt_clip_watcher", make_tray_image(),
                        "YTClipWatcher", menu)
    _tray_icon = icon
    icon.run()

def clipboard_watcher():
    global last_link
    while True:
        try:
            text = pyperclip.paste().strip()
        except Exception:
            text = ""
        if text and text != last_link and ("youtube.com" in text or "youtu.be" in text):
            last_link = text
            root.after(0, lambda t=text: enqueue(t))
        time.sleep(1)

# ============================================
# MAIN
# ============================================

root = tk.Tk()
_apply_window_icon(root)
root.withdraw()

# Start UI components
root.after(600, show_startup_toast)
root.after(700, show_floating_button)

# Start clipboard watcher
Thread(target=clipboard_watcher, daemon=True).start()

# Start tray icon
if TRAY_AVAILABLE:
    Thread(target=run_tray, daemon=True).start()
else:
    # Fallback indicator
    indicator = tk.Toplevel(root)
    indicator.title("YT Watcher")
    indicator.geometry("280x36+10+10")
    indicator.configure(bg="#181818")
    indicator.attributes("-topmost", True)
    indicator.resizable(False, False)
    row = tk.Frame(indicator, bg="#181818")
    row.pack(expand=True)
    dot = tk.Canvas(row, width=10, height=10, bg="#181818", highlightthickness=0)
    dot.pack(side="left", padx=(8, 4))
    dot.create_oval(1, 1, 9, 9, fill="#1db954", outline="")
    tk.Label(row, text="YT Watcher active",
             font=(UI_FONT, 8), fg="#aaaaaa", bg="#181818").pack(side="left")
    tk.Button(row, text="⏹", font=(UI_FONT, 8),
              bg="#442222", fg="#ff8888", relief="flat",
              command=cancel_all_downloads).pack(side="left", padx=2)
    tk.Button(row, text="⚙", font=(UI_FONT, 8),
              bg="#181818", fg="#aaaaaa", relief="flat",
              command=open_settings).pack(side="left", padx=2)

root.mainloop()