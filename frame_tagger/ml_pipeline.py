"""MediaPipe pose feature engineering, training, and auto-tagging pipeline."""
from __future__ import annotations

import json
import math
import pickle
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn.ensemble import ExtraTreesClassifier, VotingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report, f1_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent
TAGGER_DATA = APP_DIR / "data"
FRAMES_ROOT = TAGGER_DATA / "frames"
LABELS_ROOT = TAGGER_DATA / "labels"
LANDMARKS_ROOT = TAGGER_DATA / "landmarks"
MODELS_ROOT = TAGGER_DATA / "models"
POSE_TASK_PATH = BASE_DIR / "models" / "pose_landmarker_lite.task"
MODEL_PKL_PATH = MODELS_ROOT / "punch_classifier.pkl"
MODEL_META_PATH = MODELS_ROOT / "punch_classifier_meta.json"

# Upper-body MediaPipe Pose indices
UPPER_LANDMARKS = [0, 11, 12, 13, 14, 15, 16, 19, 20, 23, 24]
CLASSES = ["none", "jab", "cross"]


def ensure_landmarks(video_stem: str, fps: float = 15.0) -> Path:
    """Extract and cache MediaPipe landmarks for `video_stem` if not already present."""
    out_path = LANDMARKS_ROOT / f"{video_stem}.json"
    frames_dir = FRAMES_ROOT / video_stem
    if not frames_dir.is_dir():
        raise FileNotFoundError(f"Frames directory missing for {video_stem}")

    frame_count = sum(1 for p in frames_dir.iterdir() if p.is_file() and p.suffix.lower() == ".jpg")
    if out_path.is_file():
        try:
            cached = json.loads(out_path.read_text(encoding="utf-8"))
            if cached.get("frame_count") == frame_count:
                return out_path
        except Exception:
            pass

    if not POSE_TASK_PATH.is_file():
        raise FileNotFoundError(f"Pose model missing: {POSE_TASK_PATH}")

    worker = APP_DIR / "extract_landmarks.py"
    proc = subprocess.run(
        [sys.executable, str(worker), str(frames_dir), str(POSE_TASK_PATH), str(out_path), str(fps)],
        capture_output=True,
        text=True,
        timeout=300,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Landmark extraction failed: {(proc.stderr or proc.stdout)[-800:]}")
    return out_path


def _dist3(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.linalg.norm(a[:3] - b[:3]))


def _elbow_cos(shoulder: np.ndarray, elbow: np.ndarray, wrist: np.ndarray) -> float:
    v1 = shoulder[:3] - elbow[:3]
    v2 = wrist[:3] - elbow[:3]
    n1 = float(np.linalg.norm(v1))
    n2 = float(np.linalg.norm(v2))
    if n1 < 1e-6 or n2 < 1e-6:
        return 0.0
    return float(np.clip(np.dot(v1, v2) / (n1 * n2), -1.0, 1.0))


def _frame_base_features(pts_raw: list[list[float]] | None) -> np.ndarray | None:
    """Compute torso-normalized upper-body coordinates and boxing geometry for one frame."""
    if not pts_raw or len(pts_raw) < 25:
        return None
    pts = np.asarray(pts_raw, dtype=np.float32)  # (33, 4): x, y, z, vis

    l_sh, r_sh = pts[11], pts[12]
    if l_sh[3] < 0.2 and r_sh[3] < 0.2:
        return None

    anchor = 0.5 * (l_sh[:3] + r_sh[:3])
    sh_width = float(np.linalg.norm(l_sh[:2] - r_sh[:2]))

    l_hip, r_hip = pts[23], pts[24]
    if l_hip[3] >= 0.3 and r_hip[3] >= 0.3:
        hip_mid = 0.5 * (l_hip[:3] + r_hip[:3])
        torso_h = float(np.linalg.norm(anchor[:2] - hip_mid[:2]))
        scale = max(torso_h, sh_width * 1.2, 0.08)
    else:
        scale = max(sh_width * 1.4, 0.12)

    feats: list[float] = []
    for idx in UPPER_LANDMARKS:
        p = pts[idx]
        feats.extend([
            float((p[0] - anchor[0]) / scale),
            float((p[1] - anchor[1]) / scale),
            float((p[2] - anchor[2]) / scale),
            float(p[3]),
        ])

    # Boxing geometry
    l_el, l_wr = pts[13], pts[15]
    r_el, r_wr = pts[14], pts[16]

    l_upper = _dist3(l_sh, l_el)
    l_lower = _dist3(l_el, l_wr)
    l_reach = _dist3(l_sh, l_wr)
    l_ext = min(1.0, l_reach / (l_upper + l_lower + 1e-6))

    r_upper = _dist3(r_sh, r_el)
    r_lower = _dist3(r_el, r_wr)
    r_reach = _dist3(r_sh, r_wr)
    r_ext = min(1.0, r_reach / (r_upper + r_lower + 1e-6))

    l_delta = (l_wr[:3] - l_sh[:3]) / scale
    r_delta = (r_wr[:3] - r_sh[:3]) / scale
    wr_sep = (l_wr[:3] - r_wr[:3]) / scale
    sh_twist = (r_sh[:3] - l_sh[:3]) / scale

    feats.extend([
        l_ext,
        r_ext,
        l_ext - r_ext,
        _elbow_cos(l_sh, l_el, l_wr),
        _elbow_cos(r_sh, r_el, r_wr),
        float(l_delta[0]), float(l_delta[1]), float(l_delta[2]),
        float(r_delta[0]), float(r_delta[1]), float(r_delta[2]),
        float(wr_sep[0]), float(wr_sep[1]), float(wr_sep[2]),
        float(sh_twist[0]), float(sh_twist[1]), float(sh_twist[2]),
    ])
    return np.asarray(feats, dtype=np.float32)


def canonicalize_facing(landmarks_payload: dict) -> tuple[dict, float]:
    """Mirror x horizontally when the boxer faces left so forward reach is always +X."""
    frames = landmarks_payload.get("frames", [])
    diffs = []
    for f in frames:
        pts = f.get("landmarks")
        if not pts or len(pts) < 17:
            continue
        mid_sh_x = 0.5 * (pts[11][0] + pts[12][0])
        mid_wr_x = 0.5 * (pts[15][0] + pts[16][0])
        diffs.append(mid_wr_x - mid_sh_x)
    facing_sign = 1.0 if (not diffs or float(np.median(diffs)) >= 0.0) else -1.0
    if facing_sign > 0:
        return landmarks_payload, facing_sign

    mirrored_frames = []
    for f in frames:
        pts = f.get("landmarks")
        if pts is None:
            mirrored_frames.append({"filename": f["filename"], "landmarks": None})
        else:
            mirrored_frames.append({
                "filename": f["filename"],
                "landmarks": [[1.0 - p[0], p[1], p[2], p[3]] for p in pts],
            })
    return {**landmarks_payload, "frames": mirrored_frames}, facing_sign


def build_temporal_features(landmarks_payload: dict, normalize_facing: bool = True) -> tuple[list[str], np.ndarray, np.ndarray]:
    """Build temporal feature matrix (N, D) and valid-pose mask (N,) for a video."""
    if normalize_facing:
        landmarks_payload, _ = canonicalize_facing(landmarks_payload)
    frames = landmarks_payload.get("frames", [])
    filenames = [f["filename"] for f in frames]
    base_list = [_frame_base_features(f.get("landmarks")) for f in frames]

    # Determine feature dimension from first valid frame
    dim = next((b.shape[0] for b in base_list if b is not None), 0)
    if dim == 0:
        return filenames, np.zeros((len(frames), 0), dtype=np.float32), np.zeros(len(frames), dtype=bool)

    valid = np.array([b is not None for b in base_list], dtype=bool)
    filled = np.zeros((len(frames), dim), dtype=np.float32)

    # Nearest-valid fill for brief single-frame pose drops when computing temporal deltas
    last_valid = None
    for i, b in enumerate(base_list):
        if b is not None:
            filled[i] = b
            last_valid = b
        elif last_valid is not None:
            filled[i] = last_valid

    next_valid = None
    for i in range(len(frames) - 1, -1, -1):
        if base_list[i] is not None:
            next_valid = base_list[i]
        elif not valid[i] and next_valid is not None:
            filled[i] = next_valid

    # Focus temporal deltas on geometry + wrist/elbow normalized coords (last 17 + wrist/elbow coords)
    # Using full base[t] plus prev/next diffs gives compact ~180-dim vector
    n = len(frames)
    temporal = np.zeros((n, dim * 3), dtype=np.float32)
    for t in range(n):
        t_m1 = max(0, t - 1)
        t_p1 = min(n - 1, t + 1)
        t_m2 = max(0, t - 2)
        t_p2 = min(n - 1, t + 2)
        vel_in = 0.5 * (filled[t] - filled[t_m1]) + 0.5 * (filled[t] - filled[t_m2])
        vel_out = 0.5 * (filled[t_p1] - filled[t]) + 0.5 * (filled[t_p2] - filled[t])
        temporal[t] = np.concatenate([filled[t], vel_in, vel_out])

    return filenames, temporal, valid


def get_model_status() -> dict:
    """Return summary of available training labels and current saved model."""
    labeled_videos = []
    total_counts = {"jab": 0, "cross": 0, "none": 0}
    if LABELS_ROOT.is_dir():
        for p in sorted(LABELS_ROOT.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                c = data.get("counts", {})
                j = int(c.get("jab", 0))
                cr = int(c.get("cross", 0))
                n = int(c.get("none", 0))
                if j + cr > 0:
                    labeled_videos.append({
                        "video": data.get("video", f"{p.stem}.mp4"),
                        "stem": p.stem,
                        "jab": j,
                        "cross": cr,
                        "none": n,
                    })
                    total_counts["jab"] += j
                    total_counts["cross"] += cr
                    total_counts["none"] += n
            except Exception:
                continue

    model_meta = None
    if MODEL_PKL_PATH.is_file() and MODEL_META_PATH.is_file():
        try:
            model_meta = json.loads(MODEL_META_PATH.read_text(encoding="utf-8"))
        except Exception:
            model_meta = None

    return {
        "pose_model_exists": POSE_TASK_PATH.is_file(),
        "labeled_videos": labeled_videos,
        "total_counts": total_counts,
        "model_trained": model_meta is not None and MODEL_PKL_PATH.is_file(),
        "model_meta": model_meta,
    }


def _make_classifier() -> VotingClassifier:
    lr = make_pipeline(
        StandardScaler(),
        LogisticRegression(max_iter=1000, C=0.25, class_weight="balanced"),
    )
    et = ExtraTreesClassifier(
        n_estimators=350,
        min_samples_leaf=2,
        class_weight="balanced_subsample",
        random_state=42,
        n_jobs=-1,
    )
    return VotingClassifier(
        estimators=[("lr", lr), ("et", et)],
        voting="soft",
        weights=[0.6, 0.4],
    )


def train_model() -> dict:
    """Train a multi-class Jab/Cross/None classifier across all labeled videos."""
    status = get_model_status()
    if not status["labeled_videos"]:
        raise ValueError("No labeled videos with Jab or Cross tags found yet.")

    X_parts = []
    y_parts = []
    video_ids = []
    skipped_missing_pose = 0

    for item in status["labeled_videos"]:
        stem = item["stem"]
        label_path = LABELS_ROOT / f"{stem}.json"
        label_data = json.loads(label_path.read_text(encoding="utf-8"))
        fps = float(label_data.get("fps") or 15.0)
        labels_map = label_data.get("labels", {})

        lm_path = ensure_landmarks(stem, fps=fps)
        lm_payload = json.loads(lm_path.read_text(encoding="utf-8"))
        filenames, X_vid, valid_mask = build_temporal_features(lm_payload)
        if X_vid.shape[1] == 0:
            continue

        # Identify transition frames adjacent to jab/cross peaks so they don't pollute `none`
        punch_indices = {
            i for i, fname in enumerate(filenames)
            if labels_map.get(fname) in ("jab", "cross")
        }
        boundary_indices = set()
        for pi in punch_indices:
            for d in (-1, 1):
                if 0 <= pi + d < len(filenames) and (pi + d) not in punch_indices:
                    boundary_indices.add(pi + d)

        for i, fname in enumerate(filenames):
            lbl = labels_map.get(fname)
            if lbl not in CLASSES:
                continue
            if lbl == "none" and i in boundary_indices:
                continue
            if not valid_mask[i]:
                skipped_missing_pose += 1
                continue
            X_parts.append(X_vid[i])
            y_parts.append(CLASSES.index(lbl))
            video_ids.append(stem)

    if not X_parts:
        raise ValueError("No valid pose frames found across labeled videos.")

    X = np.vstack(X_parts)
    y = np.asarray(y_parts, dtype=np.int64)
    present_classes = sorted(set(y.tolist()))
    if len(present_classes) < 2:
        raise ValueError("Need at least 2 classes (e.g. jab/cross and none) to train.")

    clf = _make_classifier()

    # Cross-validation metrics (when enough samples per class exist)
    cv_summary = {}
    min_class_count = min(int(np.sum(y == c)) for c in present_classes)
    if min_class_count >= 3:
        n_splits = min(5, min_class_count)
        skf = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
        oof_pred = np.zeros_like(y)
        for tr, va in skf.split(X, y):
            fold_clf = _make_classifier()
            fold_clf.fit(X[tr], y[tr])
            oof_pred[va] = fold_clf.predict(X[va])
        report = classification_report(
            y,
            oof_pred,
            labels=present_classes,
            target_names=[CLASSES[c] for c in present_classes],
            output_dict=True,
            zero_division=0,
        )
        cv_summary = {
            "folds": n_splits,
            "macro_f1": round(float(f1_score(y, oof_pred, average="macro", zero_division=0)), 3),
            "per_class": {
                CLASSES[c]: {
                    "precision": round(float(report[CLASSES[c]]["precision"]), 3),
                    "recall": round(float(report[CLASSES[c]]["recall"]), 3),
                    "f1": round(float(report[CLASSES[c]]["f1-score"]), 3),
                    "support": int(report[CLASSES[c]]["support"]),
                }
                for c in present_classes
            },
        }

    clf.fit(X, y)

    MODELS_ROOT.mkdir(parents=True, exist_ok=True)
    _archive_current_model()
    with MODEL_PKL_PATH.open("wb") as fh:
        pickle.dump(
            {
                "classifier": clf,
                "classes": CLASSES,
                "feature_dim": int(X.shape[1]),
                "facing_normalized": True,
            },
            fh,
        )

    meta = {
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "videos_used": [v["video"] for v in status["labeled_videos"]],
        "num_videos": len(status["labeled_videos"]),
        "samples_total": int(len(y)),
        "samples_per_class": {CLASSES[c]: int(np.sum(y == c)) for c in present_classes},
        "skipped_missing_pose": skipped_missing_pose,
        "feature_dim": int(X.shape[1]),
        "cv": cv_summary,
    }
    MODEL_META_PATH.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def _archive_current_model() -> Path | None:
    """Snapshot the existing model into models/version_<N>/ before overwriting."""
    if not MODEL_PKL_PATH.is_file() or not MODEL_META_PATH.is_file():
        return None
    try:
        current_trained_at = json.loads(MODEL_META_PATH.read_text(encoding="utf-8")).get("trained_at")
    except Exception:
        current_trained_at = None

    max_ver = 0
    for item in MODELS_ROOT.iterdir():
        if not item.is_dir() or not item.name.startswith("version_"):
            continue
        suffix = item.name.split("version_", 1)[1]
        if suffix.isdigit():
            max_ver = max(max_ver, int(suffix))
        meta_file = item / "punch_classifier_meta.json"
        if current_trained_at and meta_file.is_file():
            try:
                if json.loads(meta_file.read_text(encoding="utf-8")).get("trained_at") == current_trained_at:
                    return item
            except Exception:
                pass

    dest = MODELS_ROOT / f"version_{max_ver + 1}"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(MODEL_PKL_PATH, dest / MODEL_PKL_PATH.name)
    shutil.copy2(MODEL_META_PATH, dest / MODEL_META_PATH.name)
    return dest


def predict_video(
    video_stem: str,
    fps: float = 15.0,
    threshold: float = 0.45,
    peak_only: bool = True,
    nms_radius: int = 2,
) -> dict:
    """Run trained classifier on `video_stem` and return predicted frame tags."""
    if not MODEL_PKL_PATH.is_file():
        raise FileNotFoundError("No trained model yet. Label at least 1 video and click Train Model first.")

    with MODEL_PKL_PATH.open("rb") as fh:
        bundle = pickle.load(fh)
    clf = bundle["classifier"]
    model_classes = list(clf.classes_)

    lm_path = ensure_landmarks(video_stem, fps=fps)
    lm_payload = json.loads(lm_path.read_text(encoding="utf-8"))
    normalize_facing = bool(bundle.get("facing_normalized", False))
    filenames, X_vid, valid_mask = build_temporal_features(lm_payload, normalize_facing=normalize_facing)
    n = len(filenames)
    if n == 0 or X_vid.shape[1] != bundle["feature_dim"]:
        raise ValueError("Feature mismatch or empty frames; try re-splitting and retraining.")

    probs = np.zeros((n, len(CLASSES)), dtype=np.float32)
    probs[:, 0] = 1.0  # default 'none' when pose missing
    if np.any(valid_mask):
        raw_probs = clf.predict_proba(X_vid[valid_mask])
        mapped = np.zeros((int(np.sum(valid_mask)), len(CLASSES)), dtype=np.float32)
        for col_idx, cls_id in enumerate(model_classes):
            if 0 <= cls_id < len(CLASSES):
                mapped[:, cls_id] = raw_probs[:, col_idx]
        probs[valid_mask] = mapped

    # Candidate punch class per frame: jab (1) or cross (2)
    punch_scores = np.maximum(probs[:, 1], probs[:, 2])
    punch_cls = np.where(probs[:, 1] >= probs[:, 2], 1, 2)

    predicted = ["none"] * n
    if peak_only:
        # Local maximum NMS so each punch yields 1 clean peak frame (jab/cross)
        order = np.argsort(-punch_scores)
        blocked = np.zeros(n, dtype=bool)
        for idx in order:
            if punch_scores[idx] < threshold:
                break
            if blocked[idx] or not valid_mask[idx]:
                continue
            predicted[idx] = CLASSES[int(punch_cls[idx])]
            lo = max(0, idx - nms_radius)
            hi = min(n, idx + nms_radius + 1)
            blocked[lo:hi] = True
    else:
        for idx in range(n):
            if valid_mask[idx] and punch_scores[idx] >= threshold:
                predicted[idx] = CLASSES[int(punch_cls[idx])]

    labels = {filenames[i]: predicted[i] for i in range(n)}
    counts = {
        "jab": sum(1 for v in predicted if v == "jab"),
        "cross": sum(1 for v in predicted if v == "cross"),
        "none": sum(1 for v in predicted if v == "none"),
    }
    return {
        "video_stem": video_stem,
        "detected_pose_frames": int(np.sum(valid_mask)),
        "total_frames": n,
        "counts": counts,
        "labels": labels,
    }
