"""Lightweight FastAPI app for splitting boxing videos into frames and tagging Jab/Cross labels."""
from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import ml_pipeline  # noqa: E402
VIDEOS_DIR = BASE_DIR / "videos"
TAGGER_DATA = APP_DIR / "data"
UPLOADS_DIR = TAGGER_DATA / "uploads"
FRAMES_ROOT = TAGGER_DATA / "frames"
LABELS_ROOT = TAGGER_DATA / "labels"

VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".mkv", ".avi"}
ALLOWED_LABELS = {"jab", "cross", "none"}
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")

app = FastAPI(title="TopTigerAI Frame Tagger")


class SplitRequest(BaseModel):
    fps: float = Field(default=15.0, gt=0, le=120)


class SaveLabelsRequest(BaseModel):
    labels: dict[str, Literal["jab", "cross", "none"]]


class PredictRequest(BaseModel):
    threshold: float = Field(default=0.45, ge=0.1, le=0.95)
    peak_only: bool = True


def find_ffmpeg_exe() -> str:
    """Locate an ffmpeg binary capable of decoding MP4/H.264."""
    env_bin = os.environ.get("TOPTIGER_FFMPEG")
    if env_bin and Path(env_bin).is_file():
        return env_bin

    # Prefer imageio_ffmpeg if installed or cached in Temp\toptiger-video-tools
    extra_site = Path(os.environ.get("LOCALAPPDATA", "")) / "Temp" / "toptiger-video-tools"
    if extra_site.is_dir() and str(extra_site) not in sys.path:
        sys.path.insert(0, str(extra_site))
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return exe
    except Exception:
        pass

    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg

    raise RuntimeError(
        "No ffmpeg binary found. Install imageio-ffmpeg or add ffmpeg to PATH, "
        "or set TOPTIGER_FFMPEG."
    )


def _video_search_dirs() -> list[Path]:
    return [UPLOADS_DIR, VIDEOS_DIR]


def validate_video_name(video_name: str) -> Path:
    """Resolve a video filename safely inside UPLOADS_DIR or VIDEOS_DIR."""
    if not SAFE_FILENAME_RE.match(video_name):
        raise HTTPException(status_code=400, detail="Invalid video filename")
    for folder in _video_search_dirs():
        if not folder.is_dir():
            continue
        path = (folder / video_name).resolve()
        if path.parent == folder.resolve() and path.is_file():
            if path.suffix.lower() not in VIDEO_EXTENSIONS:
                raise HTTPException(status_code=400, detail="Unsupported video extension")
            return path
    raise HTTPException(status_code=404, detail=f"Video not found: {video_name}")


def frames_dir_for(video_path: Path) -> Path:
    return FRAMES_ROOT / video_path.stem


def labels_json_path_for(video_path: Path) -> Path:
    return LABELS_ROOT / f"{video_path.stem}.json"


def labels_csv_path_for(video_path: Path) -> Path:
    return LABELS_ROOT / f"{video_path.stem}.csv"


def list_frame_files(frames_dir: Path) -> list[str]:
    if not frames_dir.is_dir():
        return []
    return sorted(p.name for p in frames_dir.iterdir() if p.is_file() and p.suffix.lower() == ".jpg")


def read_meta(frames_dir: Path, video_name: str, frame_count: int) -> dict:
    meta_path = frames_dir / "meta.json"
    if meta_path.is_file():
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            data["frame_count"] = frame_count
            return data
        except Exception:
            pass
    return {
        "video": video_name,
        "fps": 15.0,
        "frame_count": frame_count,
        "extracted_at": None,
    }


def read_saved_labels(video_path: Path) -> dict[str, str]:
    path = labels_json_path_for(video_path)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        raw = payload.get("labels", {})
        if isinstance(raw, dict):
            return {
                k: v for k, v in raw.items()
                if isinstance(k, str) and v in ALLOWED_LABELS
            }
    except Exception:
        pass
    return {}


