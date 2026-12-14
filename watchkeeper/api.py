"""FastAPI server for Watchkeeper (serves API + static dashboard)."""

from __future__ import annotations

import json
import os
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from watchkeeper import __version__
from watchkeeper.db import WatchkeeperDB
from watchkeeper.llm import ModelAdapter
from watchkeeper.pipeline import WatchkeeperPipeline
from watchkeeper.schemas import FrameInput, TelemetryPoint
from watchkeeper.telemetry import PropertyMap

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SEED_DB = BASE_DIR / "data" / "seed.db"
STATIC_DIR = BASE_DIR / "static"
VIDEO_FRAMES_DIR = BASE_DIR / "data" / "video_frames"

# Public "Try it" rate limiting & session cap to protect API quota and free-tier RAM
TRY_RATE_LIMIT_MAX_REQUESTS = 10
TRY_RATE_LIMIT_WINDOW_SECONDS = 60
MAX_TRY_SESSIONS = 100

app = FastAPI(title="Watchkeeper — Drone Security Analyst Agent", version=__version__)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Isolated in-memory pipelines for Try-it visitor sessions (resets cleanly on restart/reset)
_TRY_SESSIONS: dict[str, WatchkeeperPipeline] = {}
_TRY_RATE_BUCKETS: dict[str, deque[float]] = {}


def _enforce_try_rate_limit(client_key: str) -> None:
    now = time.monotonic()
    bucket = _TRY_RATE_BUCKETS.setdefault(client_key, deque())
    cutoff = now - TRY_RATE_LIMIT_WINDOW_SECONDS
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    if len(bucket) >= TRY_RATE_LIMIT_MAX_REQUESTS:
        retry_after = max(1, int(TRY_RATE_LIMIT_WINDOW_SECONDS - (now - bucket[0])) + 1)
        raise HTTPException(
            status_code=429,
            detail=(
                f"Rate limit exceeded on public Try it: max {TRY_RATE_LIMIT_MAX_REQUESTS} "
                f"requests per {TRY_RATE_LIMIT_WINDOW_SECONDS}s."
            ),
            headers={"Retry-After": str(retry_after)},
        )
    bucket.append(now)


def _get_seed_db() -> WatchkeeperDB:
    db_path = Path(os.environ.get("WATCHKEEPER_DB_PATH", str(DEFAULT_SEED_DB)))
    if not db_path.exists():
        from scripts.build_seed import build_seed_database

        build_seed_database(db_path)
    return WatchkeeperDB(db_path)


def _get_try_session(session_id: str) -> WatchkeeperPipeline:
    if session_id not in _TRY_SESSIONS:
        if len(_TRY_SESSIONS) >= MAX_TRY_SESSIONS:
            oldest_sid = next(iter(_TRY_SESSIONS))
            old_pipe = _TRY_SESSIONS.pop(oldest_sid)
            old_pipe.close()
        _TRY_SESSIONS[session_id] = WatchkeeperPipeline(db_path=":memory:")
    return _TRY_SESSIONS[session_id]


class TryFrameRequest(BaseModel):
    text: str
    timestamp: Optional[datetime] = None
    zone: Optional[str] = None
    duration_seconds: Optional[float] = None
    battery_pct: float = 85.0
    altitude_m: float = 25.0
    geofence_ok: bool = True
    video_link_ok: bool = True


class AskRequest(BaseModel):
    question: str


ZONE_CENTROIDS = {
    "main_gate": (50.0, 10.0),
    "driveway": (50.0, 35.0),
    "garage": (25.0, 70.0),
    "courtyard": (60.0, 65.0),
    "restricted_zone": (80.0, 85.0),
    "perimeter": (5.0, 50.0),
}


@app.get("/health")
def health() -> dict[str, Any]:
    db = _get_seed_db()
    try:
        frames_count = len(db.get_frames())
        alerts_count = len(db.get_alerts())
    finally:
        db.close()
    return {
        "status": "ok",
        "version": __version__,
        "seed_loaded": frames_count > 0,
        "frames": frames_count,
        "alerts": alerts_count,
    }


def _format_alert_hhmm(ts_str: str) -> str:
    try:
        return datetime.fromisoformat(ts_str.replace("Z", "+00:00")).strftime("%H:%M")
    except ValueError:
        return ts_str[11:16] if len(ts_str) >= 16 else ts_str


