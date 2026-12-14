"""End-to-end Watchkeeper pipeline orchestrating perception, telemetry fusion, rules, and SQLite indexing."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from watchkeeper.db import WatchkeeperDB
from watchkeeper.memory import EntityMemory
from watchkeeper.rules import DEFAULT_RULES_CONFIG, RuleEngine
from watchkeeper.schemas import Alert, AlertStatus, FrameInput, FusedFrame, MatchConfidenceLabel, Observation, SiteState, SourceType, TelemetryPoint
from watchkeeper.telemetry import DEFAULT_PROPERTY_CONFIG, PropertyMap, fuse_frame, sync_telemetry
from watchkeeper.text_parser import parse_text_frame
from watchkeeper.verification import apply_second_look, needs_verification


class WatchkeeperPipeline:
    """Processes frame + telemetry streams into fused logs, alerts, site state, and SQLite index."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        property_config: Path = DEFAULT_PROPERTY_CONFIG,
        rules_config: Path = DEFAULT_RULES_CONFIG,
        enable_memory: bool = False,
        enable_verification: bool = False,
    ) -> None:
        self.property_map = PropertyMap(property_config)
        self.rules = RuleEngine(rules_config, self.property_map)
        self.db = WatchkeeperDB(db_path)
        self.enable_memory = enable_memory
        self.enable_verification = enable_verification
        self.memory = EntityMemory() if enable_memory else None
        self._last_timestamp: Optional[datetime] = None

    def close(self) -> None:
        self.db.close()

    def process_frame(
        self,
        frame_input: FrameInput,
        telemetry_stream: Optional[list[TelemetryPoint]] = None,
        parser_used: str = "deterministic_text",
        observation_override: Optional[Observation] = None,
    ) -> tuple[FusedFrame, list[Alert]]:
        out_of_order = self._last_timestamp is not None and frame_input.timestamp < self._last_timestamp
        if not out_of_order:
            self._last_timestamp = frame_input.timestamp

        obs = observation_override or parse_text_frame(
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

        entity_id_override: Optional[str] = None
        visit_count_override: Optional[int] = None
        memory_note = ""
        match_label: Optional[MatchConfidenceLabel] = None

        if self.memory is not None and fused.observation.objects:
            for idx_obj, det_obj in enumerate(fused.observation.objects):
                match_res = self.memory.match_or_register(det_obj, fused.zone, fused.timestamp)
                self.db.save_entity(match_res.entity)
                if idx_obj == 0:
                    entity_id_override = match_res.entity.entity_id
                    visit_count_override = match_res.visit_count_today
                    memory_note = match_res.memory_note
                    match_label = match_res.match_label

        explicit_dur = frame_input.duration_seconds
        if (
            explicit_dur is None
            and frame_input.source_type == SourceType.TEXT
            and obs.stated_duration_seconds is not None
        ):
            explicit_dur = obs.stated_duration_seconds

        alerts = self.rules.evaluate(
            fused,
            explicit_duration_s=explicit_dur,
            entity_id_override=entity_id_override,
            visit_count_override=visit_count_override,
            history_note=memory_note,
        )
        for alert in alerts:
            if self.enable_verification and needs_verification(alert, fused, self.rules, match_label=match_label):
                alert.status = AlertStatus.PENDING_VERIFICATION
            self.db.save_alert(alert)

        self._update_site_state(fused)
        return fused, alerts

    def run_second_look(
        self,
        alert: Alert,
        follow_up_input: FrameInput,
        simulated: bool = True,
    ) -> Alert:
        """Process a follow-up frame and resolve a PENDING_VERIFICATION alert."""
        obs = parse_text_frame(
            frame_id=follow_up_input.frame_id,
            timestamp=follow_up_input.timestamp,
            text=follow_up_input.text,
            source_type=follow_up_input.source_type,
        )
        tel, tel_status = sync_telemetry(
            follow_up_input.timestamp,
            [follow_up_input.telemetry] if follow_up_input.telemetry else [],
            max_delta_seconds=float(self.rules.config.get("telemetry_sync", {}).get("max_delta_seconds", 15)),
        )
        fused_follow = fuse_frame(obs, tel, tel_status, self.property_map)
        self.db.save_fused_frame(fused_follow)
        updated = apply_second_look(alert, fused_follow, self.rules, simulated=simulated)
        self.db.save_alert(updated)
        self._update_site_state(fused_follow)
        return updated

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
                if self.memory is None:
                    # Without EntityMemory, track unique visit count per label rather than raw frame count
                    visit_counts.setdefault(label, 1)

        if self.memory is not None:
            for ent in self.memory.entities.values():
                if ent.match_status != MatchConfidenceLabel.POSSIBLY_THE_SAME:
                    visit_counts[ent.display_name] = max(visit_counts.get(ent.display_name, 0), ent.visit_count_today)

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
