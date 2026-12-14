"""Tests for text frame parsing, schema validation, and audit log wording."""

from datetime import datetime, timezone

from watchkeeper.pipeline import WatchkeeperPipeline
from watchkeeper.schemas import FrameInput, TelemetryPoint
from watchkeeper.text_parser import parse_text_frame


def test_truck_logged_correctly() -> None:
    """Compliance check: exact log wording 'Blue Ford F150 spotted at garage, 12:00.'"""
    ts = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    pipeline = WatchkeeperPipeline(db_path=":memory:")
    try:
        fused, alerts = pipeline.process_frame(
            FrameInput(
                frame_id="f_truck_1",
                timestamp=ts,
                text="Frame 1: blue Ford F150 spotted at garage",
                telemetry=TelemetryPoint(timestamp=ts, x=25.0, y=70.0),
            )
        )
        assert fused.zone == "garage"
        assert fused.log_line == "Blue Ford F150 spotted at garage, 12:00."
        assert fused.observation.objects[0].object_type == "truck"
        assert fused.observation.objects[0].color == "blue"
        assert fused.observation.objects[0].make_model == "Ford F150"
        assert alerts == []
    finally:
        pipeline.close()


def test_empty_frame_and_low_confidence_cues() -> None:
    ts = datetime(2026, 12, 14, 14, 0, tzinfo=timezone.utc)
    empty_obs = parse_text_frame("f_empty", ts, "Nothing detected in driveway")
    assert empty_obs.objects == []

    uncertain_obs = parse_text_frame("f_blur", ts, "Blurry person near perimeter [conf=0.52]")
    assert len(uncertain_obs.objects) == 1
    assert uncertain_obs.objects[0].object_type == "person"
    assert uncertain_obs.objects[0].confidence == 0.52
    assert uncertain_obs.objects[0].zone_cue == "perimeter"