def _build_plain_summary(alerts: list[dict[str, Any]], suppressed: list[dict[str, Any]], frames: list[dict[str, Any]]) -> tuple[str, str]:
    n = len(alerts)
    if n == 0:
        headline = "All clear — nothing needs your attention"
    elif n == 1:
        headline = "1 thing needs your attention"
    else:
        headline = f"{n} things need your attention"

    if not frames:
        return headline, "No patrol activity has been recorded yet."

    phrases: list[str] = []
    for a in alerts:
        hhmm = _format_alert_hhmm(str(a.get("timestamp", "")))
        clause_map = {
            "R1_night_gate_loitering": f"someone lingered at the main gate at {hhmm}",
            "R2_night_unknown_vehicle_inside": f"an unfamiliar vehicle entered the property at {hhmm}",
            "R3_repeat_unknown_vehicle_same_day": f"an unfamiliar vehicle returned at {hhmm}",
            "R4_person_perimeter_or_restricted": f"someone was spotted in a restricted area at {hhmm}",
            "R5_stationary_vehicle_gate_or_garage": f"a vehicle stayed parked near the gate or garage at {hhmm}",
            "R6_smoke_or_fire": f"possible smoke or fire was spotted at {hhmm}",
            "R7_drone_safety_telemetry": f"the drone flagged a safety telemetry issue at {hhmm}",
        }
        phrase = clause_map.get(a["rule_id"], f"{a['title'].lower()} at {hhmm}")
        if phrase not in phrases:
            phrases.append(phrase)

    if not phrases:
        base = "Routine patrol activity was observed across the property"
    elif len(phrases) == 1:
        base = phrases[0].capitalize()
    elif len(phrases) == 2:
        base = f"{phrases[0].capitalize()} and {phrases[1]}"
    else:
        base = f"{phrases[0].capitalize()}, {', '.join(phrases[1:-1])}, and {phrases[-1]}"

    if suppressed:
        base += ", while known resident or delivery visits were cleared automatically."
    else:
        base += "."
    return headline, base


@app.get("/api/property")
def get_property() -> dict[str, Any]:
    pmap = PropertyMap()
    return {"property": pmap.property_meta, "zones": pmap.zones}


@app.get("/api/summary")
def get_summary() -> dict[str, Any]:
    db = _get_seed_db()
    try:
        frames = db.get_frames()
        alerts = db.get_alerts(include_suppressed=False)
        suppressed = [a for a in db.get_alerts(include_suppressed=True) if a["status"] == "SUPPRESSED"]
        state = db.get_site_state()
        headline, summary = _build_plain_summary(alerts, suppressed, frames)
        return {
            "headline": headline,
            "summary": summary,
            "site_state": state.model_dump(mode="json"),
            "active_alerts": len(alerts),
            "suppressed_alerts": len(suppressed),
        }
    finally:
        db.close()


@app.post("/api/ask")
def ask_question(payload: AskRequest) -> dict[str, Any]:
    q = payload.question.strip()
    if not q:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    db = _get_seed_db()
    try:
        q_low = q.lower()
        frames = db.get_frames()
        if "what objects" in q_low or "objects were" in q_low:
            seen: dict[str, list[str]] = {}
            for f in frames:
                for obj in f.get("objects", []):
                    label = " ".join(p for p in [obj.get("color"), obj.get("make_model") or obj.get("object_type")] if p)
                    seen.setdefault(label, []).append(f["frame_id"])
            if not seen:
                return {"answer": "No objects were detected in the recorded patrol.", "citations": []}
            desc = ", ".join(f"{label} ({len(fids)} sighting{'s' if len(fids) > 1 else ''})" for label, fids in seen.items())
            cits = [{"frame_id": f["frame_id"], "timestamp": f["timestamp"], "log_line": f["log_line"]} for f in frames if f.get("objects")]
            return {"answer": f"Observed across the patrol: {desc}.", "citations": cits}

        matches = db.query_events(q=q)
        if not matches:
            return {"answer": "No matching evidence found in the patrol records.", "citations": []}
        lines = [f"{m['log_line']}" for m in matches[:4]]
        cits = [{"frame_id": m["frame_id"], "timestamp": m["timestamp"], "log_line": m["log_line"]} for m in matches]
        return {
            "answer": f"Found {len(matches)} matching patrol event(s): " + " ".join(lines),
            "citations": cits,
        }
    finally:
        db.close()


@app.get("/api/frames")
def list_frames() -> list[dict[str, Any]]:
    db = _get_seed_db()
    try:
        return db.get_frames()
    finally:
        db.close()


@app.get("/api/alerts")
def list_alerts(
    include_suppressed: bool = Query(default=False),
    severity: Optional[str] = Query(default=None),
) -> list[dict[str, Any]]:
    db = _get_seed_db()
    try:
        return db.get_alerts(include_suppressed=include_suppressed, severity=severity)
    finally:
        db.close()


@app.get("/api/events")
def search_events(
    q: Optional[str] = Query(default=None),
    object_type: Optional[str] = Query(default=None),
    zone: Optional[str] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    start_time: Optional[datetime] = Query(default=None),
    end_time: Optional[datetime] = Query(default=None),
) -> list[dict[str, Any]]:
    db = _get_seed_db()
    try:
        return db.query_events(
            q=q,
            object_type=object_type,
            zone=zone,
            severity=severity,
            start_time=start_time,
            end_time=end_time,
        )
    finally:
        db.close()


