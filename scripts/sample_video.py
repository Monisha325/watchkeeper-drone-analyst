"""Sample frames from the downloaded licensed drone clip into data/video_frames/."""

from __future__ import annotations

import json
from pathlib import Path

from watchkeeper.video import sample_video_frames

DEFAULT_CLIP = Path(
    r"C:\Users\patna\.gemini\antigravity\brain\884dc8a7-e202-4ecc-a902-a6bcbc5dc1d0\scratch\koln.webm"
)
OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "video_frames"
MANIFEST_PATH = Path(__file__).resolve().parent.parent / "data" / "video_manifest.json"


def main(clip_path: Path = DEFAULT_CLIP) -> None:
    frames = sample_video_frames(clip_path, OUT_DIR, interval_seconds=2.5, min_diff_mean=1.5, max_frames=22)
    MANIFEST_PATH.write_text(json.dumps(frames, indent=2), encoding="utf-8")
    print(f"Sampled {len(frames)} frames into {OUT_DIR} and saved manifest to {MANIFEST_PATH}")


if __name__ == "__main__":
    main()
