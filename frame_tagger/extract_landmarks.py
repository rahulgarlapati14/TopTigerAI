"""Subprocess-safe MediaPipe Pose Landmarker extractor for Frame Tagger.

Runs in isolation from global TensorFlow/Pandas numpy-1.x packages when using
the cached `toptiger-pose-verify` environment, and caches 33-landmark sequences
to `data/landmarks/<video_stem>.json`.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

# Prevent MediaPipe's optional docstring helper from importing incompatible global TF/Pandas
sys.modules.setdefault("tensorflow", None)

EXTRA_POSE_SITE = Path(os.environ.get("LOCALAPPDATA", "")) / "Temp" / "toptiger-pose-verify"
if EXTRA_POSE_SITE.is_dir() and str(EXTRA_POSE_SITE) not in sys.path:
    sys.path.insert(0, str(EXTRA_POSE_SITE))

import mediapipe as mp  # noqa: E402
from mediapipe.tasks import python as mp_python  # noqa: E402
from mediapipe.tasks.python import vision  # noqa: E402


def extract_video_landmarks(
    frames_dir: Path,
    model_path: Path,
    out_path: Path,
    fps: float = 15.0,
) -> dict:
    """Run MediaPipe PoseLandmarker in VIDEO mode across extracted JPEG frames."""
    if not model_path.is_file():
        raise FileNotFoundError(f"Pose model missing: {model_path}")
    frame_files = sorted(
        p for p in frames_dir.iterdir()
        if p.is_file() and p.suffix.lower() == ".jpg"
    )
    if not frame_files:
        raise ValueError(f"No .jpg frames found in {frames_dir}")

    options = vision.PoseLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.VIDEO,
        num_poses=1,
        min_pose_detection_confidence=0.5,
        min_pose_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )

    frames_data = []
    detected_count = 0
    step_ms = 1000.0 / max(fps, 1.0)

    with vision.PoseLandmarker.create_from_options(options) as landmarker:
        for idx, fpath in enumerate(frame_files):
            mp_image = mp.Image.create_from_file(str(fpath))
            timestamp_ms = int(round(idx * step_ms))
            result = landmarker.detect_for_video(mp_image, timestamp_ms)
            if result.pose_landmarks:
                detected_count += 1
                pts = [
                    [
                        round(float(lm.x), 5),
                        round(float(lm.y), 5),
                        round(float(lm.z), 5),
                        round(float(lm.visibility), 4),
                    ]
                    for lm in result.pose_landmarks[0]
                ]
            else:
                pts = None
            frames_data.append({
                "filename": fpath.name,
                "landmarks": pts,
            })

    payload = {
        "video_stem": frames_dir.name,
        "fps": fps,
        "frame_count": len(frame_files),
        "detected_count": detected_count,
        "model": model_path.name,
        "extracted_at": datetime.now(timezone.utc).isoformat(),
        "frames": frames_data,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload), encoding="utf-8")
    return {
        "video_stem": frames_dir.name,
        "frame_count": len(frame_files),
        "detected_count": detected_count,
        "out_path": str(out_path),
    }


def main() -> None:
    if len(sys.argv) < 5:
        print("Usage: extract_landmarks.py <frames_dir> <model_path> <out_path> <fps>", file=sys.stderr)
        sys.exit(2)
    frames_dir = Path(sys.argv[1])
    model_path = Path(sys.argv[2])
    out_path = Path(sys.argv[3])
    fps = float(sys.argv[4])
    summary = extract_video_landmarks(frames_dir, model_path, out_path, fps=fps)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