@app.post("/api/try/frame")
def try_frame(
    request: Request,
    payload: TryFrameRequest,
    x_session_id: Optional[str] = Header(default=None),
) -> dict[str, Any]:
    client_host = request.client.host if request.client else "unknown"
    _enforce_try_rate_limit(client_host)
    sid = x_session_id or "default"
    pipeline = _get_try_session(sid)
    ts = payload.timestamp or datetime.now(timezone.utc)
    frame_num = len(pipeline.db.get_frames()) + 1
    frame_id = f"try_{frame_num:03d}_{uuid.uuid4().hex[:4]}"

    telemetry: Optional[TelemetryPoint] = None
    if payload.zone and payload.zone in ZONE_CENTROIDS:
        cx, cy = ZONE_CENTROIDS[payload.zone]
        telemetry = TelemetryPoint(
            timestamp=ts,
            x=cx,
            y=cy,
            altitude_m=payload.altitude_m,
            battery_pct=payload.battery_pct,
            geofence_ok=payload.geofence_ok,
            video_link_ok=payload.video_link_ok,
            source="simulated",
        )

    obs = ModelAdapter().parse_try_text(frame_id=frame_id, timestamp=ts, text=payload.text)
    fused, alerts = pipeline.process_frame(
        FrameInput(
            frame_id=frame_id,
            timestamp=ts,
            text=payload.text,
            telemetry=telemetry,
            duration_seconds=payload.duration_seconds,
        ),
        parser_used=obs.parser_used,
        observation_override=obs,
    )
    clear_phrases = ("nothing detected", "empty", "all clear", "no objects", "no one", "false alarm cleared")
    is_explicit_clear = any(p in payload.text.lower() for p in clear_phrases)
    recognized = [o for o in obs.objects if o.object_type != "unknown"]
    understood = bool(recognized) or is_explicit_clear
    message = (
        "I did not understand this"
        if not understood
        else ("No alert raised" if not alerts else f"{len(alerts)} alert(s) raised")
    )
    return {
        "session_id": sid,
        "parser_used": fused.observation.parser_used,
        "understood": understood,
        "message": message,
        "fused_frame": fused.model_dump(mode="json"),
        "alerts_raised": [a.model_dump(mode="json") for a in alerts],
        "all_session_alerts": pipeline.db.get_alerts(include_suppressed=True),
        "site_state": pipeline.db.get_site_state().model_dump(mode="json"),
    }


@app.post("/api/try/reset")
def try_reset(x_session_id: Optional[str] = Header(default=None)) -> dict[str, str]:
    sid = x_session_id or "default"
    old = _TRY_SESSIONS.pop(sid, None)
    if old is not None:
        old.close()
    return {"status": "reset", "session_id": sid}


@app.get("/api/video-labels-review")
def get_video_labels_review() -> dict[str, Any]:
    labels_p = BASE_DIR / "data" / "video_labels.json"
    eval_p = BASE_DIR / "data" / "video_eval_results.json"
    manifest_p = BASE_DIR / "data" / "video_manifest.json"
    labels = json.loads(labels_p.read_text(encoding="utf-8")) if labels_p.exists() else []
    eval_data = json.loads(eval_p.read_text(encoding="utf-8")) if eval_p.exists() else {}
    manifest = json.loads(manifest_p.read_text(encoding="utf-8")) if manifest_p.exists() else []
    manifest_map = {m["frame_id"]: m for m in manifest}
    pred_rows: dict[str, dict[str, Any]] = {}
    for prov in eval_data.get("providers", []):
        for row in prov.get("rows", []):
            pred_rows[row["frame_id"]] = row

    items = []
    for lbl in labels:
        fid = lbl["frame_id"]
        m = manifest_map.get(fid, {})
        pr = pred_rows.get(fid, {})
        items.append(
            {
                "frame_id": fid,
                "image_url": f"/video_frames/{fid}.jpg",
                "video_time_s": m.get("video_time_s"),
                "expected_present": lbl.get("expected_present"),
                "expected_types": lbl.get("expected_types", []),
                "expected_colors": lbl.get("expected_colors", []),
                "notes": lbl.get("notes", ""),
                "pred_types": pr.get("pred_types", []),
                "pred_colors": pr.get("pred_colors", []),
                "obj_ok": pr.get("obj_ok"),
            }
        )
    return {
        "note": "Early experiment on motorway clip (awaiting replacement property clip).",
        "clip": eval_data.get("clip", ""),
        "items": items,
    }


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
if VIDEO_FRAMES_DIR.exists():
    app.mount("/video_frames", StaticFiles(directory=str(VIDEO_FRAMES_DIR)), name="video_frames")


@app.get("/labels-review")
def labels_review_page() -> FileResponse:
    page = STATIC_DIR / "labels_review.html"
    if not page.exists():
        raise HTTPException(status_code=404, detail="Labels review page not found.")
    return FileResponse(str(page))


@app.get("/")
def index() -> FileResponse:
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Dashboard not built yet.")
    return FileResponse(str(index_file))
