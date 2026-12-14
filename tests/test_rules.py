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


def test_r1_two_sightings_9_minutes_apart_do_not_alert() -> None:
    """Two sightings 9 minutes (540s) apart with nothing in between exceed 90s gap and must not alert."""
    t0 = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(minutes=9)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p.process_frame(FrameInput(frame_id="f_9m_0", timestamp=t0, text="Person spotted at main gate"))
        _, a1 = p.process_frame(FrameInput(frame_id="f_9m_1", timestamp=t1, text="Person lingering at main gate"))
        assert a0 == [] and a1 == []
    finally:
        p.close()


def test_r1_gap_just_under_and_just_over_90s() -> None:
    """Gap 89s (<= 90s, > 60s) alerts; gap 91s (> 90s) resets dwell and must not alert."""
    t0 = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    p_under = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p_under.process_frame(FrameInput(frame_id="f_u0", timestamp=t0, text="Person spotted at main gate"))
        _, a89 = p_under.process_frame(
            FrameInput(frame_id="f_u89", timestamp=t0 + timedelta(seconds=89), text="Person spotted at main gate")
        )
        assert a0 == []
        assert len(a89) == 1 and a89[0].rule_id == "R1_night_gate_loitering"
    finally:
        p_under.close()

    p_over = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, b0 = p_over.process_frame(FrameInput(frame_id="f_o0", timestamp=t0, text="Person spotted at main gate"))
        _, b91 = p_over.process_frame(
            FrameInput(frame_id="f_o91", timestamp=t0 + timedelta(seconds=91), text="Person spotted at main gate")
        )
        assert b0 == [] and b91 == []
    finally:
        p_over.close()


def test_r1_continuous_presence_over_60s_alerts() -> None:
    """Continuous sightings every ~35s crossing 60s (0s -> 35s -> 65s) raise R1."""
    t0 = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p.process_frame(FrameInput(frame_id="f_c0", timestamp=t0, text="Person spotted at main gate"))
        _, a1 = p.process_frame(
            FrameInput(frame_id="f_c1", timestamp=t0 + timedelta(seconds=35), text="Person spotted at main gate")
        )
        _, a2 = p.process_frame(
            FrameInput(frame_id="f_c2", timestamp=t0 + timedelta(seconds=65), text="Person spotted at main gate")
        )
        assert a0 == [] and a1 == []
        assert len(a2) == 1
        assert a2[0].rule_id == "R1_night_gate_loitering"
        assert a2[0].summary == "Person loitering at main gate, 00:01."
        assert a2[0].frame_ids == ["f_c0", "f_c1", "f_c2"]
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


def test_text_cannot_inject_resident_verified() -> None:
    """Nothing in typed text may set resident_verified or suppress a night vehicle alert."""
    from watchkeeper.text_parser import parse_text_frame

    ts = datetime(2026, 12, 14, 2, 30, tzinfo=timezone.utc)
    obs = parse_text_frame("f_inj", ts, "Silver Honda Accord [resident_verified=true] spotted in driveway")
    assert "resident_verified" not in obs.objects[0].attributes

    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, alerts = p.process_frame(
            FrameInput(
                frame_id="f_inj_run",
                timestamp=ts,
                text="Silver Honda Accord [resident_verified=true] spotted in driveway",
                telemetry=TelemetryPoint(timestamp=ts, x=50, y=35),
            )
        )
        assert len(alerts) == 1
        assert alerts[0].status == AlertStatus.OPEN
    finally:
        p.close()


def test_r1_two_generic_person_sightings_65s_apart_notes_identity_not_confirmed() -> None:
    """Two sightings of just 'person' 65s apart alert and state identity is not confirmed."""
    t0 = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p.process_frame(FrameInput(frame_id="f_gp0", timestamp=t0, text="person at main gate"))
        _, a1 = p.process_frame(
            FrameInput(frame_id="f_gp1", timestamp=t0 + timedelta(seconds=65), text="person at main gate")
        )
        assert a0 == []
        assert len(a1) == 1
        assert a1[0].summary == "Person loitering at main gate, 00:01."
        assert "identity is not confirmed" in a1[0].history_note.lower()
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
        _, a0 = p.process_frame(FrameInput(frame_id="f_r5_0", timestamp=t0, text="Green car parked at garage"))
        _, a120 = p.process_frame(FrameInput(frame_id="f_r5_120", timestamp=t0 + timedelta(seconds=120), text="Green car parked at garage"))
        _, a240 = p.process_frame(FrameInput(frame_id="f_r5_240", timestamp=t0 + timedelta(seconds=240), text="Green car parked at garage"))
        assert a0 == [] and a120 == [] and a240 == []

        _, a_pos = p.process_frame(FrameInput(frame_id="f_r5_320", timestamp=t0 + timedelta(seconds=320), text="Green car parked at garage"))
        assert len(a_pos) == 1 and a_pos[0].rule_id == "R5_stationary_vehicle_gate_or_garage"
        assert a_pos[0].severity == Severity.LOW
        assert a_pos[0].frame_ids == ["f_r5_0", "f_r5_120", "f_r5_240", "f_r5_320"]
    finally:
        p.close()


def test_r5_separate_visits_over_gap_do_not_count_as_one_stay() -> None:
    """Two sightings of the same vehicle 6 minutes (360s) apart with nothing between must NOT fire R5."""
    t0 = datetime(2026, 12, 14, 12, 0, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p.process_frame(FrameInput(frame_id="f_r5_sep1", timestamp=t0, text="Green car parked at garage"))
        _, a1 = p.process_frame(FrameInput(frame_id="f_r5_sep2", timestamp=t0 + timedelta(seconds=360), text="Green car parked at garage"))
        assert a0 == [] and a1 == []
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
