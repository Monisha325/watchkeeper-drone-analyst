"""Build seed SQLite databases:
1. data/seed.db       - Default simulated patrol day (scripted day/night events & simulated telemetry).
2. data/video_seed.db - Real drone video (property.mp4 sampled frames, cached Gemini vision, simulated orbiting telemetry).
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from watchkeeper.llm import ModelAdapter
from watchkeeper.pipeline import WatchkeeperPipeline
from watchkeeper.schemas import FrameInput, SourceType, TelemetryPoint

BASE_DIR = Path(__file__).resolve().parent.parent
SEED_DB_PATH = BASE_DIR / "data" / "seed.db"
VIDEO_SEED_DB_PATH = BASE_DIR / "data" / "video_seed.db"
MANIFEST_PATH = BASE_DIR / "data" / "video_manifest.json"


def build_simulated_patrol_database(db_path: Path = SEED_DB_PATH) -> Path:
    """Build the default simulated day/night patrol database with deterministic scripted frames."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    pipeline = WatchkeeperPipeline(db_path=db_path, enable_memory=True, enable_verification=False)
    try:
        prev_night = datetime(2026, 12, 13, 23, 57, 30, tzinfo=timezone.utc)
        base_day = datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)
        sample_frames = [
            # Multi-frame dwell starting before midnight (23:57:30 -> 00:01:05 = 215s >= 180s) -> MEDIUM at 00:01
            FrameInput(
                frame_id="f001a",
                timestamp=prev_night,
                text="Person spotted at main gate",
                telemetry=TelemetryPoint(timestamp=prev_night, x=50, y=10, altitude_m=24, battery_pct=90, source="simulated"),
            ),
            FrameInput(
                frame_id="f001b",
                timestamp=datetime(2026, 12, 13, 23, 58, 50, tzinfo=timezone.utc),
                text="Person lingering at main gate",
                telemetry=TelemetryPoint(
                    timestamp=datetime(2026, 12, 13, 23, 58, 50, tzinfo=timezone.utc),
                    x=50,
                    y=10,
                    altitude_m=24,
                    battery_pct=89,
                    source="simulated",
                ),
            ),
            FrameInput(
                frame_id="f001c",
                timestamp=base_day.replace(hour=0, minute=0, second=10),
                text="Person lingering at main gate",
                telemetry=TelemetryPoint(
                    timestamp=base_day.replace(hour=0, minute=0, second=10),
                    x=50,
                    y=10,
                    altitude_m=24,
                    battery_pct=89,
                    source="simulated",
                ),
            ),
            FrameInput(
                frame_id="f001d",
                timestamp=base_day.replace(hour=0, minute=1, second=5),
                text="Person loitering at main gate",
                telemetry=TelemetryPoint(
                    timestamp=base_day.replace(hour=0, minute=1, second=5),
                    x=50,
                    y=10,
                    altitude_m=24,
                    battery_pct=88,
                    source="simulated",
                ),
            ),
            FrameInput(
                frame_id="f002",
                timestamp=base_day.replace(hour=1, minute=15),
                text="Silver Honda Accord plate OAK-104 spotted at driveway",
                telemetry=TelemetryPoint(
                    timestamp=base_day.replace(hour=1, minute=15),
                    x=50,
                    y=35,
                    altitude_m=26,
                    battery_pct=84,
                    source="simulated",
                ),
            ),
            FrameInput(
                frame_id="f003",
                timestamp=base_day.replace(hour=10, minute=30),
                text="Delivery courier with package at main gate",
                duration_seconds=120,
                telemetry=TelemetryPoint(
                    timestamp=base_day.replace(hour=10, minute=30),
                    x=48,
                    y=12,
                    altitude_m=22,
                    battery_pct=80,
                    source="simulated",
                ),
            ),
            FrameInput(
                frame_id="f004",
                timestamp=base_day.replace(hour=12, minute=0),
                text="Blue Ford F150 spotted at garage",
                telemetry=TelemetryPoint(
                    timestamp=base_day.replace(hour=12, minute=0),
                    x=25,
                    y=70,
                    altitude_m=25,
                    battery_pct=76,
                    source="simulated",
                ),
            ),
            FrameInput(
                frame_id="f005",
                timestamp=base_day.replace(hour=15, minute=40),
                text="Blue Ford F150 entering driveway",
                telemetry=TelemetryPoint(
                    timestamp=base_day.replace(hour=15, minute=40),
                    x=50,
                    y=40,
                    altitude_m=25,
                    battery_pct=71,
                    source="simulated",
                ),
            ),
            FrameInput(
                frame_id="f006",
                timestamp=base_day.replace(hour=22, minute=20),
                text="Person spotted near restricted zone",
                telemetry=TelemetryPoint(
                    timestamp=base_day.replace(hour=22, minute=20),
                    x=80,
                    y=85,
                    altitude_m=20,
                    battery_pct=65,
                    source="simulated",
                ),
            ),
        ]
        pipeline.process_batch(sample_frames)
        pipeline.db.set_meta(
            "clip_title",
            "Simulated patrol day (scripted day & night patrol, simulated telemetry)",
        )
    finally:
        pipeline.close()
    return db_path


