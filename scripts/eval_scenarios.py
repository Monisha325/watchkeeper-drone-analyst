"""Evaluates approved scenarios S1-S15 across three pipeline modes:
1. Without memory (stateless frame-by-frame baseline)
2. With memory (dwell + entity memory, no second look)
3. With memory + second look (simulated follow-up verification)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from watchkeeper.pipeline import WatchkeeperPipeline
from watchkeeper.schemas import AlertStatus, FrameInput, Severity, TelemetryPoint


@dataclass
class Scenario:
    sid: str
    description: str
    frames: list[FrameInput]
    expected_level: str  # "No alert", "LOW", "MEDIUM", "HIGH", "CRITICAL"
    expected_rule: Optional[str] = None
    expected_count: int = 1  # 0 for No alert
    follow_up_frame: Optional[FrameInput] = None  # Scripted simulated second look


def build_approved_scenarios() -> list[Scenario]:
    d = datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)
    prev = datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc)

    # S2: Stranger at main gate at night -> stays 3m (MEDIUM) then 10m (HIGH) in 1 upgraded alert
    s2_start = prev.replace(hour=23, minute=58, second=0)
    s2_frames = [
        FrameInput(
            frame_id=f"s2_{i}",
            timestamp=s2_start + timedelta(seconds=sec),
            text="Person loitering at main gate",
            telemetry=TelemetryPoint(timestamp=s2_start + timedelta(seconds=sec), x=50, y=10),
        )
        for i, sec in enumerate((0, 75, 150, 190, 265, 340, 415, 490, 565, 610))
    ]

    # S3: Stranger stays at main gate at noon for 15 min -> No alert
    s3_start = d.replace(hour=12, minute=0)
    s3_frames = [
        FrameInput(
            frame_id=f"s3_{i}",
            timestamp=s3_start + timedelta(seconds=sec),
            text="Person lingering at main gate",
            telemetry=TelemetryPoint(timestamp=s3_start + timedelta(seconds=sec), x=50, y=10),
        )
        for i, sec in enumerate((0, 75, 150, 225, 300, 600, 900))
    ]

    # S13: Unfamiliar car parked at main gate for 6 min in afternoon -> LOW
    s13_start = d.replace(hour=14, minute=0)
    s13_frames = [
        FrameInput(
            frame_id=f"s13_{i}",
            timestamp=s13_start + timedelta(seconds=sec),
            text="Green car parked at main gate",
            telemetry=TelemetryPoint(timestamp=s13_start + timedelta(seconds=sec), x=50, y=10),
        )
        for i, sec in enumerate((0, 120, 240, 360))
    ]

    return [
        Scenario(
            sid="S1",
            description="Resident arrives at 23:00 with plate OAK-104 visible",
            frames=[
                FrameInput(
                    frame_id="s1_1",
                    timestamp=d.replace(hour=23, minute=0),
                    text="Silver Honda Accord plate OAK-104 spotted in driveway",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=23, minute=0), x=50, y=35),
                )
            ],
            expected_level="No alert",
            expected_count=0,
        ),
        Scenario(
            sid="S2",
            description="Stranger stays at main gate at night (3m MEDIUM -> 10m HIGH, 1 alert)",
            frames=s2_frames,
            expected_level="HIGH",
            expected_rule="R1_night_gate_loitering",
            expected_count=1,
        ),
        Scenario(
            sid="S3",
            description="Stranger stays at main gate at noon for 15 min",
            frames=s3_frames,
            expected_level="No alert",
            expected_count=0,
        ),
        Scenario(
            sid="S4",
            description="Person walks past main gate once at night without stopping",
            frames=[
                FrameInput(
                    frame_id="s4_1",
                    timestamp=d.replace(hour=23, minute=30),
                    text="Person walking past main gate",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=23, minute=30), x=50, y=10),
                )
            ],
            expected_level="No alert",
            expected_count=0,
        ),
        Scenario(
            sid="S5",
            description="Unfamiliar truck drives into driveway at 02:15",
            frames=[
                FrameInput(
                    frame_id="s5_1",
                    timestamp=d.replace(hour=2, minute=15),
                    text="Black pickup truck spotted in driveway",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=2, minute=15), x=50, y=35),
                )
            ],
            expected_level="HIGH",
            expected_rule="R2_night_unknown_vehicle_inside",
        ),
        Scenario(
            sid="S6",
            description="Unfamiliar blue truck at gate at 11:00 and returns at 14:30 (no plate)",
            frames=[
                FrameInput(
                    frame_id="s6_1",
                    timestamp=d.replace(hour=11, minute=0),
                    text="Blue Ford F150 spotted at main gate",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=11, minute=0), x=50, y=10),
                ),
                FrameInput(
                    frame_id="s6_2",
                    timestamp=d.replace(hour=14, minute=30),
                    text="Blue Ford F150 entering main gate",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=14, minute=30), x=50, y=10),
                ),
            ],
            expected_level="MEDIUM",
            expected_rule="R3_repeat_unknown_vehicle_same_day",
            follow_up_frame=FrameInput(
                frame_id="s6_look2",
                timestamp=d.replace(hour=14, minute=30, second=12),
                text="Blue Ford F150 confirmed at main gate [conf=0.92]",
                telemetry=TelemetryPoint(timestamp=d.replace(hour=14, minute=30, second=12), x=50, y=10),
            ),
        ),
        Scenario(
            sid="S7",
            description="Blue truck in morning, red truck of same model in afternoon",
            frames=[
                FrameInput(
                    frame_id="s7_1",
                    timestamp=d.replace(hour=10, minute=0),
                    text="Blue Ford F150 at main gate",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=10, minute=0), x=50, y=10),
                ),
                FrameInput(
                    frame_id="s7_2",
                    timestamp=d.replace(hour=15, minute=0),
                    text="Red Ford F150 at main gate",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=15, minute=0), x=50, y=10),
                ),
            ],
            expected_level="No alert",
            expected_count=0,
        ),
        Scenario(
            sid="S8",
            description="Daytime delivery person with package at gate at 11:00 for 4 min",
            frames=[
                FrameInput(
                    frame_id=f"s8_{i}",
                    timestamp=d.replace(hour=11, minute=0) + timedelta(seconds=sec),
                    text="Delivery courier with package at main gate",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=11, minute=0) + timedelta(seconds=sec), x=50, y=10),
                )
                for i, sec in enumerate((0, 80, 160, 240))
            ],
            expected_level="No alert",
            expected_count=0,
        ),
        Scenario(
            sid="S9",
            description="Silver Honda Accord with mismatched plate XYZ-999 in driveway at 02:00",
            frames=[
                FrameInput(
                    frame_id="s9_1",
                    timestamp=d.replace(hour=2, minute=0),
                    text="Silver Honda Accord plate XYZ-999 spotted in driveway",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=2, minute=0), x=50, y=35),
                )
            ],
            expected_level="HIGH",
            expected_rule="R2_night_unknown_vehicle_inside",
        ),
        Scenario(
            sid="S10",
            description="Silver Honda Accord with no plate visible in driveway at 02:00",
            frames=[
                FrameInput(
                    frame_id="s10_1",
                    timestamp=d.replace(hour=2, minute=0),
                    text="Silver Honda Accord spotted in driveway",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=2, minute=0), x=50, y=35),
                )
            ],
            expected_level="MEDIUM",
            expected_rule="R2_night_unknown_vehicle_inside",
        ),
        Scenario(
            sid="S11",
            description="Person near restricted tool shed during the day",
            frames=[
                FrameInput(
                    frame_id="s11_1",
                    timestamp=d.replace(hour=13, minute=15),
                    text="Person spotted near restricted zone",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=13, minute=15), x=80, y=85),
                )
            ],
            expected_level="HIGH",
            expected_rule="R4_person_perimeter_or_restricted",
        ),
        Scenario(
            sid="S12",
            description="Blurry low-confidence person at fence turns out empty on second look",
            frames=[
                FrameInput(
                    frame_id="s12_1",
                    timestamp=d.replace(hour=15, minute=10),
                    text="Blurry person near perimeter [conf=0.50]",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=15, minute=10), x=5, y=50),
                )
            ],
            expected_level="No alert",
            expected_count=0,
            follow_up_frame=FrameInput(
                frame_id="s12_look2",
                timestamp=d.replace(hour=15, minute=10, second=10),
                text="Empty perimeter fence",
                telemetry=TelemetryPoint(timestamp=d.replace(hour=15, minute=10, second=10), x=5, y=50),
            ),
        ),
        Scenario(
            sid="S13",
            description="Unfamiliar car parked at main gate for 6 min in afternoon",
            frames=s13_frames,
            expected_level="LOW",
            expected_rule="R5_stationary_vehicle_gate_or_garage",
        ),
        Scenario(
            sid="S14",
            description="Smoke rising in courtyard (low initial confidence, immediate)",
            frames=[
                FrameInput(
                    frame_id="s14_1",
                    timestamp=d.replace(hour=16, minute=5),
                    text="Unclear smoke rising near courtyard [conf=0.52]",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=16, minute=5), x=60, y=65),
                )
            ],
            expected_level="CRITICAL",
            expected_rule="R6_smoke_or_fire",
        ),
        Scenario(
            sid="S15a",
            description="Drone battery drops to 15% during patrol",
            frames=[
                FrameInput(
                    frame_id="s15a_1",
                    timestamp=d.replace(hour=16, minute=20),
                    text="Empty driveway",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=16, minute=20), x=50, y=35, battery_pct=15.0),
                )
            ],
            expected_level="HIGH",
            expected_rule="R7_drone_safety_telemetry",
        ),
        Scenario(
            sid="S15b",
            description="Drone geofence breach during patrol",
            frames=[
                FrameInput(
                    frame_id="s15b_1",
                    timestamp=d.replace(hour=16, minute=25),
                    text="Empty driveway",
                    telemetry=TelemetryPoint(timestamp=d.replace(hour=16, minute=25), x=50, y=35, geofence_ok=False),
                )
            ],
            expected_level="CRITICAL",
            expected_rule="R7_drone_safety_telemetry",
        ),
    ]


def _run_scenario(sc: Scenario, mode: str) -> dict:
    used_second_look = False
    if mode == "without_memory":
        # Stateless baseline: fresh pipeline per frame (no cross-frame dwell or entity memory)
        seen_alerts = []
        for frame in sc.frames:
            p = WatchkeeperPipeline(db_path=":memory:", enable_memory=False, enable_verification=False)
            try:
                _, alerts = p.process_frame(frame)
                seen_alerts.extend([a for a in alerts if a.status not in {AlertStatus.SUPPRESSED, AlertStatus.DISMISSED}])
            finally:
                p.close()
        active_alerts = seen_alerts
        entity_errors = 0
    else:
        enable_ver = mode == "memory_plus_second_look"
        p = WatchkeeperPipeline(db_path=":memory:", enable_memory=True, enable_verification=enable_ver)
        try:
            for frame in sc.frames:
                _, alerts = p.process_frame(frame)
                if enable_ver:
                    for al in alerts:
                        if al.status == AlertStatus.PENDING_VERIFICATION and sc.follow_up_frame is not None:
                            used_second_look = True
                            p.run_second_look(al, sc.follow_up_frame, simulated=True)
            raw_alerts = p.db.get_alerts(include_suppressed=False)
            active_alerts = [
                a for a in raw_alerts if a["status"] not in {AlertStatus.SUPPRESSED.value, AlertStatus.DISMISSED.value}
            ]
            entity_errors = 0
            # Check if S7 wrongly merged red & blue trucks
            if sc.sid == "S7":
                ents = p.db.conn.execute("SELECT COUNT(*) AS c FROM entities").fetchone()["c"]
                if ents < 2:
                    entity_errors += 1
        finally:
            p.close()

    # Normalize alert dicts/models
    levels = [a["severity"] if isinstance(a, dict) else a.severity.value for a in active_alerts]
    statuses = [a["status"] if isinstance(a, dict) else a.status.value for a in active_alerts]
    rules = [a["rule_id"] if isinstance(a, dict) else a.rule_id for a in active_alerts]

    if sc.expected_count == 0:
        passed = len(active_alerts) == 0
        got = "No alert" if not active_alerts else f"{levels[0]} ({rules[0]})"
        reason = "" if passed else f"False alarm raised: {levels[0]} via {rules[0]} (status={statuses[0]})"
    else:
        count_ok = len(active_alerts) == sc.expected_count
        level_ok = bool(active_alerts) and levels[0] == sc.expected_level
        rule_ok = (sc.expected_rule is None) or (bool(active_alerts) and rules[0] == sc.expected_rule)
        passed = count_ok and level_ok and rule_ok
        if not active_alerts:
            got = "No alert"
            reason = f"Missed expected {sc.expected_level} ({sc.expected_rule})"
        else:
            got = f"{levels[0]} x{len(active_alerts)} ({statuses[0]})"
            reason = "" if passed else f"Expected {sc.expected_level} x{sc.expected_count} ({sc.expected_rule}), got {got} ({rules[0]})"

    return {
        "sid": sc.sid,
        "description": sc.description,
        "expected": sc.expected_level,
        "got": got,
        "passed": passed,
        "reason": reason,
        "used_second_look": used_second_look,
        "fp": 1 if (sc.expected_count == 0 and len(active_alerts) > 0) else 0,
        "fn": 1 if (sc.expected_count > 0 and len(active_alerts) == 0) else 0,
        "tp": 1 if (sc.expected_count > 0 and passed) else 0,
        "entity_errors": entity_errors,
    }


def compute_evaluation_report() -> dict:
    """Return structured ablation metrics and per-scenario rows for S1-S15."""
    scenarios = build_approved_scenarios()
    modes = ["without_memory", "with_memory", "memory_plus_second_look"]
    summary = []
    rows_by_mode = {}
    for m in modes:
        rows = [_run_scenario(sc, m) for sc in scenarios]
        rows_by_mode[m] = rows
        passed = sum(1 for r in rows if r["passed"])
        tp = sum(r["tp"] for r in rows)
        fp = sum(r["fp"] for r in rows)
        fn = sum(r["fn"] for r in rows)
        prec = round(tp / (tp + fp), 2) if (tp + fp) else 0.0
        rec = round(tp / (tp + fn), 2) if (tp + fn) else 0.0
        ent_err = sum(r["entity_errors"] for r in rows)
        summary.append(
            {
                "mode": m,
                "passed": passed,
                "total": len(rows),
                "precision": prec,
                "recall": rec,
                "fp": fp,
                "fn": fn,
                "entity_errors": ent_err,
            }
        )
    return {"summary": summary, "rows": rows_by_mode}


def evaluate_all() -> None:
    scenarios = build_approved_scenarios()
    modes = ["without_memory", "with_memory", "memory_plus_second_look"]
    results_by_mode = {m: [_run_scenario(sc, m) for sc in scenarios] for m in modes}

    for m in modes:
        rows = results_by_mode[m]
        passed = sum(1 for r in rows if r["passed"])
        tp = sum(r["tp"] for r in rows)
        fp = sum(r["fp"] for r in rows)
        fn = sum(r["fn"] for r in rows)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        ent_err = sum(r["entity_errors"] for r in rows)
        print(f"\n=== MODE: {m} ===")
        print(f"Passed: {passed}/{len(rows)} | Precision: {prec:.2f} | Recall: {rec:.2f} | False alarms (FP): {fp} | Missed (FN): {fn} | Entity errors: {ent_err}")
        for r in rows:
            mark = "PASS" if r["passed"] else "FAIL"
            sim_tag = " [scripted-2nd-look]" if r["used_second_look"] else ""
            print(f"  {r['sid']:<4} [{mark}] expected={r['expected']:<8} got={r['got']:<28}{sim_tag} {('-> ' + r['reason']) if r['reason'] else ''}")


if __name__ == "__main__":
    evaluate_all()