def probe_video_duration_fps(ffmpeg_exe: str, video_path: Path) -> dict:
    proc = subprocess.run(
        [ffmpeg_exe, "-i", str(video_path)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    stderr = proc.stderr or ""
    duration_sec = None
    native_fps = None
    dur_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
    if dur_match:
        h, m, s = dur_match.groups()
        duration_sec = round(int(h) * 3600 + int(m) * 60 + float(s), 2)
    fps_match = re.search(r"(\d+(?:\.\d+)?)\s*fps", stderr)
    if fps_match:
        native_fps = float(fps_match.group(1))
    return {"duration_sec": duration_sec, "native_fps": native_fps}


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html_path = APP_DIR / "index.html"
    if not html_path.is_file():
        raise HTTPException(status_code=500, detail="index.html not found")
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


@app.get("/api/videos")
def list_videos() -> dict:
    seen: set[str] = set()
    video_paths: list[Path] = []
    for folder in (VIDEOS_DIR, UPLOADS_DIR):
        if not folder.is_dir():
            continue
        for item in sorted(folder.iterdir()):
            if not item.is_file() or item.suffix.lower() not in VIDEO_EXTENSIONS:
                continue
            if item.name not in seen:
                seen.add(item.name)
                video_paths.append(item)

    videos = []
    for item in sorted(video_paths, key=lambda p: p.name):
        fdir = frames_dir_for(item)
        frames = list_frame_files(fdir)
        meta = read_meta(fdir, item.name, len(frames)) if frames else None
        labels = read_saved_labels(item)
        videos.append({
            "name": item.name,
            "stem": item.stem,
            "size_mb": round(item.stat().st_size / (1024 * 1024), 2),
            "split": len(frames) > 0,
            "frame_count": len(frames),
            "fps": meta.get("fps") if meta else None,
            "labeled_count": len(labels),
        })
    return {"videos": videos}


@app.post("/api/videos/{video_name}/split")
def split_video(video_name: str, req: SplitRequest) -> dict:
    video_path = validate_video_name(video_name)
    try:
        ffmpeg_exe = find_ffmpeg_exe()
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    frames_dir = frames_dir_for(video_path)
    frames_dir.mkdir(parents=True, exist_ok=True)

    # Remove old frames before re-extracting
    for existing in frames_dir.glob("*.jpg"):
        existing.unlink()

    output_pattern = str(frames_dir / "frame_%05d.jpg")
    cmd = [
        ffmpeg_exe,
        "-y",
        "-i",
        str(video_path),
        "-vf",
        f"fps={req.fps}",
        "-q:v",
        "3",
        output_pattern,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise HTTPException(
            status_code=500,
            detail=f"ffmpeg failed: {(proc.stderr or '')[-500:]}",
        )

    frames = list_frame_files(frames_dir)
    info = probe_video_duration_fps(ffmpeg_exe, video_path)
    meta = {
        "video": video_path.name,
        "fps": req.fps,
        "native_fps": info.get("native_fps"),
        "duration_sec": info.get("duration_sec"),
        "frame_count": len(frames),
        "extracted_at": datetime.now(timezone.utc).isoformat(),
    }
    (frames_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return {"ok": True, "meta": meta}


@app.get("/api/videos/{video_name}/frames")
def get_frames(video_name: str) -> dict:
    video_path = validate_video_name(video_name)
    frames_dir = frames_dir_for(video_path)
    frames = list_frame_files(frames_dir)
    meta = read_meta(frames_dir, video_path.name, len(frames))
    fps = float(meta.get("fps") or 15.0)
    labels = read_saved_labels(video_path)

    frame_items = [
        {
            "index": idx,
            "filename": fname,
            "timestamp_sec": round(idx / fps, 3),
            "url": f"/frames/{video_path.stem}/{fname}",
        }
        for idx, fname in enumerate(frames)
    ]
    return {
        "video": video_path.name,
        "stem": video_path.stem,
        "meta": meta,
        "frames": frame_items,
        "labels": labels,
        "saved_json": str(labels_json_path_for(video_path)),
        "saved_csv": str(labels_csv_path_for(video_path)),
    }


@app.get("/frames/{video_stem}/{filename}")
def serve_frame(video_stem: str, filename: str) -> FileResponse:
    if not SAFE_FILENAME_RE.match(video_stem) or not SAFE_FILENAME_RE.match(filename):
        raise HTTPException(status_code=400, detail="Invalid frame path")
    target = (FRAMES_ROOT / video_stem / filename).resolve()
    expected_parent = (FRAMES_ROOT / video_stem).resolve()
    if target.parent != expected_parent or not target.is_file():
        raise HTTPException(status_code=404, detail="Frame not found")
    return FileResponse(target, media_type="image/jpeg")


@app.post("/api/videos/{video_name}/labels")
def save_labels(video_name: str, req: SaveLabelsRequest) -> dict:
    video_path = validate_video_name(video_name)
    frames_dir = frames_dir_for(video_path)
    frames = list_frame_files(frames_dir)
    if not frames:
        raise HTTPException(status_code=400, detail="Video has not been split into frames yet")

    valid_frames = set(frames)
    cleaned = {
        fname: label
        for fname, label in req.labels.items()
        if fname in valid_frames and label in ALLOWED_LABELS
    }
    meta = read_meta(frames_dir, video_path.name, len(frames))
    fps = float(meta.get("fps") or 15.0)

    counts = {
        "jab": sum(1 for v in cleaned.values() if v == "jab"),
        "cross": sum(1 for v in cleaned.values() if v == "cross"),
        "none": sum(1 for v in cleaned.values() if v == "none"),
        "untagged": len(frames) - len(cleaned),
    }

    records = [
        {
            "frame_index": idx,
            "filename": fname,
            "timestamp_sec": round(idx / fps, 3),
            "label": cleaned.get(fname, ""),
        }
        for idx, fname in enumerate(frames)
    ]

    LABELS_ROOT.mkdir(parents=True, exist_ok=True)
    json_path = labels_json_path_for(video_path)
    csv_path = labels_csv_path_for(video_path)

    payload = {
        "video": video_path.name,
        "fps": fps,
        "frame_count": len(frames),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "counts": counts,
        "labels": cleaned,
        "records": records,
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["frame_index", "filename", "timestamp_sec", "label"])
        writer.writeheader()
        writer.writerows(records)

    return {
        "ok": True,
        "counts": counts,
        "saved_json": str(json_path),
        "saved_csv": str(csv_path),
        "updated_at": payload["updated_at"],
    }


@app.get("/api/videos/{video_name}/export.csv")
def export_csv(video_name: str) -> FileResponse:
    video_path = validate_video_name(video_name)
    csv_path = labels_csv_path_for(video_path)
    if not csv_path.is_file():
        raise HTTPException(status_code=404, detail="No saved labels CSV found yet. Save labels first.")
    return FileResponse(
        csv_path,
        media_type="text/csv",
        filename=csv_path.name,
    )


def _sanitize_upload_filename(raw_name: str) -> str:
    base = Path(raw_name or "upload.mp4").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    if not cleaned:
        cleaned = "upload.mp4"
    stem = Path(cleaned).stem or "upload"
    ext = Path(cleaned).suffix.lower()
    if ext not in VIDEO_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Unsupported video extension: {ext or '(none)'}")
    candidate = f"{stem}{ext}"
    counter = 1
    while (UPLOADS_DIR / candidate).exists() or (VIDEOS_DIR / candidate).exists():
        candidate = f"{stem}_{counter}{ext}"
        counter += 1
    return candidate


@app.post("/api/videos/upload")
async def upload_video(
    file: UploadFile = File(...),
    fps: float = Form(15.0),
    auto_split: bool = Form(True),
) -> dict:
    if fps <= 0 or fps > 120:
        raise HTTPException(status_code=400, detail="FPS must be between 1 and 120")
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = _sanitize_upload_filename(file.filename or "upload.mp4")
    dest = UPLOADS_DIR / safe_name

    with dest.open("wb") as out_fh:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            out_fh.write(chunk)

    meta = None
    if auto_split:
        res = split_video(safe_name, SplitRequest(fps=fps))
        meta = res.get("meta")

    return {"ok": True, "video": safe_name, "meta": meta}


@app.get("/api/ml/status")
def ml_status() -> dict:
    return ml_pipeline.get_model_status()


@app.post("/api/ml/train")
def ml_train() -> dict:
    try:
        meta = ml_pipeline.train_model()
        return {"ok": True, "model_meta": meta}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/ml/predict/{video_name}")
def ml_predict(video_name: str, req: PredictRequest) -> dict:
    video_path = validate_video_name(video_name)
    frames_dir = frames_dir_for(video_path)
    frames = list_frame_files(frames_dir)
    if not frames:
        raise HTTPException(status_code=400, detail="Split this video into frames first.")
    meta = read_meta(frames_dir, video_path.name, len(frames))
    fps = float(meta.get("fps") or 15.0)
    try:
        result = ml_pipeline.predict_video(
            video_stem=video_path.stem,
            fps=fps,
            threshold=req.threshold,
            peak_only=req.peak_only,
        )
        return {"ok": True, **result}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("TOPTIGER_TAGGER_PORT", "8055"))
    uvicorn.run(app, host="127.0.0.1", port=port)
