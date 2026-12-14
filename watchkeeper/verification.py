"""Active second-look verification step before escalating ambiguous/low-confidence alerts."""

from __future__ import annotations

import uuid
from typing import Optional

from watchkeeper.rules import RuleEngine
from watchkeeper.schemas import (
    Alert,
    AlertStatus,
    FusedFrame,
    MatchConfidenceLabel,
    Severity,
    VerificationStep,
)


def needs_verification(
    alert: Alert,
    fused: FusedFrame,
    rules: RuleEngine,
    match_label: Optional[MatchConfidenceLabel] = None,
) -> bool:
    """Return True if an OPEN alert should trigger a simulated/real second look before escalating."""
    if alert.status != AlertStatus.OPEN:
        return False
    rule_cfg = rules.rules.get(alert.rule_id, {})
    if rule_cfg.get("bypass_verification", False):
        return False

    conf_thresh = float(rule_cfg.get("requires_verification_below_confidence", 0.70))
    min_obj_conf = min((o.confidence for o in fused.observation.objects), default=1.0)
    if min_obj_conf < conf_thresh:
        return True
    if match_label == MatchConfidenceLabel.POSSIBLY_THE_SAME and alert.rule_id in {
        "R2_night_unknown_vehicle_inside",
        "R3_repeat_unknown_vehicle_same_day",
    }:
        return True
    return False


def apply_second_look(
    alert: Alert,
    follow_up: FusedFrame,
    rules: RuleEngine,
    simulated: bool = True,
) -> Alert:
    """
    Execute second-look verification using a follow-up frame (scripted on text -> simulated=True).
    Updates alert status to VERIFIED, DOWNGRADED, SUPPRESSED, or DISMISSED.
    """
    tag = "[Simulated second look]" if simulated else "[Video second look]"
    objs = follow_up.observation.objects

    if not objs:
        outcome = "dismissed"
        notes = f"{tag} Follow-up check at {follow_up.zone.replace('_', ' ')} found no object (false alarm dismissed)."
        alert.status = AlertStatus.DISMISSED
        alert.history_note = f"{alert.history_note} {notes}".strip()
    else:
        primary = objs[0]
        resident, is_probable, _ = rules._match_resident_vehicle(primary)
        if resident and alert.rule_id in resident.get("suppress_rules", []):
            outcome = "suppressed"
            notes = f"{tag} Plate {resident.get('plate')} matched known resident '{resident['label']}'; alert cleared."
            alert.status = AlertStatus.SUPPRESSED
            alert.suppressed_reason = notes
        elif is_probable and alert.severity == Severity.HIGH:
            outcome = "downgraded"
            notes = f"{tag} Probable resident look without plate; downgraded from HIGH to MEDIUM."
            alert.severity = Severity.MEDIUM
            alert.status = AlertStatus.DOWNGRADED
            alert.history_note = f"{alert.history_note} {notes}".strip()
        else:
            outcome = "confirmed"
            notes = (
                f"{tag} Follow-up confirmed {primary.object_type} at "
                f"{follow_up.zone.replace('_', ' ')} (conf={primary.confidence:.2f})."
            )
            alert.status = AlertStatus.VERIFIED
            alert.history_note = f"{alert.history_note} {notes}".strip()

    if follow_up.frame_id not in alert.frame_ids:
        alert.frame_ids.append(follow_up.frame_id)

    alert.verification_steps.append(
        VerificationStep(
            step_id=f"ver_{uuid.uuid4().hex[:8]}",
            command=f"reposition_to_zone({alert.zone}) -> second_look",
            target_zone=alert.zone,
            simulated=simulated,
            follow_up_frame_id=follow_up.frame_id,
            outcome=outcome,
            notes=notes,
            timestamp=follow_up.timestamp,
        )
    )
    return alert
