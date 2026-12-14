"""Video frame sampling (with near-duplicate skipping), high-res cropping, and simulated telemetry."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np

from watchkeeper.schemas import TelemetryPoint


def sample_video_frames(
    video_path: Path,
    out_dir: Path,
    interval_seconds: float = 2.5,
    min_diff_mean: float = 2.0,
    max_frames: int = 24,
    target_width: int = 1280,
) -> list[dict]:
    """
    Sample frames from a video clip at a fixed interval, skipping near-identical frames.
    Returns metadata dicts including simulated drone telemetry.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open video: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    step_frames = max(1, int(round(fps * interval_seconds)))

    prev_gray = None
    sampled: list[dict] = []
    skipped_near_identical = 0
    base_ts = datetime(2026, 12, 14, 14, 0, 0, tzinfo=timezone.utc)

    idx = 0
    while idx < total_frames and len(sampled) < max_frames:
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok:
            break

        gray = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY)
        if prev_gray is not None:
            diff = float(np.mean(cv2.absdiff(gray, prev_gray)))
            if diff < min_diff_mean:
                skipped_near_identical += 1
                idx += step_frames
                continue
        prev_gray = gray

        h, w = frame.shape[:2]
        if w > target_width:
            scale = target_width / float(w)
            resized = cv2.resize(frame, (target_width, int(round(h * scale))))
        else:
            resized = frame

        seq = len(sampled) + 1
        frame_id = f"vf_{seq:03d}"
        out_path = out_dir / f"{frame_id}.jpg"
        cv2.imwrite(str(out_path), resized, [int(cv2.IMWRITE_JPEG_QUALITY), 88])

        t_sec = idx / fps
        ts = base_ts + timedelta(seconds=round(t_sec, 1))
        # Simulated overhead patrol trajectory across driveway/main_gate
        sim_x = round(35.0 + 30.0 * (seq / max(1, max_frames)), 1)
        sim_y = round(20.0 + 25.0 * abs(np.sin(seq * 0.3)), 1)
        tel = TelemetryPoint(
            timestamp=ts,
            x=sim_x,
            y=sim_y,
            altitude_m=45.0,
            battery_pct=round(92.0 - seq * 0.4, 1),
            geofence_ok=True,
            video_link_ok=True,
            source="simulated",
        )
        sampled.append(
            {
                "frame_id": frame_id,
                "video_time_s": round(t_sec, 2),
                "timestamp": ts.isoformat(),
                "image_path": str(out_path),
                "skipped_before": skipped_near_identical,
                "telemetry": tel.model_dump(mode="json"),
            }
        )
        idx += step_frames

    cap.release()
    return sampled


def crop_image_bytes(
    image_path: Path,
    crop_box: tuple[float, float, float, float],
) -> bytes:
    """Crop a normalized [x1, y1, x2, y2] region from an image for a real second-look zoom."""
    img = cv2.imread(str(image_path))
    if img is None:
        raise FileNotFoundError(f"Image not found: {image_path}")
    h, w = img.shape[:2]
    x1 = max(0, min(w - 1, int(round(crop_box[0] * w))))
    y1 = max(0, min(h - 1, int(round(crop_box[1] * h))))
    x2 = max(x1 + 16, min(w, int(round(crop_box[2] * w))))
    y2 = max(y1 + 16, min(h, int(round(crop_box[3] * h))))
    crop = img[y1:y2, x1:x2]
    ok, buf = cv2.imencode(".jpg", crop, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    if not ok:
        raise RuntimeError("Failed to encode cropped image")
    return buf.tobytes()
