"""Transparent entity memory and similarity scoring across visits."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from watchkeeper.schemas import DetectedObject, EntityRecord, MatchConfidenceLabel


@dataclass
class MatchResult:
    entity: EntityRecord
    match_label: MatchConfidenceLabel
    score: float
    reasons: list[str]
    visit_count_today: int
    memory_note: str


class EntityMemory:
    """
    Tracks returning vehicles and people using a transparent score over
    type, colour, make/model, plate, zone, and time gap.
    Never silently merges uncertain matches: marks them 'possibly the same'.
    """

    def __init__(self) -> None:
        self.entities: dict[str, EntityRecord] = {}
        self._visits_by_entity_day: dict[tuple[str, str], list[datetime]] = {}

    @staticmethod
    def _is_vehicle(obj_type: str) -> bool:
        return obj_type.lower() in {"car", "truck", "van", "vehicle", "suv"}

    @staticmethod
    def _compatible_type(t1: str, t2: str) -> bool:
        a, b = t1.lower(), t2.lower()
        if a == b:
            return True
        if {a, b} <= {"car", "suv", "sedan"}:
            return True
        return False

    def score_candidate(
        self,
        obj: DetectedObject,
        zone: str,
        timestamp: datetime,
        candidate: EntityRecord,
    ) -> tuple[float, list[str]]:
        if not self._compatible_type(obj.object_type, candidate.entity_type):
            return 0.0, ["different object type"]

        reasons: list[str] = [f"type={obj.object_type}"]

        # Plate check is decisive for vehicles
        obs_plate = str(obj.attributes.get("plate", "")).upper()
        cand_plate = (candidate.known_label or "").upper() if candidate.known_label and "-" in candidate.known_label else ""
        if obs_plate and cand_plate:
            if obs_plate == cand_plate:
                return 1.0, [f"exact plate match ({obs_plate})"]
            return 0.0, [f"different plates ({obs_plate} != {cand_plate})"]

        score = 0.25  # compatible type

        # Color check
        if obj.color and candidate.color:
            if obj.color.lower() == candidate.color.lower():
                score += 0.25
                reasons.append(f"color={obj.color.lower()}")
            else:
                return 0.0, [f"different color ({obj.color} != {candidate.color})"]

        # Make/model check
        if obj.make_model and candidate.make_model:
            if obj.make_model.lower() == candidate.make_model.lower():
                score += 0.25
                reasons.append(f"model={obj.make_model}")
            else:
                return 0.0, [f"different model ({obj.make_model} != {candidate.make_model})"]

        # Zone proximity (do not penalize zone shift during an active stationary orbit)
        gap_s = abs((timestamp - candidate.last_seen).total_seconds())
        if zone == candidate.last_zone:
            score += 0.10
            reasons.append(f"same zone ({zone})")
        elif obj.activity == "stationary" and gap_s <= 600:
            score += 0.10
            reasons.append("orbiting angle view of stationary subject")
        elif zone != "unknown" and candidate.last_zone != "unknown":
            score += 0.05
            reasons.append("nearby property zone")

        # Time gap
        if gap_s <= 600:
            score += 0.15
            reasons.append(f"recent ({gap_s:.0f}s)")
        elif gap_s <= 14400:
            score += 0.08
            reasons.append(f"same half-day ({gap_s/3600:.1f}h)")
        else:
            score += 0.02

        # Generic unplated person has no biometric identity -> cap below confirmed-same threshold
        if obj.object_type.lower() == "person" and not obj.color:
            score = min(score, 0.72)
            reasons.append("generic person class (no unique ID)")

        # Unplated vehicle across separate visits (>10m) is never guaranteed identical
        if self._is_vehicle(obj.object_type) and not obs_plate and gap_s > 600:
            score = min(score, 0.80)
            reasons.append("no plate read across visits")

        return round(min(1.0, score), 3), reasons

    def match_or_register(
        self,
        obj: DetectedObject,
        zone: str,
        timestamp: datetime,
    ) -> MatchResult:
        best_entity: Optional[EntityRecord] = None
        best_score = 0.0
        best_reasons: list[str] = []

        for ent in self.entities.values():
            sc, reasons = self.score_candidate(obj, zone, timestamp, ent)
            if sc > best_score:
                best_score = sc
                best_entity = ent
                best_reasons = reasons

        day_str = timestamp.strftime("%Y-%m-%d")
        display = " ".join(p for p in [obj.color.capitalize() if obj.color else None, obj.make_model or obj.object_type] if p)
        obs_plate = str(obj.attributes.get("plate", "")).upper()

        if best_entity is not None and best_score >= 0.55:
            label = (
                MatchConfidenceLabel.SAME
                if best_score >= 0.85
                else MatchConfidenceLabel.POSSIBLY_THE_SAME
            )
            visits = self._visits_by_entity_day.setdefault((best_entity.entity_id, day_str), [])
            if not visits or all(abs((timestamp - v).total_seconds()) > 600 for v in visits):
                visits.append(timestamp)
                visits.sort()
            visit_num = len(visits)

            # Update existing record ONLY when SAME; when POSSIBLY_THE_SAME, keep candidate link without silent merge
            if label == MatchConfidenceLabel.SAME:
                best_entity.last_seen = max(best_entity.last_seen, timestamp)
                best_entity.last_zone = zone
                best_entity.visit_count_today = visit_num
                best_entity.match_status = label
                note = (
                    f"{best_entity.display_name}, visit #{visit_num} today "
                    f"(confirmed match, score={best_score:.2f}: {', '.join(best_reasons)})."
                )
                return MatchResult(best_entity, label, best_score, best_reasons, visit_num, note)

            # Uncertain: register a distinct observation entity linked as 'possibly the same'
            uncertain_id = f"ent_{uuid.uuid4().hex[:8]}"
            uncertain_ent = EntityRecord(
                entity_id=uncertain_id,
                entity_type=obj.object_type,
                color=obj.color,
                make_model=obj.make_model,
                display_name=display,
                first_seen=timestamp,
                last_seen=timestamp,
                visit_count_today=visit_num,
                last_zone=zone,
                known_label=obs_plate or f"possibly_same_as:{best_entity.entity_id}",
                match_status=MatchConfidenceLabel.POSSIBLY_THE_SAME,
            )
            self.entities[uncertain_id] = uncertain_ent
            note = (
                f"Possibly the same {best_entity.display_name} seen earlier "
                f"(identity is not confirmed; score={best_score:.2f}: {', '.join(best_reasons)}; visit #{visit_num} today)."
            )
            return MatchResult(uncertain_ent, MatchConfidenceLabel.POSSIBLY_THE_SAME, best_score, best_reasons, visit_num, note)

        # New distinct entity
        new_id = f"ent_{uuid.uuid4().hex[:8]}"
        new_ent = EntityRecord(
            entity_id=new_id,
            entity_type=obj.object_type,
            color=obj.color,
            make_model=obj.make_model,
            display_name=display,
            first_seen=timestamp,
            last_seen=timestamp,
            visit_count_today=1,
            last_zone=zone,
            known_label=obs_plate or None,
            match_status=MatchConfidenceLabel.SAME,
        )
        self.entities[new_id] = new_ent
        self._visits_by_entity_day[(new_id, day_str)] = [timestamp]
        note = f"First sighting of {display} today."
        return MatchResult(new_ent, MatchConfidenceLabel.SAME, 1.0, ["new entity"], 1, note)
