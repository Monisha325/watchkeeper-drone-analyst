"""Telemetry time-sync, 2D coordinate-to-zone mapping, and human log formatting."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

import yaml

from watchkeeper.schemas import (
    DetectedObject,
    FusedFrame,
    Observation,
    SourceType,
    TelemetryPoint,
    TelemetryStatus,
)

DEFAULT_PROPERTY_CONFIG = Path(__file__).resolve().parent.parent / "config" / "property.yaml"


class PropertyMap:
    """Loads named property zones and maps (x, y) coordinates to zone IDs."""

    def __init__(self, config_path: Path = DEFAULT_PROPERTY_CONFIG) -> None:
        with open(config_path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
        self.property_meta: dict = data.get("property", {})
        self.zones: dict[str, dict] = data.get("zones", {})

    def map_coords_to_zone(self, x: float, y: float) -> str:
        # Check specific inner/named zones before broad perimeter fallback
        priority_order = ["restricted_zone", "garage", "courtyard", "driveway", "main_gate"]
        for zone_id in priority_order:
            z = self.zones.get(zone_id)
            if not z:
                continue
            if z["x_min"] <= x <= z["x_max"] and z["y_min"] <= y <= z["y_max"]:
                return zone_id

        bounds = self.property_meta.get("bounds", {})
        min_x = bounds.get("min_x", 0.0)
        max_x = bounds.get("max_x", 100.0)
        min_y = bounds.get("min_y", 0.0)
        max_y = bounds.get("max_y", 100.0)
        if min_x <= x <= max_x and min_y <= y <= max_y:
            return "perimeter"
        return "outside_property"

    def is_inside_property(self, zone_id: str) -> bool:
        z = self.zones.get(zone_id)
        return bool(z and z.get("inside_property", False))

    def zone_prose(self, zone_id: str) -> str:
        return zone_id.replace("_", " ")


def sync_telemetry(
    frame_ts: datetime,
    telemetry_stream: list[TelemetryPoint],
    max_delta_seconds: float = 15.0,
) -> tuple[Optional[TelemetryPoint], TelemetryStatus]:
    """Match a frame timestamp to the closest telemetry point within tolerance."""
    if not telemetry_stream:
        return None, TelemetryStatus.MISSING

    best_point: Optional[TelemetryPoint] = None
    best_delta = float("inf")
    for pt in telemetry_stream:
        delta = abs((pt.timestamp - frame_ts).total_seconds())
        if delta < best_delta:
            best_delta = delta
            best_point = pt

    if best_point is None or best_delta > max_delta_seconds:
        return None, TelemetryStatus.MISSING
    if best_delta == 0.0:
        return best_point, TelemetryStatus.SYNCED
    return best_point, TelemetryStatus.INTERPOLATED


def _format_object_label(obj: DetectedObject) -> str:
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


def format_log_line(observation: Observation, zone: str) -> str:
    """Format an Observation + zone into audit log prose, e.g. 'Blue Ford F150 spotted at garage, 12:00.'"""
    hhmm = observation.timestamp.strftime("%H:%M")
    zone_words = zone.replace("_", " ") if zone != "unknown" else "unknown zone"

    if not observation.objects:
        return f"No objects spotted at {zone_words}, {hhmm}."

    primary = observation.objects[0]
    label = _format_object_label(primary)
    activity = primary.activity or "spotted"
    if len(observation.objects) > 1:
        extra = ", ".join(_format_object_label(o).lower() for o in observation.objects[1:])
        return f"{label} (with {extra}) {activity} at {zone_words}, {hhmm}."
    return f"{label} {activity} at {zone_words}, {hhmm}."


def fuse_frame(
    observation: Observation,
    telemetry: Optional[TelemetryPoint],
    telemetry_status: TelemetryStatus,
    property_map: PropertyMap,
    out_of_order: bool = False,
) -> FusedFrame:
    """
    Combine an Observation with synced telemetry into a FusedFrame.
    For orbiting video cameras, prefer the visual zone_cue of what the camera sees
    rather than assuming the object sits directly beneath the drone's coordinates.
    """
    zone = "unknown"
    visual_cue = next((o.zone_cue for o in observation.objects if o.zone_cue), None)
    if observation.source_type == SourceType.VIDEO and visual_cue:
        zone = visual_cue
    elif telemetry is not None:
        zone = property_map.map_coords_to_zone(telemetry.x, telemetry.y)
    elif visual_cue:
        zone = visual_cue
    elif observation.raw_text:
        from watchkeeper.text_parser import _extract_zone_cue

        zone = _extract_zone_cue(observation.raw_text) or "unknown"

    log_line = format_log_line(observation, zone)
    return FusedFrame(
        frame_id=observation.frame_id,
        timestamp=observation.timestamp,
        observation=observation,
        telemetry=telemetry,
        telemetry_status=telemetry_status,
        zone=zone,
        log_line=log_line,
        out_of_order=out_of_order,
    )
