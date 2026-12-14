"""Tests for all 7 starting rules (R1-R7), dwell edge cases, resident plate matching, and deduplication."""

from datetime import datetime, timedelta, timezone

from watchkeeper.pipeline import WatchkeeperPipeline
from watchkeeper.schemas import AlertStatus, FrameInput, Severity, TelemetryPoint


# --- Item 1: Midnight Alert & R1 Dwell Threshold Boundaries ---


def test_r1_single_sighting_does_not_fire() -> None:
    """One sighting at 00:01 has 0s observed dwell and must NOT raise R1."""
    ts = datetime(2026, 12, 14, 0, 1, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, alerts = p.process_frame(
            FrameInput(
                frame_id="f_single",
                timestamp=ts,
                text="Person loitering at main gate",
                telemetry=TelemetryPoint(timestamp=ts, x=50, y=10),
            )
        )
        assert alerts == []
    finally:
        p.close()


def test_r1_just_below_and_at_threshold_does_not_fire() -> None:
    """59s and exactly 60s (rule is strictly > 60s) must NOT raise R1."""
    t0 = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p.process_frame(
            FrameInput(frame_id="f0", timestamp=t0, text="Person spotted at main gate", telemetry=TelemetryPoint(timestamp=t0, x=50, y=10))
        )
        _, a59 = p.process_frame(
            FrameInput(frame_id="f59", timestamp=t0 + timedelta(seconds=59), text="Person lingering at main gate", telemetry=TelemetryPoint(timestamp=t0 + timedelta(seconds=59), x=50, y=10))
        )
        _, a60 = p.process_frame(
            FrameInput(frame_id="f60", timestamp=t0 + timedelta(seconds=60), text="Person lingering at main gate", telemetry=TelemetryPoint(timestamp=t0 + timedelta(seconds=60), x=50, y=10))
        )
        assert a0 == [] and a59 == [] and a60 == []
    finally:
        p.close()


def test_r1_just_above_threshold_fires_midnight_alert() -> None:
    """Two natural frames 61s apart (00:00:00 -> 00:01:01) fire 'Person loitering at main gate, 00:01.'"""
    t0 = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 12, 14, 0, 1, 1, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p.process_frame(
            FrameInput(frame_id="f_m0", timestamp=t0, text="Person spotted at main gate", telemetry=TelemetryPoint(timestamp=t0, x=50, y=10))
        )
        assert a0 == []

        _, a1 = p.process_frame(
            FrameInput(frame_id="f_m1", timestamp=t1, text="Person loitering at main gate", telemetry=TelemetryPoint(timestamp=t1, x=50, y=10))
        )
        assert len(a1) == 1
        assert a1[0].rule_id == "R1_night_gate_loitering"
        assert a1[0].severity == Severity.HIGH
        assert a1[0].summary == "Person loitering at main gate, 00:01."
    finally:
        p.close()


# --- Item 2: Dwell Reset Edge Cases (D005) ---


def test_dwell_not_reset_when_next_frame_says_entering() -> None:
    """(2a) Person at gate at 00:00:00 then captioned 'entering' at 00:01:10 must NOT wipe dwell."""
    t0 = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 12, 14, 0, 1, 10, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p.process_frame(FrameInput(frame_id="f_e0", timestamp=t0, text="Person spotted at main gate"))
        assert a0 == []
        _, a1 = p.process_frame(FrameInput(frame_id="f_e1", timestamp=t1, text="Person entering main gate"))
        assert len(a1) == 1
        assert a1[0].rule_id == "R1_night_gate_loitering"
        assert a1[0].summary == "Person loitering at main gate, 00:01."
    finally:
        p.close()


def test_sparse_frames_gap_over_600s_resets_dwell() -> None:
    """(2b) Sparse frames 605s apart reset dwell (documents precision/recall trade-off: >600s gap hides unconfirmed dwell)."""
    t0 = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(seconds=605)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p.process_frame(FrameInput(frame_id="f_s0", timestamp=t0, text="Person spotted at main gate"))
        assert a0 == []
        _, a1 = p.process_frame(FrameInput(frame_id="f_s1", timestamp=t1, text="Person lingering at main gate"))
        assert a1 == []
    finally:
        p.close()


# --- Item 3: Resident Vehicle Identification & Non-Suppression ---


def test_resident_suppression_requires_plate_and_blocks_same_color_model_impostor() -> None:
    """Same color+model without matching plate must NEVER be silently suppressed."""
    ts = datetime(2026, 12, 14, 2, 15, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        # 1) Verified resident plate OAK-104 -> SUPPRESSED
        _, a_res = p.process_frame(
            FrameInput(
                frame_id="f_res",
                timestamp=ts,
                text="Silver Honda Accord plate OAK-104 spotted in driveway",
                telemetry=TelemetryPoint(timestamp=ts, x=50, y=35),
            )
        )
        assert len(a_res) == 1
        assert a_res[0].status == AlertStatus.SUPPRESSED
        assert "OAK-104" in (a_res[0].suppressed_reason or "")

        # 2) Unknown car with SAME color & model but DIFFERENT plate XYZ-999 -> OPEN HIGH alert
        _, a_diff_plate = p.process_frame(
            FrameInput(
                frame_id="f_imp",
                timestamp=ts + timedelta(minutes=2),
                text="Silver Honda Accord plate XYZ-999 spotted in driveway",
                telemetry=TelemetryPoint(timestamp=ts + timedelta(minutes=2), x=50, y=35),
            )
        )
        assert len(a_diff_plate) == 1
        assert a_diff_plate[0].status == AlertStatus.OPEN
        assert a_diff_plate[0].severity == Severity.HIGH
        assert "NOT suppressed" in a_diff_plate[0].history_note

        # 3) Same color & model with NO plate visible at night -> probable resident (MEDIUM, NOT suppressed)
        _, a_no_plate = p.process_frame(
            FrameInput(
                frame_id="f_noplate",
                timestamp=ts + timedelta(minutes=15),
                text="Silver Honda Accord spotted in garage",
                telemetry=TelemetryPoint(timestamp=ts + timedelta(minutes=15), x=25, y=70),
            )
        )
        r2_no_plate = [a for a in a_no_plate if a.rule_id == "R2_night_unknown_vehicle_inside"]
        assert len(r2_no_plate) == 1
        assert r2_no_plate[0].status == AlertStatus.OPEN
        assert r2_no_plate[0].severity == Severity.MEDIUM
        assert "Probable resident" in r2_no_plate[0].history_note
    finally:
        p.close()


def test_r1_empty_frame_between_sightings_resets_dwell() -> None:
    """(Fix 1: R1 gap/absence) Confirmed empty gate between two short visits resets dwell."""
    t0 = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p.process_frame(FrameInput(frame_id="f_g0", timestamp=t0, text="Person spotted at main gate"))
        _, a1 = p.process_frame(FrameInput(frame_id="f_g1", timestamp=t0 + timedelta(seconds=30), text="Empty main gate"))
        _, a2 = p.process_frame(FrameInput(frame_id="f_g2", timestamp=t0 + timedelta(seconds=65), text="Person spotted at main gate"))
        assert a0 == [] and a1 == [] and a2 == []
    finally:
        p.close()


def test_resident_verified_flag_requires_no_plate_conflict() -> None:
    """(Fix 2: resident_verified) Suppresses when plate absent, but NEVER overrides mismatched plate."""
    ts = datetime(2026, 12, 14, 2, 30, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a_ok = p.process_frame(
            FrameInput(
                frame_id="f_rv_ok",
                timestamp=ts,
                text="Silver Honda Accord [resident_verified=true] spotted in driveway",
                telemetry=TelemetryPoint(timestamp=ts, x=50, y=35),
            )
        )
        assert len(a_ok) == 1 and a_ok[0].status == AlertStatus.SUPPRESSED

        _, a_conflict = p.process_frame(
            FrameInput(
                frame_id="f_rv_bad",
                timestamp=ts + timedelta(minutes=2),
                text="Silver Honda Accord plate XYZ-999 [resident_verified=true] spotted in driveway",
                telemetry=TelemetryPoint(timestamp=ts + timedelta(minutes=2), x=50, y=35),
            )
        )
        assert len(a_conflict) == 1
        assert a_conflict[0].status == AlertStatus.OPEN
        assert a_conflict[0].severity == Severity.HIGH
    finally:
        p.close()


def test_different_people_at_gate_do_not_combine_dwell() -> None:
    """(Fix 4: different-people test) Two distinct people at main gate must not merge dwell into R1."""
    t0 = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p.process_frame(FrameInput(frame_id="f_p1", timestamp=t0, text="Person in red jacket at main gate"))
        _, a1 = p.process_frame(FrameInput(frame_id="f_p2", timestamp=t0 + timedelta(seconds=65), text="Person in blue coat at main gate"))
        assert a0 == [] and a1 == []
    finally:
        p.close()


# --- Item 4: Explicit Positive & Negative Tests for Every Rule R1-R7 ---


def test_r1_negative_daytime_loitering_does_not_fire() -> None:
    t0 = datetime(2026, 12, 14, 14, 0, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        p.process_frame(FrameInput(frame_id="f_d0", timestamp=t0, text="Person spotted at main gate"))
        _, a1 = p.process_frame(FrameInput(frame_id="f_d1", timestamp=t0 + timedelta(seconds=90), text="Person lingering at main gate"))
        assert a1 == []
    finally:
        p.close()


def test_r2_night_unknown_vehicle_fires_and_daytime_does_not_fire() -> None:
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        t_night = datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc)
        _, a_night = p.process_frame(
            FrameInput(frame_id="f_r2_pos", timestamp=t_night, text="Red pickup spotted in driveway", telemetry=TelemetryPoint(timestamp=t_night, x=50, y=35))
        )
        assert len(a_night) == 1 and a_night[0].rule_id == "R2_night_unknown_vehicle_inside"

        t_day = datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc)
        _, a_day = p.process_frame(
            FrameInput(frame_id="f_r2_neg", timestamp=t_day, text="Black sedan spotted in driveway", telemetry=TelemetryPoint(timestamp=t_day, x=50, y=35))
        )
        assert a_day == []
    finally:
        p.close()


def test_r3_repeat_unknown_vehicle_fires_on_second_visit_and_not_on_first() -> None:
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


def test_r4_person_restricted_fires_and_courtyard_does_not_fire() -> None:
    ts = datetime(2026, 12, 14, 13, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a_pos = p.process_frame(FrameInput(frame_id="f_r4_pos", timestamp=ts, text="Person spotted at restricted zone"))
        assert len(a_pos) == 1 and a_pos[0].rule_id == "R4_person_perimeter_or_restricted"

        _, a_neg = p.process_frame(FrameInput(frame_id="f_r4_neg", timestamp=ts + timedelta(minutes=1), text="Person spotted at courtyard"))
        assert a_neg == []
    finally:
        p.close()


def test_r5_stationary_vehicle_fires_above_300s_and_not_below_300s() -> None:
    t0 = datetime(2026, 12, 14, 13, 0, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a_neg = p.process_frame(FrameInput(frame_id="f_r5_0", timestamp=t0, text="Green car parked at garage"))
        _, a_290 = p.process_frame(FrameInput(frame_id="f_r5_290", timestamp=t0 + timedelta(seconds=290), text="Green car parked at garage"))
        assert a_neg == [] and a_290 == []

        _, a_pos = p.process_frame(FrameInput(frame_id="f_r5_320", timestamp=t0 + timedelta(seconds=320), text="Green car parked at garage"))
        assert len(a_pos) == 1 and a_pos[0].rule_id == "R5_stationary_vehicle_gate_or_garage"
        assert a_pos[0].severity == Severity.LOW
    finally:
        p.close()


def test_r6_smoke_fire_fires_and_clear_courtyard_does_not_fire() -> None:
    ts = datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a_neg = p.process_frame(FrameInput(frame_id="f_r6_neg", timestamp=ts, text="Empty courtyard"))
        assert a_neg == []
        _, a_pos = p.process_frame(FrameInput(frame_id="f_r6_pos", timestamp=ts + timedelta(seconds=5), text="Smoke rising near courtyard"))
        assert len(a_pos) == 1 and a_pos[0].rule_id == "R6_smoke_or_fire" and a_pos[0].severity == Severity.CRITICAL
    finally:
        p.close()


def test_r7_drone_safety_fires_on_breach_and_not_on_healthy_telemetry() -> None:
    ts = datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a_neg = p.process_frame(
            FrameInput(
                frame_id="f_r7_ok",
                timestamp=ts,
                text="Empty driveway",
                telemetry=TelemetryPoint(timestamp=ts, x=50, y=35, altitude_m=30.0, battery_pct=65.0, geofence_ok=True, video_link_ok=True),
            )
        )
        assert a_neg == []

        _, a_pos = p.process_frame(
            FrameInput(
                frame_id="f_r7_bad",
                timestamp=ts + timedelta(seconds=10),
                text="Empty driveway",
                telemetry=TelemetryPoint(timestamp=ts + timedelta(seconds=10), x=50, y=35, altitude_m=30.0, battery_pct=15.0, geofence_ok=False, video_link_ok=True),
            )
        )
        assert len(a_pos) == 1 and a_pos[0].rule_id == "R7_drone_safety_telemetry" and a_pos[0].severity == Severity.CRITICAL
    finally:
        p.close()


def test_delivery_window_suppresses_daytime_delivery_and_dedup_merges_repeats() -> None:
    ts = datetime(2026, 12, 14, 13, 20, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a_del = p.process_frame(
            FrameInput(frame_id="f_del", timestamp=ts, text="Delivery van parked at main gate", duration_seconds=420)
        )
        assert len(a_del) == 1 and a_del[0].status == AlertStatus.SUPPRESSED

        t_perim = datetime(2026, 12, 14, 22, 10, tzinfo=timezone.utc)
        p.process_frame(FrameInput(frame_id="f_d1", timestamp=t_perim, text="Person at perimeter"))
        p.process_frame(FrameInput(frame_id="f_d2", timestamp=t_perim + timedelta(seconds=30), text="Person at perimeter"))
        active = p.db.get_alerts()
        assert len(active) == 1 and active[0]["dedup_count"] == 2 and active[0]["frame_ids"] == ["f_d1", "f_d2"]
    finally:
        p.close()
