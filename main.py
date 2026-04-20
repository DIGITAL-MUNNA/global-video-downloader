from fastapi import FastAPI, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
import yt_dlp
import os
import urllib.parse
import uuid
import time
from threading import Thread

app = FastAPI()

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

# ---------------- GLOBAL ----------------
progress_store = {}
current_file_id = None
active_downloads = {}

# ---------------- MODEL ----------------
class DownloadRequest(BaseModel):
    url: str
    mode: str = "video"
    quality: str = "720p"
    format: str = "mp4"
    audio_quality: str = "192"

# ---------------- DELETE ----------------
def delete_file(file_path):
    if os.path.exists(file_path):
        os.remove(file_path)
        print("Deleted:", file_path)

# ---------------- PROGRESS ----------------
def progress_hook(d):
    global current_file_id
    if d['status'] == 'downloading':
        percent = d.get('_percent_str', '0%').strip()
        progress_store[current_file_id] = percent

    elif d['status'] == 'finished':
        progress_store[current_file_id] = "100%"

# ---------------- DOWNLOAD ----------------
def download_video(url, file_id, mode, quality, fmt_type, audio_quality):
    global current_file_id
    current_file_id = file_id

    if quality == "1080p":
        q = "1080"
    elif quality == "720p":
        q = "720"
    else:
        q = "480"

    if mode == "audio":
        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": f"{DOWNLOAD_DIR}/%(title)s.%(ext)s",
            "noplaylist": True,
            "progress_hooks": [progress_hook],
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": audio_quality,
            }],
        }

    else:
        if fmt_type == "mp4":
            fmt = f"bestvideo[height<={q}][ext=mp4]+bestaudio[ext=m4a]/mp4"
        elif fmt_type == "webm":
            fmt = f"bestvideo[height<={q}][ext=webm]+bestaudio[ext=webm]/webm"
        else:
            fmt = "best"

        ydl_opts = {
            "format": fmt,
            "outtmpl": f"{DOWNLOAD_DIR}/%(title)s.%(ext)s",
            "noplaylist": True,
            "progress_hooks": [progress_hook],
        }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)

        # fix mp3 extension
        if mode == "audio":
            filename = filename.rsplit(".", 1)[0] + ".mp3"

        return os.path.basename(filename)

    except Exception as e:
        print("ERROR:", e)
        return None

# ---------------- API ----------------
@app.post("/download")
def download(data: DownloadRequest):

    file_id = str(uuid.uuid4())

    filename = download_video(
        data.url,
        file_id,
        data.mode,
        data.quality,
        data.format,
        data.audio_quality
    )

    if not filename:
        return {"error": "Download failed"}

    active_downloads[filename] = True

    safe_name = urllib.parse.quote(filename)

    return {
        "filename": filename,
        "download_url": f"/file/{safe_name}"
    }

# ---------------- FILE SERVE ----------------
@app.get("/file/{name}")
def get_file(name: str, background_tasks: BackgroundTasks):

    name = urllib.parse.unquote(name)

    for file in os.listdir(DOWNLOAD_DIR):
        if file.startswith(name):
            path = os.path.join(DOWNLOAD_DIR, file)

            # mark inactive
            if file in active_downloads:
                del active_downloads[file]

            # delete after download
            background_tasks.add_task(delete_file, path)

            return FileResponse(
                path,
                filename=file,
                background=background_tasks
            )

    return JSONResponse({"error": "file not found"}, status_code=404)

# ---------------- AUTO CLEANUP ----------------
FILE_LIFETIME = 1800  # 30 min

def cleanup_files():
    while True:
        now = time.time()

        for file in os.listdir(DOWNLOAD_DIR):
            path = os.path.join(DOWNLOAD_DIR, file)

            if file in active_downloads:
                continue

            if os.path.isfile(path):
                if now - os.path.getctime(path) > FILE_LIFETIME:
                    os.remove(path)
                    print("Auto Deleted:", file)

        time.sleep(60)

Thread(target=cleanup_files, daemon=True).start()