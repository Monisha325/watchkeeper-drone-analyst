"""SQLite + FTS5 storage and typed query layer for Watchkeeper."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from watchkeeper.schemas import Alert, EntityRecord, FusedFrame, SiteState

STOP_WORDS = {"show", "all", "events", "event", "the", "a", "an", "for", "me", "find", "get", "list", "in", "at", "on"}


class WatchkeeperDB:
    """Manages SQLite persistence + FTS5 full-text search across frames and alerts."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self.db_path = str(db_path)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        self.conn.close()

    def _init_schema(self) -> None:
        cur = self.conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS frames (
                frame_id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                source_type TEXT NOT NULL,
                zone TEXT NOT NULL,
                log_line TEXT NOT NULL,
                raw_text TEXT,
                image_path TEXT,
                telemetry_status TEXT NOT NULL,
                out_of_order INTEGER NOT NULL DEFAULT 0,
                parser_used TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS kv_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS telemetry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                frame_id TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                x REAL NOT NULL,
                y REAL NOT NULL,
                altitude_m REAL NOT NULL,
                battery_pct REAL NOT NULL,
                geofence_ok INTEGER NOT NULL,
                video_link_ok INTEGER NOT NULL,
                source TEXT NOT NULL,
                FOREIGN KEY(frame_id) REFERENCES frames(frame_id)
            );

            CREATE TABLE IF NOT EXISTS observations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                frame_id TEXT NOT NULL,
                object_type TEXT NOT NULL,
                color TEXT,
                make_model TEXT,
                activity TEXT NOT NULL,
                zone_cue TEXT,
                confidence REAL NOT NULL,
                attributes_json TEXT NOT NULL,
                FOREIGN KEY(frame_id) REFERENCES frames(frame_id)
            );

            CREATE TABLE IF NOT EXISTS entities (
                entity_id TEXT PRIMARY KEY,
                entity_type TEXT NOT NULL,
                color TEXT,
                make_model TEXT,
                display_name TEXT NOT NULL,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                visit_count_today INTEGER NOT NULL,
                last_zone TEXT NOT NULL,
                known_label TEXT,
                match_status TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_id TEXT NOT NULL,
                frame_id TEXT NOT NULL,
                zone TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                visit_number_today INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS alerts (
                alert_id TEXT PRIMARY KEY,
                rule_id TEXT NOT NULL,
                title TEXT NOT NULL,
                summary TEXT NOT NULL,
                severity TEXT NOT NULL,
                status TEXT NOT NULL,
                zone TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                frame_ids_json TEXT NOT NULL,
                telemetry_snapshot_json TEXT,
                entity_id TEXT,
                history_note TEXT NOT NULL,
                recommended_action TEXT NOT NULL,
                verification_steps_json TEXT NOT NULL,
                dedup_count INTEGER NOT NULL DEFAULT 1,
                suppressed_reason TEXT
            );

            CREATE TABLE IF NOT EXISTS site_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                state_json TEXT NOT NULL
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts USING fts5(
                frame_id UNINDEXED,
                zone,
                log_line,
                raw_text,
                objects_text
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS alerts_fts USING fts5(
                alert_id UNINDEXED,
                rule_id,
                zone,
                title,
                summary,
                history_note
            );
            """
        )
        self.conn.commit()

    def save_fused_frame(self, fused: FusedFrame) -> None:
        cur = self.conn.cursor()
        obs = fused.observation
        cur.execute(
            """
            INSERT OR REPLACE INTO frames
            (frame_id, timestamp, source_type, zone, log_line, raw_text, image_path, telemetry_status, out_of_order, parser_used)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fused.frame_id,
                fused.timestamp.isoformat(),
                obs.source_type.value,
                fused.zone,
                fused.log_line,
                obs.raw_text,
                obs.image_path,
                fused.telemetry_status.value,
                int(fused.out_of_order),
                obs.parser_used,
            ),
        )
        cur.execute("DELETE FROM telemetry WHERE frame_id = ?", (fused.frame_id,))
        if fused.telemetry is not None:
            t = fused.telemetry
            cur.execute(
                """
                INSERT INTO telemetry
                (frame_id, timestamp, x, y, altitude_m, battery_pct, geofence_ok, video_link_ok, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fused.frame_id,
                    t.timestamp.isoformat(),
                    t.x,
                    t.y,
                    t.altitude_m,
                    t.battery_pct,
                    int(t.geofence_ok),
                    int(t.video_link_ok),
                    t.source,
                ),
            )

        cur.execute("DELETE FROM observations WHERE frame_id = ?", (fused.frame_id,))
        objects_tokens: list[str] = []
        for obj in obs.objects:
            cur.execute(
                """
                INSERT INTO observations
                (frame_id, object_type, color, make_model, activity, zone_cue, confidence, attributes_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fused.frame_id,
                    obj.object_type,
                    obj.color,
                    obj.make_model,
                    obj.activity,
                    obj.zone_cue,
                    obj.confidence,
                    json.dumps(obj.attributes),
                ),
            )
            objects_tokens.extend(p for p in [obj.object_type, obj.color, obj.make_model, obj.activity] if p)

        cur.execute("DELETE FROM frames_fts WHERE frame_id = ?", (fused.frame_id,))
        cur.execute(
            "INSERT INTO frames_fts (frame_id, zone, log_line, raw_text, objects_text) VALUES (?, ?, ?, ?, ?)",
            (
                fused.frame_id,
                fused.zone,
                fused.log_line,
                obs.raw_text or "",
                " ".join(objects_tokens),
            ),
        )
        self.conn.commit()

    def save_alert(self, alert: Alert) -> None:
        cur = self.conn.cursor()
        cur.execute(
            """
            INSERT OR REPLACE INTO alerts
            (alert_id, rule_id, title, summary, severity, status, zone, timestamp,
             frame_ids_json, telemetry_snapshot_json, entity_id, history_note,
             recommended_action, verification_steps_json, dedup_count, suppressed_reason)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                alert.alert_id,
                alert.rule_id,
                alert.title,
                alert.summary,
                alert.severity.value,
                alert.status.value,
                alert.zone,
                alert.timestamp.isoformat(),
                json.dumps(alert.frame_ids),
                json.dumps(alert.telemetry_snapshot) if alert.telemetry_snapshot else None,
                alert.entity_id,
                alert.history_note,
                alert.recommended_action,
                json.dumps([s.model_dump(mode="json") for s in alert.verification_steps]),
                alert.dedup_count,
                alert.suppressed_reason,
            ),
        )
        cur.execute("DELETE FROM alerts_fts WHERE alert_id = ?", (alert.alert_id,))
        cur.execute(
            "INSERT INTO alerts_fts (alert_id, rule_id, zone, title, summary, history_note) VALUES (?, ?, ?, ?, ?, ?)",
            (alert.alert_id, alert.rule_id, alert.zone, alert.title, alert.summary, alert.history_note),
        )
        self.conn.commit()

    def save_entity(self, entity: EntityRecord) -> None:
        cur = self.conn.cursor()
        cur.execute(
            """
            INSERT OR REPLACE INTO entities
            (entity_id, entity_type, color, make_model, display_name, first_seen, last_seen,
             visit_count_today, last_zone, known_label, match_status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entity.entity_id,
                entity.entity_type,
                entity.color,
                entity.make_model,
                entity.display_name,
                entity.first_seen.isoformat(),
                entity.last_seen.isoformat(),
                entity.visit_count_today,
                entity.last_zone,
                entity.known_label,
                entity.match_status.value,
            ),
        )
        self.conn.commit()

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO kv_meta (key, value) VALUES (?, ?)", (key, value))
        self.conn.commit()

    def get_meta(self, key: str) -> Optional[str]:
        row = self.conn.execute("SELECT value FROM kv_meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def get_entities(self, entity_type: Optional[str] = None) -> list[dict[str, Any]]:
        if entity_type:
            rows = self.conn.execute(
                "SELECT * FROM entities WHERE LOWER(entity_type) = ? ORDER BY last_seen DESC",
                (entity_type.lower(),),
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM entities ORDER BY last_seen DESC").fetchall()
        return [dict(r) for r in rows]

    def save_site_state(self, state: SiteState) -> None:
        cur = self.conn.cursor()
        cur.execute(
            "INSERT OR REPLACE INTO site_state (id, state_json) VALUES (1, ?)",
            (state.model_dump_json(),),
        )
        self.conn.commit()

    def get_site_state(self) -> SiteState:
        row = self.conn.execute("SELECT state_json FROM site_state WHERE id = 1").fetchone()
        if row is None:
            return SiteState()
        return SiteState.model_validate_json(row["state_json"])

    def get_frames(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM frames ORDER BY timestamp ASC, frame_id ASC").fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            obs = self.conn.execute("SELECT * FROM observations WHERE frame_id = ?", (r["frame_id"],)).fetchall()
            tel = self.conn.execute("SELECT * FROM telemetry WHERE frame_id = ?", (r["frame_id"],)).fetchone()
            d["objects"] = [dict(o) for o in obs]
            d["telemetry"] = dict(tel) if tel else None
            if d.get("image_path"):
                d["image_url"] = "/video_frames/" + Path(d["image_path"]).name
            results.append(d)
        return results

    def get_alerts(self, include_suppressed: bool = False, severity: Optional[str] = None) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if not include_suppressed:
            clauses.append("status != 'SUPPRESSED'")
        if severity:
            clauses.append("severity = ?")
            params.append(severity.upper())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.conn.execute(f"SELECT * FROM alerts {where} ORDER BY timestamp ASC", params).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["frame_ids"] = json.loads(d.pop("frame_ids_json"))
            d["telemetry_snapshot"] = json.loads(d.pop("telemetry_snapshot_json")) if d["telemetry_snapshot_json"] else None
            d["verification_steps"] = json.loads(d.pop("verification_steps_json"))
            out.append(d)
        return out

    @staticmethod
    def _fts_query_from_natural(q: str) -> Optional[str]:
        tokens = [t for t in re.findall(r"[a-z0-9]+", q.lower()) if t not in STOP_WORDS]
        if not tokens:
            return None
        return " OR ".join(f"{t}*" for t in tokens)

    def query_events(
        self,
        q: Optional[str] = None,
        object_type: Optional[str] = None,
        zone: Optional[str] = None,
        severity: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
    ) -> list[dict[str, Any]]:
        """Query indexed frames by natural text (FTS5), object_type, zone, severity, or time range."""
        clauses: list[str] = []
        params: list[Any] = []
        joins = ""

        if q:
            fts_expr = self._fts_query_from_natural(q)
            if fts_expr:
                joins += " JOIN frames_fts ON frames_fts.frame_id = f.frame_id"
                clauses.append("frames_fts MATCH ?")
                params.append(fts_expr)

        if object_type:
            clauses.append(
                "EXISTS (SELECT 1 FROM observations o WHERE o.frame_id = f.frame_id AND LOWER(o.object_type) = ?)"
            )
            params.append(object_type.lower())

        if zone:
            clauses.append("f.zone = ?")
            params.append(zone)

        if start_time:
            clauses.append("f.timestamp >= ?")
            params.append(start_time.isoformat())

        if end_time:
            clauses.append("f.timestamp <= ?")
            params.append(end_time.isoformat())

        if severity:
            clauses.append(
                "EXISTS (SELECT 1 FROM alerts a, json_each(a.frame_ids_json) je "
                "WHERE a.severity = ? AND a.status != 'SUPPRESSED' AND je.value = f.frame_id)"
            )
            params.append(severity.upper())

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT f.* FROM frames f {joins} {where} ORDER BY f.timestamp ASC"
        rows = self.conn.execute(sql, params).fetchall()
        results: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            obs = self.conn.execute("SELECT * FROM observations WHERE frame_id = ?", (r["frame_id"],)).fetchall()
            d["objects"] = [dict(o) for o in obs]
            if d.get("image_path"):
                d["image_url"] = "/video_frames/" + Path(d["image_path"]).name
            results.append(d)
        return results
