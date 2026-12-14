"""Deterministic text-frame parser and keyword fallback parser for Watchkeeper."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

from watchkeeper.schemas import DetectedObject, Observation, SourceType

COLORS = {
    "red", "blue", "green", "black", "white", "silver", "gray", "grey",
    "yellow", "orange", "brown", "tan", "gold", "maroon", "navy",
}

VEHICLE_TYPES = {"truck", "car", "van", "suv", "pickup", "sedan", "motorcycle", "vehicle"}
PERSON_WORDS = {"person", "man", "woman", "pedestrian", "intruder", "courier", "delivery", "visitor", "someone", "figure"}
HAZARD_WORDS = {"smoke", "fire", "flame", "flames"}

MAKE_MODEL_PATTERNS = [
    r"\bford\s+f[- ]?150\b",
    r"\bhonda\s+accord\b",
    r"\btoyota\s+rav4\b",
    r"\btoyota\s+camry\b",
    r"\bchevy\s+silverado\b",
    r"\bsprinter\s+van\b",
]

ZONE_PATTERNS: list[tuple[str, str]] = [
    (r"\b(?:main|front|side|back|rear)\s+gate\b|\bgate\b", "main_gate"),
    (r"\brestricted(?:\s+zone|\s+shed|\s+vault)?\b|\btool\s+shed\b|\bvault\b", "restricted_zone"),
    (r"\bgarage\b", "garage"),
    (r"\bdriveway(?:\s+entrance)?\b", "driveway"),
    (r"\bcourtyard\b|\byard\b|\bpatio\b", "courtyard"),
    (r"\bperimeter\b|\bfence\b", "perimeter"),
]

ACTIVITY_MAP: list[tuple[str, str]] = [
    (r"\bstationary\b|\bparked\b|\bidl(?:e|es|ing)\b|\bwaiting\b|\bstopped\b", "stationary"),
    (r"\bloiter(?:ing)?\b|\blinger(?:ing)?\b|\bhanging\s+around\b", "lingering"),
    (r"\bentering\b|\bpulling\s+in\b|\bdriving\s+in\b", "entering"),
    (r"\bmoving\b|\bwalking\b|\brunning\b|\bdriving\b|\bpassing\b", "moving"),
    (r"\brising\b|\bburning\b|\bbillowing\b", "rising"),
    (r"\bspotted\b|\bdetected\b|\bseen\b", "spotted"),
]

CONFIDENCE_RE = re.compile(r"\[conf(?:idence)?\s*[:=]\s*(0?\.\d+|1\.0|1)\]", re.IGNORECASE)
PLATE_RE = re.compile(r"(?:\[plate\s*[:=]\s*|\bplate\s+)([A-Z0-9]{2,4}-?[A-Z0-9]{2,5})\]?", re.IGNORECASE)

WORD_NUMBERS = {
    "a": 1.0, "an": 1.0, "one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0,
    "five": 5.0, "six": 6.0, "seven": 7.0, "eight": 8.0, "nine": 9.0, "ten": 10.0,
    "fifteen": 15.0, "twenty": 20.0, "thirty": 30.0, "forty": 40.0, "forty-five": 45.0,
}

DURATION_NUM_RE = re.compile(
    r"\b(?:for\s+)?(\d+(?:\.\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty-five)\s+"
    r"(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b",
    re.IGNORECASE,
)


def extract_stated_duration_seconds(text: str) -> Optional[float]:
    """Extract stated durations like 'for 8 minutes', 'half an hour', 'for 45 seconds'."""
    lower = text.lower()
    if re.search(r"\bhalf\s+(?:an\s+)?hour\b", lower):
        return 1800.0
    if re.search(r"\bquarter\s+(?:of\s+an\s+)?hour\b", lower):
        return 900.0

    m = DURATION_NUM_RE.search(lower)
    if not m:
        return None
    raw_val, unit = m.group(1).lower(), m.group(2).lower()
    val = WORD_NUMBERS.get(raw_val)
    if val is None:
        val = float(raw_val)
    if unit.startswith("sec"):
        return val
    if unit.startswith("min"):
        return val * 60.0
    if unit.startswith("h"):
        return val * 3600.0
    return None


def _normalize_object_type(token: str) -> str:
    t = token.lower()
    if t in {"pickup"}:
        return "truck"
    if t in {"sedan", "suv"}:
        return "car"
    if t in {"man", "woman", "pedestrian", "intruder", "courier", "delivery", "visitor", "someone", "figure"}:
        return "person"
    if t in {"flame", "flames"}:
        return "fire"
    return t


def _extract_zone_cue(text: str) -> Optional[str]:
    lower = text.lower()
    for pattern, zone in ZONE_PATTERNS:
        if re.search(pattern, lower):
            return zone
    return None


def _extract_activity(text: str) -> str:
    lower = text.lower()
    for pattern, activity in ACTIVITY_MAP:
        if re.search(pattern, lower):
            return activity
    return "spotted"


def _extract_confidence(text: str) -> float:
    m = CONFIDENCE_RE.search(text)
    if m:
        return max(0.0, min(1.0, float(m.group(1))))
    lower = text.lower()
    if any(w in lower for w in ("blurry", "unclear", "uncertain", "low confidence", "shadowy", "partial")):
        return 0.52
    return 0.92


def _extract_plate(text: str) -> Optional[str]:
    m = PLATE_RE.search(text)
    if m:
        return m.group(1).upper()
    return None


def parse_text_frame(
    frame_id: str,
    timestamp: datetime,
    text: str,
    source_type: SourceType = SourceType.TEXT,
    parser_used: str = "deterministic_text",
) -> Observation:
    """Parse a text frame into a typed Observation using deterministic rules."""
    cleaned = re.sub(r"^frame\s*\d+\s*:\s*", "", text.strip(), flags=re.IGNORECASE)
    lower = cleaned.lower()

    if any(phrase in lower for phrase in ("nothing detected", "empty ", "all clear", "no objects", "false alarm cleared")):
        return Observation(
            frame_id=frame_id,
            timestamp=timestamp,
            source_type=source_type,
            raw_text=text,
            objects=[],
            parser_used=parser_used,
            prompt_version="text-v1",
        )

    zone_cue = _extract_zone_cue(cleaned)
    activity = _extract_activity(cleaned)
    confidence = _extract_confidence(cleaned)
    plate = _extract_plate(cleaned)
    stated_duration = extract_stated_duration_seconds(cleaned) if source_type == SourceType.TEXT else None

    objects: list[DetectedObject] = []

    # Check hazards first (smoke / fire)
    for hw in ("fire", "flame", "flames", "smoke"):
        if re.search(rf"\b{hw}\b", lower):
            objects.append(
                DetectedObject(
                    object_type=_normalize_object_type(hw),
                    activity="rising" if hw == "smoke" else "burning",
                    zone_cue=zone_cue,
                    confidence=confidence,
                )
            )

    # Check make/model patterns (implies vehicle)
    make_model: Optional[str] = None
    for pat in MAKE_MODEL_PATTERNS:
        m = re.search(pat, lower)
        if m:
            # Preserve clean capitalization like "Ford F150"
            raw_mm = m.group(0).strip()
            parts = raw_mm.split()
            make_model = " ".join(p.upper() if p.lower().startswith("f150") else p.capitalize() for p in parts)
            break

    words = re.findall(r"[a-z0-9-]+", lower)
    detected_color: Optional[str] = None
    for w in words:
        if w in COLORS:
            detected_color = "gray" if w == "grey" else w
            break

    # Vehicle detection
    vehicle_token: Optional[str] = None
    for w in words:
        if w in VEHICLE_TYPES:
            vehicle_token = _normalize_object_type(w)
            break
    if vehicle_token is None and make_model is not None:
        vehicle_token = "truck" if "f150" in make_model.lower() or "silverado" in make_model.lower() else "car"

    if vehicle_token is not None:
        attrs: dict[str, Any] = {}
        if any(k in lower for k in ("delivery", "courier", "parcel", "package")):
            attrs["role"] = "delivery"
        if plate:
            attrs["plate"] = plate
        objects.append(
            DetectedObject(
                object_type=vehicle_token,
                color=detected_color,
                make_model=make_model,
                activity=activity,
                zone_cue=zone_cue,
                confidence=confidence,
                attributes=attrs,
            )
        )

    # Person detection
    person_found = any(w in PERSON_WORDS for w in words)
    if person_found:
        attrs = {}
        if any(k in lower for k in ("delivery", "courier", "parcel", "package")):
            attrs["role"] = "delivery"
        objects.append(
            DetectedObject(
                object_type="person",
                color=detected_color if vehicle_token is None else None,
                activity=activity,
                zone_cue=zone_cue,
                confidence=confidence,
                attributes=attrs,
            )
        )

    # Package mention alone
    if not objects and any(k in lower for k in ("package", "parcel")):
        objects.append(
            DetectedObject(
                object_type="package",
                activity=activity,
                zone_cue=zone_cue,
                confidence=confidence,
            )
        )

    return Observation(
        frame_id=frame_id,
        timestamp=timestamp,
        source_type=source_type,
        raw_text=text,
        objects=objects,
        parser_used=parser_used,
        prompt_version="text-v1",
        stated_duration_seconds=stated_duration,
    )
