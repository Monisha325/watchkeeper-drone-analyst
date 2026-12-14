"""Phase 2 unit tests for entity memory ('possibly the same') and simulated second-look verification."""

from datetime import datetime, timedelta, timezone

from watchkeeper.pipeline import WatchkeeperPipeline
from watchkeeper.schemas import AlertStatus, FrameInput, MatchConfidenceLabel, Severity, TelemetryPoint


def test_memory_exact_plate_same_vs_unplated_possibly_the_same() -> None:
    p = WatchkeeperPipeline(db_path=":memory:", enable_memory=True)
    try:
        t1 = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
        t2 = datetime(2026, 12, 14, 14, 0, tzinfo=timezone.utc)

        # Unplated truck returning 4 hours later -> 'possibly the same' (never silently merged)
        p.process_frame(FrameInput(frame_id="m1", timestamp=t1, text="Blue Ford F150 spotted at garage"))
        _, a2 = p.process_frame(FrameInput(frame_id="m2", timestamp=t2, text="Blue Ford F150 entering driveway"))
        assert len(a2) == 1
        assert a2[0].rule_id == "R3_repeat_unknown_vehicle_same_day"
        assert "possibly the same" in a2[0].history_note.lower()

        entities = p.db.conn.execute("SELECT match_status FROM entities ORDER BY first_seen ASC").fetchall()
        assert entities[1]["match_status"] == MatchConfidenceLabel.POSSIBLY_THE_SAME.value

        # Exact plate match across visits -> confirmed 'same'
        p.process_frame(FrameInput(frame_id="m3", timestamp=t1, text="Red pickup plate TRK-55 at main gate"))
        _, a4 = p.process_frame(FrameInput(frame_id="m4", timestamp=t2, text="Red pickup plate TRK-55 at main gate"))
        assert len(a4) == 1
        assert "confirmed match" in a4[0].history_note.lower()
    finally:
        p.close()


def test_memory_different_color_vehicle_never_merged() -> None:
    p = WatchkeeperPipeline(db_path=":memory:", enable_memory=True)
    try:
        t1 = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
        t2 = datetime(2026, 12, 14, 14, 0, tzinfo=timezone.utc)
        _, a1 = p.process_frame(FrameInput(frame_id="d1", timestamp=t1, text="Blue Ford F150 at main gate"))
        _, a2 = p.process_frame(FrameInput(frame_id="d2", timestamp=t2, text="Red Ford F150 at main gate"))
        assert a1 == [] and a2 == []
    finally:
        p.close()


def test_simulated_second_look_dismisses_false_alarm_and_confirms_real_threat() -> None:
    p = WatchkeeperPipeline(db_path=":memory:", enable_memory=True, enable_verification=True)
    try:
        t0 = datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc)

        # Low-confidence restricted-zone sighting -> PENDING_VERIFICATION -> empty follow-up -> DISMISSED
        _, alerts = p.process_frame(
            FrameInput(
                frame_id="v1",
                timestamp=t0,
                text="Blurry person near restricted zone [conf=0.50]",
                telemetry=TelemetryPoint(timestamp=t0, x=80, y=85),
            )
        )
        assert len(alerts) == 1
        assert alerts[0].status == AlertStatus.PENDING_VERIFICATION

        resolved = p.run_second_look(
            alerts[0],
            FrameInput(
                frame_id="v1_look2",
                timestamp=t0 + timedelta(seconds=10),
                text="Empty restricted zone",
                telemetry=TelemetryPoint(timestamp=t0 + timedelta(seconds=10), x=80, y=85),
            ),
            simulated=True,
        )
        assert resolved.status == AlertStatus.DISMISSED
        assert resolved.verification_steps[0].simulated is True
        assert "Simulated second look" in resolved.verification_steps[0].notes

        # Real threat confirmed on follow-up -> VERIFIED
        t1 = t0 + timedelta(minutes=10)
        _, alerts2 = p.process_frame(
            FrameInput(
                frame_id="v2",
                timestamp=t1,
                text="Unclear person at perimeter [conf=0.55]",
                telemetry=TelemetryPoint(timestamp=t1, x=5, y=50),
            )
        )
        assert alerts2[0].status == AlertStatus.PENDING_VERIFICATION
        resolved2 = p.run_second_look(
            alerts2[0],
            FrameInput(
                frame_id="v2_look2",
                timestamp=t1 + timedelta(seconds=10),
                text="Person spotted at perimeter [conf=0.92]",
                telemetry=TelemetryPoint(timestamp=t1 + timedelta(seconds=10), x=5, y=50),
            ),
            simulated=True,
        )
        assert resolved2.status == AlertStatus.VERIFIED

        # Smoke/fire bypasses verification even at low confidence
        t2 = t0 + timedelta(minutes=20)
        _, fire_alerts = p.process_frame(
            FrameInput(frame_id="v_fire", timestamp=t2, text="Unclear smoke near courtyard [conf=0.48]")
        )
        assert len(fire_alerts) == 1
        assert fire_alerts[0].severity == Severity.CRITICAL
        assert fire_alerts[0].status == AlertStatus.OPEN
    finally:
        p.close()


def test_orbiting_drone_same_parked_car_across_angles_not_repeat_visit() -> None:
    """Orbiting camera viewing one stationary car from multiple angles must not count repeat visits."""
    from watchkeeper.schemas import DetectedObject, Observation, SourceType

    p = WatchkeeperPipeline(db_path=":memory:", enable_memory=True)
    try:
        t0 = datetime(2026, 12, 14, 14, 0, 0, tzinfo=timezone.utc)
        angles = [
            ("o1", 0, (90.0, 50.0), "driveway"),
            ("o2", 10, (50.0, 90.0), "courtyard"),
            ("o3", 20, (10.0, 50.0), "driveway"),
            ("o4", 30, (50.0, 10.0), "main_gate"),
        ]
        for fid, sec, (dx, dy), cue in angles:
            ts = t0 + timedelta(seconds=sec)
            obs = Observation(
                frame_id=fid,
                timestamp=ts,
                source_type=SourceType.VIDEO,
                objects=[DetectedObject(object_type="car", color="white", activity="stationary", zone_cue=cue, confidence=0.92)],
                parser_used="gemini-3.5-flash-lite",
            )
            fused, alerts = p.process_frame(
                FrameInput(
                    frame_id=fid,
                    timestamp=ts,
                    text=f"Video {fid}",
                    source_type=SourceType.VIDEO,
                    telemetry=TelemetryPoint(timestamp=ts, x=dx, y=dy, source="simulated"),
                ),
                observation_override=obs,
            )
            # Video zone must come from camera visual cue, not fixed drone GPS coords
            assert fused.zone == cue
            assert alerts == []

        state = p.db.get_site_state()
        assert state.visit_counts_today.get("White car", 0) <= 1
    finally:
        p.close()