def build_video_database(db_path: Path = VIDEO_SEED_DB_PATH, pace_s: float = 4.2) -> Path:
    """Build the real drone video database from property.mp4 frames and cached Gemini responses."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    if not MANIFEST_PATH.exists():
        from scripts.sample_video import main as sample_main

        sample_main()

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    adapter = ModelAdapter()
    pipeline = WatchkeeperPipeline(db_path=db_path, enable_memory=True, enable_verification=False)

    log_lines: list[str] = []
    alert_summaries: list[str] = []
    try:
        for item in manifest:
            fid = item["frame_id"]
            ts = datetime.fromisoformat(item["timestamp"])
            img_rel = item["image_path"]
            img_path = BASE_DIR / img_rel
            tel = TelemetryPoint.model_validate(item["telemetry"])

            obs, metrics = adapter.analyze_image(
                image_bytes=img_path.read_bytes(),
                frame_id=fid,
                timestamp=ts,
                image_path=img_rel,
                allow_fallback=True,
            )
            if not metrics.get("cache_hit") and pace_s > 0:
                time.sleep(pace_s)

            fused, alerts = pipeline.process_frame(
                FrameInput(
                    frame_id=fid,
                    timestamp=ts,
                    text=f"Video frame {fid}",
                    source_type=SourceType.VIDEO,
                    telemetry=tel,
                ),
                parser_used=obs.parser_used,
                observation_override=obs,
            )
            log_lines.append(fused.log_line)
            for a in alerts:
                if a.status.value != "SUPPRESSED":
                    alert_summaries.append(f"[{a.severity.value}] {a.summary}")

        ai_summary, summary_provider = adapter.summarize_patrol(log_lines, alert_summaries)
        pipeline.db.set_meta("ai_summary", ai_summary)
        pipeline.db.set_meta("ai_summary_provider", summary_provider)
        pipeline.db.set_meta(
            "clip_title",
            "Drone House in the Suburbs (Pexels #17170558 — daytime clip, simulated orbiting telemetry)",
        )
    finally:
        pipeline.close()
    return db_path


def build_seed_database(
    db_path: Path = SEED_DB_PATH,
    video_db_path: Path = VIDEO_SEED_DB_PATH,
    pace_s: float = 4.2,
) -> Path:
    """Build both the simulated patrol seed DB and the real drone video DB."""
    build_simulated_patrol_database(db_path=db_path)
    build_video_database(db_path=video_db_path, pace_s=pace_s)
    return db_path


if __name__ == "__main__":
    out = build_seed_database()
    print(f"Built simulated seed DB at {out} and video DB at {VIDEO_SEED_DB_PATH}")
