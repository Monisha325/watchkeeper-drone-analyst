"""Tests for telemetry time-sync, 2D zone mapping, missing telemetry, and out-of-order frames."""

from datetime import datetime, timedelta, timezone

from watchkeeper.pipeline import WatchkeeperPipeline
from watchkeeper.schemas import FrameInput, TelemetryPoint, TelemetryStatus
from watchkeeper.telemetry import PropertyMap, sync_telemetry


def test_zone_mapping_all_property_zones() -> None:
    pmap = PropertyMap()
    assert pmap.map_coords_to_zone(50, 10) == "main_gate"
    assert pmap.map_coords_to_zone(50, 35) == "driveway"
    assert pmap.map_coords_to_zone(25, 70) == "garage"
    assert pmap.map_coords_to_zone(60, 65) == "courtyard"
    assert pmap.map_coords_to_zone(80, 85) == "restricted_zone"
    assert pmap.map_coords_to_zone(5, 50) == "perimeter"
    assert pmap.map_coords_to_zone(120, 50) == "outside_property"


def test_sync_telemetry_exact_interpolated_and_missing() -> None:
    t0 = datetime(2026, 12, 14, 12, 0, 0, tzinfo=timezone.utc)
    stream = [TelemetryPoint(timestamp=t0, x=25, y=70)]

    pt, status = sync_telemetry(t0, stream, max_delta_seconds=15)
    assert pt is not None and status == TelemetryStatus.SYNCED

    pt2, status2 = sync_telemetry(t0 + timedelta(seconds=8), stream, max_delta_seconds=15)
    assert pt2 is not None and status2 == TelemetryStatus.INTERPOLATED

    pt3, status3 = sync_telemetry(t0 + timedelta(seconds=30), stream, max_delta_seconds=15)
    assert pt3 is None and status3 == TelemetryStatus.MISSING


def test_missing_telemetry_uses_zone_cue_and_out_of_order_flagged() -> None:
    t1 = datetime(2026, 12, 14, 12, 5, 0, tzinfo=timezone.utc)
    t0 = datetime(2026, 12, 14, 12, 2, 0, tzinfo=timezone.utc)
    pipeline = WatchkeeperPipeline(db_path=":memory:")
    try:
        f1, _ = pipeline.process_frame(FrameInput(frame_id="f1", timestamp=t1, text="Blue truck at garage"))
        assert f1.telemetry_status == TelemetryStatus.MISSING
        assert f1.zone == "garage"
        assert f1.out_of_order is False

        f0, _ = pipeline.process_frame(FrameInput(frame_id="f0", timestamp=t0, text="Blue truck at main gate"))
        assert f0.out_of_order is True
        assert f0.zone == "main_gate"
    finally:
        pipeline.close()
