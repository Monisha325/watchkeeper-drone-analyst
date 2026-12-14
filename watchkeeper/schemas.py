"""Typed Pydantic schemas shared across text, video, telemetry, rules, and API layers."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


class SourceType(str, Enum):
    TEXT = "text"
    VIDEO = "video"


class TelemetryStatus(str, Enum):
    SYNCED = "synced"
    INTERPOLATED = "interpolated"
    MISSING = "missing"


class Severity(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class AlertStatus(str, Enum):
    OPEN = "OPEN"
    PENDING_VERIFICATION = "PENDING_VERIFICATION"
    VERIFIED = "VERIFIED"
    DOWNGRADED = "DOWNGRADED"
    DISMISSED = "DISMISSED"
    SUPPRESSED = "SUPPRESSED"


class MatchConfidenceLabel(str, Enum):
    SAME = "same"
    POSSIBLY_THE_SAME = "possibly the same"
    DIFFERENT = "different"


class DetectedObject(BaseModel):
    object_type: str = Field(..., description="Normalized type: person, truck, car, van, smoke, fire, package, unknown")
    color: Optional[str] = Field(default=None, description="Dominant color if visible")
    make_model: Optional[str] = Field(default=None, description="Vehicle make/model or person descriptor")
    activity: str = Field(default="present", description="spotted, lingering, stationary, entering, moving, rising")
    zone_cue: Optional[str] = Field(default=None, description="Zone mentioned in text or visual cue")
    confidence: float = Field(default=0.9, ge=0.0, le=1.0)
    bbox: Optional[list[float]] = Field(default=None, description="Optional normalized [x1, y1, x2, y2]")
    attributes: dict[str, Any] = Field(default_factory=dict)


class Observation(BaseModel):
    frame_id: str
    timestamp: datetime
    source_type: SourceType = SourceType.TEXT
    raw_text: Optional[str] = None
    image_path: Optional[str] = None
    objects: list[DetectedObject] = Field(default_factory=list)
    parser_used: str = Field(default="deterministic_text")
    prompt_version: str = Field(default="v1")
    raw_model_output: Optional[str] = None
    stated_duration_seconds: Optional[float] = Field(
        default=None,
        description="Duration extracted from typed text (e.g. 'for 8 minutes'); never populated for video.",
    )


class TelemetryPoint(BaseModel):
    timestamp: datetime
    x: float
    y: float
    altitude_m: float = 25.0
    battery_pct: float = 85.0
    geofence_ok: bool = True
    video_link_ok: bool = True
    source: str = Field(default="simulated")


class FusedFrame(BaseModel):
    frame_id: str
    timestamp: datetime
    observation: Observation
    telemetry: Optional[TelemetryPoint] = None
    telemetry_status: TelemetryStatus = TelemetryStatus.MISSING
    zone: str = "unknown"
    log_line: str
    out_of_order: bool = False


class VerificationStep(BaseModel):
    step_id: str
    command: str
    target_zone: str
    simulated: bool = True
    follow_up_frame_id: Optional[str] = None
    outcome: str = "pending"
    notes: str = ""
    timestamp: datetime


class Alert(BaseModel):
    alert_id: str
    rule_id: str
    title: str
    summary: str
    severity: Severity
    status: AlertStatus = AlertStatus.OPEN
    zone: str
    timestamp: datetime
    frame_ids: list[str] = Field(default_factory=list)
    telemetry_snapshot: Optional[dict[str, Any]] = None
    entity_id: Optional[str] = None
    history_note: str = ""
    recommended_action: str = ""
    verification_steps: list[VerificationStep] = Field(default_factory=list)
    dedup_count: int = 1
    suppressed_reason: Optional[str] = None


class EntityRecord(BaseModel):
    entity_id: str
    entity_type: str
    color: Optional[str] = None
    make_model: Optional[str] = None
    display_name: str
    first_seen: datetime
    last_seen: datetime
    visit_count_today: int = 1
    last_zone: str = "unknown"
    known_label: Optional[str] = None
    match_status: MatchConfidenceLabel = MatchConfidenceLabel.SAME


class SiteState(BaseModel):
    inside_entities: list[str] = Field(default_factory=list)
    visit_counts_today: dict[str, int] = Field(default_factory=dict)
    open_alert_ids: list[str] = Field(default_factory=list)
    total_frames: int = 0
    last_updated: Optional[datetime] = None


class FrameInput(BaseModel):
    frame_id: str
    timestamp: datetime
    text: str
    source_type: SourceType = SourceType.TEXT
    telemetry: Optional[TelemetryPoint] = None
    duration_seconds: Optional[float] = Field(
        default=None,
        description="Optional explicit dwell/stationary duration in seconds observed by tracker/frame metadata.",
    )
