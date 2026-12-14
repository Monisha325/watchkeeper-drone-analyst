"""Deterministic YAML-driven security and drone-safety rule engine."""

from __future__ import annotations

import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import yaml

from watchkeeper.schemas import (
    Alert,
    AlertStatus,
    DetectedObject,
    FusedFrame,
    Severity,
)
from watchkeeper.telemetry import PropertyMap

DEFAULT_RULES_CONFIG = Path(__file__).resolve().parent.parent / "config" / "rules.yaml"


class RuleEngine:
    """Evaluates all 7 security/safety rules deterministically over fused frames."""

    def __init__(
        self,
        rules_path: Path = DEFAULT_RULES_CONFIG,
        property_map: Optional[PropertyMap] = None,
    ) -> None:
        with open(rules_path, "r", encoding="utf-8") as f:
            self.config: dict[str, Any] = yaml.safe_load(f)
        self.property_map = property_map or PropertyMap()
        self.rules: dict[str, Any] = self.config.get("rules", {})
        self.known = self.config.get("known_entities", {})
        self.night = self.config.get("night_window", {"start_hour": 22, "end_hour": 5})
        self.dedup_window_s: float = float(self.config.get("deduplication", {}).get("window_seconds", 300))

        # Stateful trackers keyed by subject signature
        self._dwell_start: dict[tuple[str, str], datetime] = {}
        self._dwell_frames: dict[tuple[str, str], list[str]] = {}
        self._dwell_alerts: dict[tuple[str, str], Alert] = {}
        self._last_seen_in_zone: dict[tuple[str, str], datetime] = {}
        self._vehicle_visits_by_day: dict[tuple[str, str], list[datetime]] = {}
        self._recent_alerts: dict[tuple[str, str, str], Alert] = {}

    def is_night(self, ts: datetime) -> bool:
        start_h = int(self.night.get("start_hour", 22))
        end_h = int(self.night.get("end_hour", 5))
        if start_h > end_h:
            return ts.hour >= start_h or ts.hour < end_h
        return start_h <= ts.hour < end_h

    @staticmethod
    def _subject_key(obj: DetectedObject) -> str:
        parts = [obj.object_type.lower()]
        if obj.color:
            parts.append(obj.color.lower())
        if obj.make_model:
            parts.append(obj.make_model.lower())
        return "|".join(parts)

    @staticmethod
    def _is_vehicle(obj: DetectedObject) -> bool:
        return obj.object_type.lower() in {"car", "truck", "van", "vehicle"}

    @staticmethod
    def _format_subject_prose(obj: DetectedObject) -> str:
        parts: list[str] = []
        if obj.color:
            parts.append(obj.color.capitalize())
        if obj.make_model:
            parts.append(obj.make_model)
        elif not parts:
            parts.append(obj.object_type.capitalize())
        else:
            parts.append(obj.object_type)
        return " ".join(parts)

    def _match_resident_vehicle(
        self, obj: DetectedObject
    ) -> tuple[Optional[dict[str, Any]], bool, Optional[str]]:
        """
        Identify resident vehicles strictly by registered plate in config/rules.yaml.
        Untrusted attributes (e.g. resident_verified) from text/VLM/API are ignored.
        Returns (confirmed_resident, is_probable_resident, note).
        """
        if not self._is_vehicle(obj):
            return None, False, None
        obs_plate = str(obj.attributes.get("plate", "")).upper()
        probable = False
        partial_note: Optional[str] = None

        for res in self.known.get("resident_vehicles", []):
            type_ok = (
                res.get("object_type", "").lower() == obj.object_type.lower()
                or (res.get("object_type", "").lower() == "car" and obj.object_type.lower() in {"car", "suv"})
            )
            color_ok = not res.get("color") or (obj.color or "").lower() == res["color"].lower()
            mm_ok = not res.get("make_model") or (obj.make_model or "").lower() == res["make_model"].lower()
            if type_ok and color_ok and mm_ok:
                res_plate = str(res.get("plate", "")).upper()
                if res_plate and obs_plate == res_plate:
                    return res, False, None
                if obs_plate:
                    # Explicit plate mismatch: confirmed non-resident lookalike -> keep full severity
                    return None, False, (
                        f"Lookalike of {res['label']} (plate {obs_plate} != {res_plate}); NOT suppressed."
                    )
                # Same color+model but plate missing/unverified -> probable resident (downgrade, never suppress)
                probable = True
                partial_note = (
                    f"Probable resident ({res['label']} color/model match, plate missing/unverified); "
                    "lowered to MEDIUM — confirm plate."
                )
        return None, probable, partial_note

    def _match_delivery_window(self, frame: FusedFrame, obj: DetectedObject) -> Optional[dict[str, Any]]:
        raw = (frame.observation.raw_text or "").lower()
        role = str(obj.attributes.get("role", "")).lower()
        for win in self.known.get("delivery_windows", []):
            if not (int(win["start_hour"]) <= frame.timestamp.hour < int(win["end_hour"])):
                continue
            if frame.zone not in win.get("allowed_zones", []):
                continue
            kws = [k.lower() for k in win.get("keywords", [])]
            if role == "delivery" or any(k in raw for k in kws):
                return win
        return None

    def _emit_or_dedup(
        self,
        rule_id: str,
        title: str,
        summary: str,
        severity: Severity,
        frame: FusedFrame,
        subject_key: str,
        recommended_action: str,
        entity_id: Optional[str] = None,
        history_note: str = "",
        suppressed_reason: Optional[str] = None,
        evidence_frame_ids: Optional[list[str]] = None,
    ) -> tuple[Alert, bool]:
        """Return (alert, is_new). Merges repeats within dedup window."""
        status = AlertStatus.SUPPRESSED if suppressed_reason else AlertStatus.OPEN
        dedup_key = (rule_id, frame.zone, subject_key)
        existing = self._recent_alerts.get(dedup_key)
        ev_ids = list(dict.fromkeys(evidence_frame_ids or [frame.frame_id]))

        if existing is not None and existing.status == status:
            gap = abs((frame.timestamp - existing.timestamp).total_seconds())
            if gap <= self.dedup_window_s:
                for fid in ev_ids:
                    if fid not in existing.frame_ids:
                        existing.frame_ids.append(fid)
                existing.dedup_count += 1
                return existing, False

        alert = Alert(
            alert_id=f"alt_{uuid.uuid4().hex[:10]}",
            rule_id=rule_id,
            title=title,
            summary=summary,
            severity=severity,
            status=status,
            zone=frame.zone,
            timestamp=frame.timestamp,
            frame_ids=ev_ids,
            telemetry_snapshot=frame.telemetry.model_dump(mode="json") if frame.telemetry else None,
            entity_id=entity_id,
            history_note=history_note,
            recommended_action=recommended_action,
            suppressed_reason=suppressed_reason,
        )
        self._recent_alerts[dedup_key] = alert
        return alert, True

    def _apply_known_overrides(
        self,
        rule_id: str,
        severity: Severity,
        frame: FusedFrame,
        obj: DetectedObject,
    ) -> tuple[Severity, Optional[str], Optional[str]]:
        resident, is_probable, partial_note = self._match_resident_vehicle(obj)
        if resident and rule_id in resident.get("suppress_rules", []):
            return severity, f"Suppressed: matched known resident '{resident['label']}' (plate {resident.get('plate')})", None

        if is_probable:
            rule_cfg = self.rules.get(rule_id, {})
            prob_sev = rule_cfg.get("probable_resident_severity")
            if prob_sev:
                return Severity(prob_sev), None, partial_note

        delivery = self._match_delivery_window(frame, obj)
        if delivery:
            if rule_id in delivery.get("suppress_rules", []):
                return severity, f"Suppressed: within {delivery['label']} ({delivery['start_hour']:02d}:00-{delivery['end_hour']:02d}:00)", None
            downgrades = delivery.get("downgrade_rules", {})
            if rule_id in downgrades:
                return Severity(downgrades[rule_id]), None, None

        return severity, None, partial_note

    def evaluate(
        self,
        frame: FusedFrame,
        explicit_duration_s: Optional[float] = None,
        entity_id_override: Optional[str] = None,
        visit_count_override: Optional[int] = None,
        history_note: str = "",
    ) -> list[Alert]:
        """Evaluate all enabled rules for a single FusedFrame. Returns newly raised or updated alerts."""
        results: list[Alert] = []
        hhmm = frame.timestamp.strftime("%H:%M")
        zone_words = self.property_map.zone_prose(frame.zone)

        # Rule 7: Drone safety from telemetry (always evaluated first, zero verification delay)
        r7 = self.rules.get("R7_drone_safety_telemetry", {})
        if r7.get("enabled", True) and frame.telemetry is not None:
            t = frame.telemetry
            breach_msg: Optional[str] = None
            sev = Severity(r7.get("severity_battery", "HIGH"))
            if not t.video_link_ok:
                breach_msg = f"Drone video link lost over {zone_words}, {hhmm}."
                sev = Severity(r7.get("severity_critical", "CRITICAL"))
            elif not t.geofence_ok:
                breach_msg = f"Drone geofence breach near {zone_words}, {hhmm}."
                sev = Severity(r7.get("severity_critical", "CRITICAL"))
            elif t.battery_pct < float(r7.get("min_battery_pct", 20.0)):
                breach_msg = f"Drone low battery ({t.battery_pct:.0f}%) at {zone_words}, {hhmm}."
            elif t.altitude_m > float(r7.get("max_altitude_m", 120.0)):
                breach_msg = f"Drone altitude breach ({t.altitude_m:.1f}m) at {zone_words}, {hhmm}."

            if breach_msg:
                alert, _ = self._emit_or_dedup(
                    rule_id="R7_drone_safety_telemetry",
                    title="Drone Safety Telemetry Alert",
                    summary=breach_msg,
                    severity=sev,
                    frame=frame,
                    subject_key="drone_telemetry",
                    recommended_action=r7.get("recommended_action", "Initiate Return-to-Home."),
                    history_note="Immediate telemetry safety check (no verification delay).",
                )
                results.append(alert)

        # Confirmed absence in this zone clears prior dwell timers for subjects no longer present
        present_keys = {(self._subject_key(o), frame.zone) for o in frame.observation.objects}
        for key in list(self._dwell_start.keys()):
            if key[1] == frame.zone and key not in present_keys:
                self._dwell_start.pop(key, None)
                self._dwell_frames.pop(key, None)
                self._dwell_alerts.pop(key, None)
                self._last_seen_in_zone.pop(key, None)

        max_dwell_gap_s = float(self.config.get("deduplication", {}).get("max_dwell_gap_seconds", 600))
        r1_max_gap_s = float(self.rules.get("R1_night_gate_loitering", {}).get("max_gap_seconds", 90))
        r5_cfg = self.rules.get("R5_stationary_vehicle_gate_or_garage", {})
        r5_max_gap_s = float(r5_cfg.get("max_gap_seconds", 180))
        r5_zones = set(r5_cfg.get("zones", ["main_gate", "garage"]))

        for obj in frame.observation.objects:
            subj = self._subject_key(obj)
            dwell_key = (subj, frame.zone)
            if obj.object_type.lower() == "person" and frame.zone == "main_gate":
                gap_limit = r1_max_gap_s
            elif self._is_vehicle(obj) and frame.zone in r5_zones:
                gap_limit = r5_max_gap_s
            else:
                gap_limit = max_dwell_gap_s

            # Track dwell / stationary time by event timestamp; reset only on gap > gap_limit
            # (Do NOT reset on noisy activity changes like "entering" while still in the same zone.)
            prev_seen = self._last_seen_in_zone.get(dwell_key)
            if (
                dwell_key not in self._dwell_start
                or (prev_seen is not None and (frame.timestamp - prev_seen).total_seconds() > gap_limit)
            ):
                self._dwell_start[dwell_key] = frame.timestamp
                self._dwell_frames[dwell_key] = [frame.frame_id]
                self._dwell_alerts.pop(dwell_key, None)
            else:
                if frame.timestamp < self._dwell_start[dwell_key]:
                    self._dwell_start[dwell_key] = frame.timestamp
                tracked = self._dwell_frames.setdefault(dwell_key, [])
                if frame.frame_id not in tracked:
                    tracked.append(frame.frame_id)
            if prev_seen is None or frame.timestamp > prev_seen:
                self._last_seen_in_zone[dwell_key] = frame.timestamp
            elapsed_s = max(0.0, (frame.timestamp - self._dwell_start[dwell_key]).total_seconds())
            effective_duration = explicit_duration_s if explicit_duration_s is not None else elapsed_s

            # Rule 6: Smoke or fire -> CRITICAL, immediate, no suppression
            r6 = self.rules.get("R6_smoke_or_fire", {})
            if r6.get("enabled", True) and obj.object_type.lower() in {"smoke", "fire"}:
                alert, _ = self._emit_or_dedup(
                    rule_id="R6_smoke_or_fire",
                    title=f"{obj.object_type.capitalize()} Detected",
                    summary=f"{obj.object_type.capitalize()} detected at {zone_words}, {hhmm}.",
                    severity=Severity(r6.get("severity", "CRITICAL")),
                    frame=frame,
                    subject_key=subj,
                    entity_id=entity_id_override,
                    recommended_action=r6.get("recommended_action", "Immediate emergency dispatch."),
                    history_note="Emergency hazard bypasses verification delay.",
                )
                results.append(alert)
                continue

            # Rule 1: Person lingering at main gate between 22:00 and 05:00
            # MEDIUM at >= 180s (3 min), upgraded in place to HIGH at >= 600s (10 min)
            r1 = self.rules.get("R1_night_gate_loitering", {})
            if (
                r1.get("enabled", True)
                and obj.object_type.lower() == "person"
                and frame.zone == r1.get("zone", "main_gate")
                and self.is_night(frame.timestamp)
                and obj.activity in {"lingering", "stationary", "present", "spotted", "entering"}
            ):
                medium_linger = float(r1.get("medium_linger_seconds", r1.get("min_linger_seconds", 180)))
                high_linger = float(r1.get("high_linger_seconds", 600))
                if effective_duration >= medium_linger:
                    target_sev = (
                        Severity(r1.get("upgrade_severity", "HIGH"))
                        if effective_duration >= high_linger
                        else Severity(r1.get("severity", "MEDIUM"))
                    )
                    sev, sup, note = self._apply_known_overrides("R1_night_gate_loitering", target_sev, frame, obj)
                    ev_ids = list(self._dwell_frames.get(dwell_key, [frame.frame_id]))
                    id_prefix = "Identity is not confirmed across sightings; " if entity_id_override is None else ""
                    existing_dwell = self._dwell_alerts.get(dwell_key)

                    if existing_dwell is not None and existing_dwell.status != AlertStatus.SUPPRESSED:
                        for fid in ev_ids:
                            if fid not in existing_dwell.frame_ids:
                                existing_dwell.frame_ids.append(fid)
                        existing_dwell.dedup_count += 1
                        prev_sev = existing_dwell.severity
                        if sev == Severity.HIGH and prev_sev != Severity.HIGH:
                            existing_dwell.severity = Severity.HIGH
                            existing_dwell.timestamp = frame.timestamp
                            existing_dwell.summary = f"Person loitering at {zone_words}, {hhmm}."
                            existing_dwell.history_note = (
                                history_note
                                or note
                                or f"{id_prefix}Upgraded from {prev_sev.value} to HIGH after {effective_duration:.0f}s (>= {high_linger:.0f}s)."
                            )
                        else:
                            existing_dwell.history_note = (
                                history_note
                                or note
                                or f"{id_prefix}Dwell duration {effective_duration:.0f}s (>= {medium_linger:.0f}s)."
                            )
                        results.append(existing_dwell)
                    else:
                        default_note = f"{id_prefix}Dwell duration {effective_duration:.0f}s (>= {medium_linger:.0f}s)."
                        alert, _ = self._emit_or_dedup(
                            rule_id="R1_night_gate_loitering",
                            title="Night Gate Loitering",
                            summary=f"Person loitering at {zone_words}, {hhmm}.",
                            severity=sev,
                            frame=frame,
                            subject_key=subj,
                            entity_id=entity_id_override,
                            recommended_action=r1.get("recommended_action", ""),
                            history_note=history_note or note or default_note,
                            suppressed_reason=sup,
                            evidence_frame_ids=ev_ids,
                        )
                        self._dwell_alerts[dwell_key] = alert
                        results.append(alert)

            # Rule 4: Person at perimeter or restricted zone
            r4 = self.rules.get("R4_person_perimeter_or_restricted", {})
            if (
                r4.get("enabled", True)
                and obj.object_type.lower() == "person"
                and frame.zone in r4.get("zones", ["perimeter", "restricted_zone"])
            ):
                sev, sup, note = self._apply_known_overrides("R4_person_perimeter_or_restricted", Severity(r4.get("severity", "HIGH")), frame, obj)
                alert, _ = self._emit_or_dedup(
                    rule_id="R4_person_perimeter_or_restricted",
                    title="Person in Restricted/Perimeter Zone",
                    summary=f"Person detected at {zone_words}, {hhmm}.",
                    severity=sev,
                    frame=frame,
                    subject_key=subj,
                    entity_id=entity_id_override,
                    recommended_action=r4.get("recommended_action", ""),
                    history_note=history_note or note or "",
                    suppressed_reason=sup,
                )
                results.append(alert)

            # Vehicle rules (R2, R3, R5)
            if self._is_vehicle(obj):
                # Rule 2: Unknown vehicle inside the property at night
                r2 = self.rules.get("R2_night_unknown_vehicle_inside", {})
                if (
                    r2.get("enabled", True)
                    and self.property_map.is_inside_property(frame.zone)
                    and self.is_night(frame.timestamp)
                ):
                    sev, sup, note = self._apply_known_overrides("R2_night_unknown_vehicle_inside", Severity(r2.get("severity", "HIGH")), frame, obj)
                    desc = self._format_subject_prose(obj)
                    alert, _ = self._emit_or_dedup(
                        rule_id="R2_night_unknown_vehicle_inside",
                        title="Unknown Vehicle Inside Property at Night",
                        summary=f"{desc} inside {zone_words} at {hhmm}.",
                        severity=sev,
                        frame=frame,
                        subject_key=subj,
                        entity_id=entity_id_override,
                        recommended_action=r2.get("recommended_action", ""),
                        history_note=history_note or note or "",
                        suppressed_reason=sup,
                    )
                    results.append(alert)

                # Rule 3: Same unknown vehicle entering >= 2 times in a day
                r3 = self.rules.get("R3_repeat_unknown_vehicle_same_day", {})
                if r3.get("enabled", True):
                    day_key = (subj, frame.timestamp.strftime("%Y-%m-%d"))
                    visits = self._vehicle_visits_by_day.setdefault(day_key, [])
                    # Count new visit if first sighting today or gap > 10 minutes since previous visit
                    if visit_count_override is not None:
                        visit_count = visit_count_override
                    else:
                        if not visits or all(abs((frame.timestamp - v).total_seconds()) > 600 for v in visits):
                            visits.append(frame.timestamp)
                            visits.sort()
                        visit_count = len(visits)

                    if visit_count >= int(r3.get("min_entries_per_day", 2)):
                        sev, sup, note = self._apply_known_overrides("R3_repeat_unknown_vehicle_same_day", Severity(r3.get("severity", "MEDIUM")), frame, obj)
                        desc = self._format_subject_prose(obj)
                        alert, _ = self._emit_or_dedup(
                            rule_id="R3_repeat_unknown_vehicle_same_day",
                            title="Repeat Unknown Vehicle Entry",
                            summary=f"{desc} entry #{visit_count} today at {zone_words}, {hhmm}.",
                            severity=sev,
                            frame=frame,
                            subject_key=subj,
                            entity_id=entity_id_override,
                            recommended_action=r3.get("recommended_action", ""),
                            history_note=history_note or note or f"Visit #{visit_count} today.",
                            suppressed_reason=sup,
                        )
                        results.append(alert)

                # Rule 5: Vehicle stationary near gate or garage beyond N minutes
                r5 = self.rules.get("R5_stationary_vehicle_gate_or_garage", {})
                if (
                    r5.get("enabled", True)
                    and frame.zone in r5.get("zones", ["main_gate", "garage"])
                    and obj.activity in {"stationary", "parked", "spotted", "present"}
                ):
                    min_stat = float(r5.get("min_stationary_seconds", 300))
                    if effective_duration > min_stat:
                        sev, sup, note = self._apply_known_overrides("R5_stationary_vehicle_gate_or_garage", Severity(r5.get("severity", "LOW")), frame, obj)
                        desc = self._format_subject_prose(obj)
                        alert, _ = self._emit_or_dedup(
                            rule_id="R5_stationary_vehicle_gate_or_garage",
                            title="Stationary Vehicle Near Gate/Garage",
                            summary=f"{desc} stationary at {zone_words}, {hhmm}.",
                            severity=sev,
                            frame=frame,
                            subject_key=subj,
                            entity_id=entity_id_override,
                            recommended_action=r5.get("recommended_action", ""),
                            history_note=history_note or note or f"Stationary for {effective_duration:.0f}s (> {min_stat:.0f}s).",
                            suppressed_reason=sup,
                            evidence_frame_ids=list(self._dwell_frames.get(dwell_key, [frame.frame_id])),
                        )
                        results.append(alert)

        return results
