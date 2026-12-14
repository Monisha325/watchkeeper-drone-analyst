"""End-to-end Watchkeeper pipeline orchestrating perception, telemetry fusion, rules, and SQLite indexing."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from watchkeeper.db import WatchkeeperDB
from watchkeeper.rules import DEFAULT_RULES_CONFIG, RuleEngine
from watchkeeper.schemas import Alert, AlertStatus, FrameInput, FusedFrame, SiteState, TelemetryPoint
from watchkeeper.telemetry import DEFAULT_PROPERTY_CONFIG, PropertyMap, fuse_frame, sync_telemetry
from watchkeeper.text_parser import parse_text_frame


class WatchkeeperPipeline:
    """Processes frame + telemetry streams into fused logs, alerts, site state, and SQLite index."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        property_config: Path = DEFAULT_PROPERTY_CONFIG,
        rules_config: Path = DEFAULT_RULES_CONFIG,
    ) -> None:
        self.property_map = PropertyMap(property_config)
        self.rules = RuleEngine(rules_config, self.property_map)
        self.db = WatchkeeperDB(db_path)
        self._last_timestamp: Optional[datetime] = None

    def close(self) -> None:
        self.db.close()

    def process_frame(
        self,
        frame_input: FrameInput,
        telemetry_stream: Optional[list[TelemetryPoint]] = None,
        parser_used: str = "deterministic_text",
    ) -> tuple[FusedFrame, list[Alert]]:
        out_of_order = self._last_timestamp is not None and frame_input.timestamp < self._last_timestamp
        if not out_of_order:
            self._last_timestamp = frame_input.timestamp

        obs = parse_text_frame(
            frame_id=frame_input.frame_id,
            timestamp=frame_input.timestamp,
            text=frame_input.text,
            source_type=frame_input.source_type,
            parser_used=parser_used,
        )

        if frame_input.telemetry is not None:
            tel, tel_status = sync_telemetry(
                frame_input.timestamp,
                [frame_input.telemetry],
                max_delta_seconds=float(self.rules.config.get("telemetry_sync", {}).get("max_delta_seconds", 15)),
            )
        else:
            tel, tel_status = sync_telemetry(
                frame_input.timestamp,
                telemetry_stream or [],
                max_delta_seconds=float(self.rules.config.get("telemetry_sync", {}).get("max_delta_seconds", 15)),
            )

        fused = fuse_frame(obs, tel, tel_status, self.property_map, out_of_order=out_of_order)
        self.db.save_fused_frame(fused)

        alerts = self.rules.evaluate(fused, explicit_duration_s=frame_input.duration_seconds)
        for alert in alerts:
            self.db.save_alert(alert)

        self._update_site_state(fused)
        return fused, alerts

    def process_batch(
        self,
        frames: list[FrameInput],
        telemetry_stream: Optional[list[TelemetryPoint]] = None,
    ) -> list[tuple[FusedFrame, list[Alert]]]:
        return [self.process_frame(f, telemetry_stream=telemetry_stream) for f in frames]

    def _update_site_state(self, fused: FusedFrame) -> None:
        state = self.db.get_site_state()
        inside = set(state.inside_entities)
        visit_counts = dict(state.visit_counts_today)

        if self.property_map.is_inside_property(fused.zone):
            for obj in fused.observation.objects:
                label = " ".join(p for p in [obj.color, obj.make_model or obj.object_type] if p)
                inside.add(label)
                visit_counts[label] = visit_counts.get(label, 0) + 1

        open_alerts = [
            a["alert_id"]
            for a in self.db.get_alerts(include_suppressed=False)
            if a["status"] != AlertStatus.DISMISSED.value
        ]
        updated = SiteState(
            inside_entities=sorted(inside),
            visit_counts_today=visit_counts,
            open_alert_ids=open_alerts,
            total_frames=len(self.db.get_frames()),
            last_updated=fused.timestamp,
        )
        self.db.save_site_state(updated)
