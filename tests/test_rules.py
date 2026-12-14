"""Tests for all 7 starting rules, known-entity overrides, deduplication, and changed inputs."""

from datetime import datetime, timedelta, timezone

from watchkeeper.pipeline import WatchkeeperPipeline
from watchkeeper.schemas import AlertStatus, FrameInput, Severity, TelemetryPoint


def test_alert_raised_at_midnight() -> None:
    """Compliance check: Rule 1 exact alert wording 'Person loitering at main gate, 00:01.'"""
    ts = datetime(2026, 12, 14, 0, 1, tzinfo=timezone.utc)
    pipeline = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, alerts = pipeline.process_frame(
            FrameInput(
                frame_id="f_mid",
                timestamp=ts,
                text="Person loitering at main gate",
                duration_seconds=90,
                telemetry=TelemetryPoint(timestamp=ts, x=50, y=10),
            )
        )
        assert len(alerts) == 1
        assert alerts[0].rule_id == "R1_night_gate_loitering"
        assert alerts[0].severity == Severity.HIGH
        assert alerts[0].summary == "Person loitering at main gate, 00:01."
    finally:
        pipeline.close()


def test_changed_inputs_threshold_sensitivity_for_loitering() -> None:
    """Changing duration from 45s (below 60s threshold) to 75s flips alert decision."""
    ts = datetime(2026, 12, 14, 23, 30, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, under = p.process_frame(
            FrameInput(frame_id="f_u", timestamp=ts, text="Person lingering at main gate", duration_seconds=45)
        )
        assert under == []

        _, over = p.process_frame(
            FrameInput(frame_id="f_o", timestamp=ts + timedelta(seconds=30), text="Person lingering at main gate", duration_seconds=75)
        )
        assert len(over) == 1
        assert over[0].rule_id == "R1_night_gate_loitering"
    finally:
        p.close()


def test_r2_night_unknown_vehicle_vs_resident_suppression() -> None:
    ts = datetime(2026, 12, 14, 2, 15, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        # Unknown truck inside driveway at night -> HIGH alert
        _, unk_alerts = p.process_frame(
            FrameInput(
                frame_id="f_unk",
                timestamp=ts,
                text="Red pickup spotted in driveway",
                telemetry=TelemetryPoint(timestamp=ts, x=50, y=35),
            )
        )
        assert len(unk_alerts) == 1
        assert unk_alerts[0].rule_id == "R2_night_unknown_vehicle_inside"
        assert unk_alerts[0].status == AlertStatus.OPEN
        assert unk_alerts[0].severity == Severity.HIGH

        # Known resident Silver Honda Accord at night -> suppressed
        _, res_alerts = p.process_frame(
            FrameInput(
                frame_id="f_res",
                timestamp=ts + timedelta(minutes=5),
                text="Silver Honda Accord spotted in driveway",
                telemetry=TelemetryPoint(timestamp=ts + timedelta(minutes=5), x=50, y=35),
            )
        )
        assert len(res_alerts) == 1
        assert res_alerts[0].status == AlertStatus.SUPPRESSED
        assert "Resident Silver Honda Accord" in (res_alerts[0].suppressed_reason or "")
    finally:
        p.close()


def test_r3_repeat_unknown_vehicle_same_day() -> None:
    t1 = datetime(2026, 12, 14, 11, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 12, 14, 14, 30, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a1 = p.process_frame(FrameInput(frame_id="f1", timestamp=t1, text="Blue Ford F150 at main gate"))
        assert a1 == []
        _, a2 = p.process_frame(FrameInput(frame_id="f2", timestamp=t2, text="Blue Ford F150 at main gate"))
        assert len(a2) == 1
        assert a2[0].rule_id == "R3_repeat_unknown_vehicle_same_day"
        assert a2[0].severity == Severity.MEDIUM
    finally:
        p.close()


def test_r4_person_restricted_and_r5_stationary_vehicle_and_delivery_window() -> None:
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        t_rest = datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc)
        _, a_rest = p.process_frame(
            FrameInput(frame_id="f_r4", timestamp=t_rest, text="Person spotted at restricted zone")
        )
        assert len(a_rest) == 1
        assert a_rest[0].rule_id == "R4_person_perimeter_or_restricted"
        assert a_rest[0].severity == Severity.HIGH

        t_stat = datetime(2026, 12, 14, 13, 10, tzinfo=timezone.utc)
        _, a_stat = p.process_frame(
            FrameInput(frame_id="f_r5", timestamp=t_stat, text="Green car parked at garage", duration_seconds=420)
        )
        assert len(a_stat) == 1
        assert a_stat[0].rule_id == "R5_stationary_vehicle_gate_or_garage"
        assert a_stat[0].severity == Severity.LOW

        # Daytime delivery van stationary at main gate -> suppressed by delivery window
        t_del = datetime(2026, 12, 14, 13, 20, tzinfo=timezone.utc)
        _, a_del = p.process_frame(
            FrameInput(frame_id="f_del", timestamp=t_del, text="Delivery van parked at main gate", duration_seconds=420)
        )
        assert len(a_del) == 1
        assert a_del[0].status == AlertStatus.SUPPRESSED
    finally:
        p.close()


def test_r6_smoke_fire_and_r7_drone_safety_emergencies() -> None:
    ts = datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a_fire = p.process_frame(
            FrameInput(
                frame_id="f_fire",
                timestamp=ts,
                text="Smoke rising near courtyard",
                telemetry=TelemetryPoint(timestamp=ts, x=60, y=65, battery_pct=15.0, geofence_ok=False),
            )
        )
        rule_ids = {a.rule_id for a in a_fire}
        assert "R6_smoke_or_fire" in rule_ids
        assert "R7_drone_safety_telemetry" in rule_ids
        assert all(a.severity == Severity.CRITICAL for a in a_fire)
    finally:
        p.close()


def test_alert_deduplication_merges_repeats() -> None:
    ts = datetime(2026, 12, 14, 22, 10, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        p.process_frame(FrameInput(frame_id="f_d1", timestamp=ts, text="Person at perimeter"))
        p.process_frame(FrameInput(frame_id="f_d2", timestamp=ts + timedelta(seconds=30), text="Person at perimeter"))
        alerts = p.db.get_alerts()
        assert len(alerts) == 1
        assert alerts[0]["dedup_count"] == 2
        assert alerts[0]["frame_ids"] == ["f_d1", "f_d2"]
    finally:
        p.close()
