"""Build deterministic seed SQLite database for Phase 1 skeleton & zero-quota demo."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from watchkeeper.pipeline import WatchkeeperPipeline
from watchkeeper.schemas import FrameInput, TelemetryPoint

SEED_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "seed.db"


def build_seed_database(db_path: Path = SEED_DB_PATH) -> Path:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    pipeline = WatchkeeperPipeline(db_path=db_path)
    try:
        prev_night = datetime(2026, 12, 13, 23, 57, 30, tzinfo=timezone.utc)
        base_day = datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)
        sample_frames = [
            # Multi-frame dwell starting before midnight (23:57:30 -> 00:01:05 = 215s >= 180s) -> MEDIUM at 00:01
            FrameInput(
                frame_id="f001a",
                timestamp=prev_night,
                text="Person spotted at main gate",
                telemetry=TelemetryPoint(timestamp=prev_night, x=50, y=10, altitude_m=24, battery_pct=90),
            ),
            FrameInput(
                frame_id="f001b",
                timestamp=datetime(2026, 12, 13, 23, 58, 50, tzinfo=timezone.utc),
                text="Person lingering at main gate",
                telemetry=TelemetryPoint(timestamp=datetime(2026, 12, 13, 23, 58, 50, tzinfo=timezone.utc), x=50, y=10, altitude_m=24, battery_pct=89),
            ),
            FrameInput(
                frame_id="f001c",
                timestamp=base_day.replace(hour=0, minute=0, second=10),
                text="Person lingering at main gate",
                telemetry=TelemetryPoint(timestamp=base_day.replace(hour=0, minute=0, second=10), x=50, y=10, altitude_m=24, battery_pct=89),
            ),
            FrameInput(
                frame_id="f001d",
                timestamp=base_day.replace(hour=0, minute=1, second=5),
                text="Person loitering at main gate",
                telemetry=TelemetryPoint(timestamp=base_day.replace(hour=0, minute=1, second=5), x=50, y=10, altitude_m=24, battery_pct=88),
            ),
            FrameInput(
                frame_id="f002",
                timestamp=base_day.replace(hour=1, minute=15),
                text="Silver Honda Accord plate OAK-104 spotted at driveway",
                telemetry=TelemetryPoint(timestamp=base_day.replace(hour=1, minute=15), x=50, y=35, altitude_m=26, battery_pct=84),
            ),
            FrameInput(
                frame_id="f003",
                timestamp=base_day.replace(hour=10, minute=30),
                text="Delivery courier with package at main gate",
                duration_seconds=120,
                telemetry=TelemetryPoint(timestamp=base_day.replace(hour=10, minute=30), x=48, y=12, altitude_m=22, battery_pct=80),
            ),
            FrameInput(
                frame_id="f004",
                timestamp=base_day.replace(hour=12, minute=0),
                text="Blue Ford F150 spotted at garage",
                telemetry=TelemetryPoint(timestamp=base_day.replace(hour=12, minute=0), x=25, y=70, altitude_m=25, battery_pct=76),
            ),
            FrameInput(
                frame_id="f005",
                timestamp=base_day.replace(hour=15, minute=40),
                text="Blue Ford F150 entering driveway",
                telemetry=TelemetryPoint(timestamp=base_day.replace(hour=15, minute=40), x=50, y=40, altitude_m=25, battery_pct=71),
            ),
            FrameInput(
                frame_id="f006",
                timestamp=base_day.replace(hour=22, minute=20),
                text="Person spotted near restricted zone",
                telemetry=TelemetryPoint(timestamp=base_day.replace(hour=22, minute=20), x=80, y=85, altitude_m=20, battery_pct=65),
            ),
        ]
        pipeline.process_batch(sample_frames)
    finally:
        pipeline.close()
    return db_path


if __name__ == "__main__":
    out = build_seed_database()
    print(f"Built seed database at {out}")
