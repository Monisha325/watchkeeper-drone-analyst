"""Sample frames from property.mp4 into data/video_frames/ and write data/video_manifest.json."""

from __future__ import annotations

import json
from pathlib import Path

from watchkeeper.video import sample_video_frames

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CLIP = BASE_DIR / "property.mp4"
OUT_DIR = BASE_DIR / "data" / "video_frames"
MANIFEST_PATH = BASE_DIR / "data" / "video_manifest.json"


def main(clip_path: Path = DEFAULT_CLIP) -> None:
    frames = sample_video_frames(clip_path, OUT_DIR, interval_seconds=5.0, min_diff_mean=1.5, max_frames=8)
    MANIFEST_PATH.write_text(json.dumps(frames, indent=2), encoding="utf-8")
    print(f"Sampled {len(frames)} frames from {clip_path.name} into {OUT_DIR}")


if __name__ == "__main__":
    main()
