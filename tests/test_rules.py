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


def test_r1_just_below_and_at_3min_threshold_behavior() -> None:
    """179s (< 3 min) must NOT alert; 180s (3 min) fires MEDIUM; 600s (10 min) upgrades SAME alert to HIGH."""
    t0 = datetime(2026, 12, 13, 23, 58, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        # Sightings every 60s (< 90s gap): 0s, 60s, 120s, 179s -> no alert yet
        for idx, sec in enumerate((0, 60, 120, 179)):
            _, res = p.process_frame(
                FrameInput(
                    frame_id=f"f_u{idx}",
                    timestamp=t0 + timedelta(seconds=sec),
                    text="Person spotted at main gate",
                    telemetry=TelemetryPoint(timestamp=t0 + timedelta(seconds=sec), x=50, y=10),
                )
            )
            assert res == []

        # 180s (00:01:00) -> MEDIUM alert
        _, a_med = p.process_frame(
            FrameInput(
                frame_id="f_med",
                timestamp=t0 + timedelta(seconds=180),
                text="Person lingering at main gate",
                telemetry=TelemetryPoint(timestamp=t0 + timedelta(seconds=180), x=50, y=10),
            )
        )
        assert len(a_med) == 1
        assert a_med[0].rule_id == "R1_night_gate_loitering"
        assert a_med[0].severity == Severity.MEDIUM
        assert a_med[0].summary == "Person loitering at main gate, 00:01."
        alert_id = a_med[0].alert_id

        # Continue every 70s up to 590s -> stays MEDIUM on the SAME alert
        for idx, sec in enumerate((250, 320, 390, 460, 530, 590)):
            _, a_stay = p.process_frame(
                FrameInput(
                    frame_id=f"f_s{idx}",
                    timestamp=t0 + timedelta(seconds=sec),
                    text="Person lingering at main gate",
                    telemetry=TelemetryPoint(timestamp=t0 + timedelta(seconds=sec), x=50, y=10),
                )
            )
            assert len(a_stay) == 1
            assert a_stay[0].alert_id == alert_id
            assert a_stay[0].severity == Severity.MEDIUM

        # 600s (10 min) -> upgrades the SAME alert to HIGH, no second alert
        _, a_high = p.process_frame(
            FrameInput(
                frame_id="f_high",
                timestamp=t0 + timedelta(seconds=600),
                text="Person loitering at main gate",
                telemetry=TelemetryPoint(timestamp=t0 + timedelta(seconds=600), x=50, y=10),
            )
        )
        assert len(a_high) == 1
        assert a_high[0].alert_id == alert_id
        assert a_high[0].severity == Severity.HIGH
        assert len(p.db.get_alerts()) == 1
        assert "f_u0" in a_high[0].frame_ids and "f_high" in a_high[0].frame_ids
    finally:
        p.close()


def test_owner_decisions_resident_2300_noon_stranger_and_night_walk_past() -> None:
    """Owner rules: resident at 23:00 (plate), stranger at noon, and night walk-past -> no active alerts."""
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        # 1. Resident arrives at 23:00 with plate visible -> no active alert
        t_res = datetime(2026, 12, 14, 23, 0, 0, tzinfo=timezone.utc)
        _, a_res = p.process_frame(
            FrameInput(
                frame_id="f_own_res",
                timestamp=t_res,
                text="Silver Honda Accord plate OAK-104 spotted in driveway",
                telemetry=TelemetryPoint(timestamp=t_res, x=50, y=35),
            )
        )
        assert len(a_res) == 1 and a_res[0].status == AlertStatus.SUPPRESSED

        # 3. Stranger stays at main gate at noon for 15 min -> no alert
        t_noon = datetime(2026, 12, 14, 12, 0, 0, tzinfo=timezone.utc)
        for idx in range(16):
            _, a_noon = p.process_frame(
                FrameInput(
                    frame_id=f"f_noon_{idx}",
                    timestamp=t_noon + timedelta(minutes=idx),
                    text="Person lingering at main gate",
                    telemetry=TelemetryPoint(timestamp=t_noon + timedelta(minutes=idx), x=50, y=10),
                )
            )
            assert a_noon == []

        # 4. Person walks past the gate once at night without stopping -> no alert
        t_walk = datetime(2026, 12, 14, 23, 30, 0, tzinfo=timezone.utc)
        _, a_walk = p.process_frame(
            FrameInput(
                frame_id="f_walk",
                timestamp=t_walk,
                text="Person walking past main gate",
                telemetry=TelemetryPoint(timestamp=t_walk, x=50, y=10),
            )
        )
        assert a_walk == []
        assert p.db.get_alerts() == []
    finally:
        p.close()


# --- Item 2: Dwell Reset Edge Cases (D005) ---


def test_dwell_not_reset_when_next_frame_says_entering() -> None:
    """(2a) Person at gate across 23:57:50 -> 00:01:05 whose last frame says 'entering' must NOT wipe dwell."""
    t0 = datetime(2026, 12, 13, 23, 57, 50, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        for idx, sec in enumerate((0, 75, 145)):
            _, res = p.process_frame(
                FrameInput(frame_id=f"f_e{idx}", timestamp=t0 + timedelta(seconds=sec), text="Person spotted at main gate")
            )
            assert res == []
        _, a_fin = p.process_frame(
            FrameInput(frame_id="f_efin", timestamp=t0 + timedelta(seconds=195), text="Person entering main gate")
        )
        assert len(a_fin) == 1
        assert a_fin[0].rule_id == "R1_night_gate_loitering"
        assert a_fin[0].severity == Severity.MEDIUM
        assert a_fin[0].summary == "Person loitering at main gate, 00:01."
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
    """Continuous steps <= 90s (89s + 89s + 20s = 198s >= 180s) alert; a 91s gap resets dwell."""
    t0 = datetime(2026, 12, 13, 23, 57, 40, tzinfo=timezone.utc)
    p_under = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p_under.process_frame(FrameInput(frame_id="f_u0", timestamp=t0, text="Person spotted at main gate"))
        _, a1 = p_under.process_frame(FrameInput(frame_id="f_u89", timestamp=t0 + timedelta(seconds=89), text="Person spotted at main gate"))
        _, a2 = p_under.process_frame(FrameInput(frame_id="f_u178", timestamp=t0 + timedelta(seconds=178), text="Person spotted at main gate"))
        _, a3 = p_under.process_frame(FrameInput(frame_id="f_u198", timestamp=t0 + timedelta(seconds=198), text="Person spotted at main gate"))
        assert a0 == [] and a1 == [] and a2 == []
        assert len(a3) == 1 and a3[0].rule_id == "R1_night_gate_loitering"
    finally:
        p_under.close()

    p_over = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, b0 = p_over.process_frame(FrameInput(frame_id="f_o0", timestamp=t0, text="Person spotted at main gate"))
        _, b91 = p_over.process_frame(FrameInput(frame_id="f_o91", timestamp=t0 + timedelta(seconds=91), text="Person spotted at main gate"))
        _, b181 = p_over.process_frame(FrameInput(frame_id="f_o181", timestamp=t0 + timedelta(seconds=181), text="Person spotted at main gate"))
        assert b0 == [] and b91 == [] and b181 == []
    finally:
        p_over.close()


def test_r1_continuous_presence_over_3min_alerts_with_all_frames() -> None:
    """Continuous sightings every ~65s crossing 3 min (23:57:30 -> 00:01:05) raise MEDIUM with all frame IDs."""
    t0 = datetime(2026, 12, 13, 23, 57, 30, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p.process_frame(FrameInput(frame_id="f_c0", timestamp=t0, text="Person spotted at main gate"))
        _, a1 = p.process_frame(FrameInput(frame_id="f_c1", timestamp=t0 + timedelta(seconds=70), text="Person spotted at main gate"))
        _, a2 = p.process_frame(FrameInput(frame_id="f_c2", timestamp=t0 + timedelta(seconds=140), text="Person spotted at main gate"))
        _, a3 = p.process_frame(FrameInput(frame_id="f_c3", timestamp=t0 + timedelta(seconds=215), text="Person spotted at main gate"))
        assert a0 == [] and a1 == [] and a2 == []
        assert len(a3) == 1
        assert a3[0].rule_id == "R1_night_gate_loitering"
        assert a3[0].severity == Severity.MEDIUM
        assert a3[0].summary == "Person loitering at main gate, 00:01."
        assert a3[0].frame_ids == ["f_c0", "f_c1", "f_c2", "f_c3"]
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
    """(Fix 1: R1 gap/absence) Confirmed empty gate between short visits resets dwell."""
    t0 = datetime(2026, 12, 13, 23, 58, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        _, a0 = p.process_frame(FrameInput(frame_id="f_g0", timestamp=t0, text="Person spotted at main gate"))
        _, a1 = p.process_frame(FrameInput(frame_id="f_g1", timestamp=t0 + timedelta(seconds=70), text="Person spotted at main gate"))
        _, a2 = p.process_frame(FrameInput(frame_id="f_g2", timestamp=t0 + timedelta(seconds=120), text="Empty main gate"))
        _, a3 = p.process_frame(FrameInput(frame_id="f_g3", timestamp=t0 + timedelta(seconds=185), text="Person spotted at main gate"))
        assert a0 == [] and a1 == [] and a2 == [] and a3 == []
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


def test_r1_generic_person_sightings_over_3min_notes_identity_not_confirmed() -> None:
    """Continuous sightings of just 'person' >= 3 min alert and state identity is not confirmed."""
    t0 = datetime(2026, 12, 13, 23, 57, 45, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        for idx, sec in enumerate((0, 70, 140)):
            _, a = p.process_frame(FrameInput(frame_id=f"f_gp{idx}", timestamp=t0 + timedelta(seconds=sec), text="person at main gate"))
            assert a == []
        _, a_fin = p.process_frame(
            FrameInput(frame_id="f_gp3", timestamp=t0 + timedelta(seconds=200), text="person at main gate")
        )
        assert len(a_fin) == 1
        assert a_fin[0].summary == "Person loitering at main gate, 00:01."
        assert "identity is not confirmed" in a_fin[0].history_note.lower()
    finally:
        p.close()


def test_different_people_at_gate_do_not_combine_dwell() -> None:
    """(Fix 4: different-people test) Two distinct people at main gate must not merge dwell into R1."""
    t0 = datetime(2026, 12, 14, 0, 0, 0, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        for idx, sec in enumerate((0, 70, 140)):
            _, a0 = p.process_frame(FrameInput(frame_id=f"f_p1_{idx}", timestamp=t0 + timedelta(seconds=sec), text="Person in red jacket at main gate"))
            assert a0 == []
        _, a1 = p.process_frame(FrameInput(frame_id="f_p2", timestamp=t0 + timedelta(seconds=200), text="Person in blue coat at main gate"))
        assert a1 == []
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


def test_stated_duration_text_only_and_ignored_for_video() -> None:
    """Fix 1: Stated durations ('for 8 minutes', 'half an hour', 'for 45 seconds') apply to TEXT only."""
    from watchkeeper.schemas import SourceType

    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        t_day = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
        # 'half an hour' -> 1800s -> triggers R5 LOW
        _, a_half = p.process_frame(
            FrameInput(frame_id="f_dur_half", timestamp=t_day, text="Blue sedan waiting at garage for half an hour")
        )
        assert len(a_half) == 1 and a_half[0].rule_id == "R5_stationary_vehicle_gate_or_garage"

        # 'for 45 seconds' at night gate -> < 180s -> no alert
        t_night = datetime(2026, 12, 14, 23, 40, tzinfo=timezone.utc)
        _, a_45s = p.process_frame(
            FrameInput(frame_id="f_dur_45", timestamp=t_night, text="Person lingering at main gate for 45 seconds")
        )
        assert a_45s == []

        # VIDEO source must ignore stated text duration
        _, a_vid = p.process_frame(
            FrameInput(
                frame_id="f_dur_vid",
                timestamp=t_day + timedelta(minutes=20),
                text="Red truck parked at garage for 12 minutes",
                source_type=SourceType.VIDEO,
            )
        )
        assert a_vid == []
    finally:
        p.close()


def test_idling_waiting_parked_and_driveway_entrance_for_r5() -> None:
    """Fix 2: idling, waiting, parked count as stationary and driveway/driveway entrance triggers R5."""
    t0 = datetime(2026, 12, 14, 14, 10, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        f1, a1 = p.process_frame(
            FrameInput(frame_id="f_idle_drv", timestamp=t0, text="Black sedan idling near the driveway entrance for 9 minutes")
        )
        assert f1.zone == "driveway"
        assert f1.observation.objects[0].activity == "stationary"
        assert len(a1) == 1 and a1[0].rule_id == "R5_stationary_vehicle_gate_or_garage" and a1[0].severity == Severity.LOW

        f2, a2 = p.process_frame(
            FrameInput(frame_id="f_wait_gar", timestamp=t0 + timedelta(minutes=20), text="Silver SUV waiting outside garage for 7 minutes")
        )
        assert f2.zone == "garage"
        assert f2.observation.objects[0].activity == "stationary"
        assert len(a2) == 1 and a2[0].rule_id == "R5_stationary_vehicle_gate_or_garage"
    finally:
        p.close()


def test_side_gate_and_back_gate_map_to_gate_not_perimeter() -> None:
    """Fix 3: side gate and back gate map to main_gate and do NOT falsely fire R4 perimeter alert."""
    t0 = datetime(2026, 12, 14, 16, 15, tzinfo=timezone.utc)
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        f_side, a_side = p.process_frame(
            FrameInput(frame_id="f_side_g", timestamp=t0, text="Visitor knocking near the side gate")
        )
        f_back, a_back = p.process_frame(
            FrameInput(frame_id="f_back_g", timestamp=t0 + timedelta(minutes=10), text="Postman passing by the back gate")
        )
        assert f_side.zone == "main_gate" and a_side == []
        assert f_back.zone == "main_gate" and a_back == []
    finally:
        p.close()
