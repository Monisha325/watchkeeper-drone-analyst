"""FastAPI server for Watchkeeper (serves API + static dashboard)."""

from __future__ import annotations

import ipaddress
import json
import os
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from watchkeeper import __version__
from watchkeeper.db import WatchkeeperDB
from watchkeeper.llm import ModelAdapter
from watchkeeper.pipeline import WatchkeeperPipeline
from watchkeeper.qa import answer_question_with_tools
from watchkeeper.schemas import FrameInput, TelemetryPoint
from watchkeeper.telemetry import PropertyMap

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SEED_DB = BASE_DIR / "data" / "seed.db"
DEFAULT_VIDEO_DB = BASE_DIR / "data" / "video_seed.db"
STATIC_DIR = BASE_DIR / "static"
VIDEO_FRAMES_DIR = BASE_DIR / "data" / "video_frames"

DatasetName = Literal["simulated", "video"]

# Public "Try it" & "Ask" rate limiting & session cap to protect API quota and free-tier RAM
TRY_RATE_LIMIT_MAX_REQUESTS = 10
TRY_RATE_LIMIT_WINDOW_SECONDS = 60
ASK_RATE_LIMIT_MAX_REQUESTS = 15
ASK_RATE_LIMIT_WINDOW_SECONDS = 60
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
_ASK_RATE_BUCKETS: dict[str, deque[float]] = {}


def _enforce_sliding_rate_limit(
    buckets: dict[str, deque[float]],
    client_key: str,
    max_requests: int,
    window_seconds: int,
    scope: str,
) -> None:
    now = time.monotonic()
    bucket = buckets.setdefault(client_key, deque())
    cutoff = now - window_seconds
    while bucket and bucket[0] < cutoff:
        bucket.popleft()
    if len(bucket) >= max_requests:
        retry_after = max(1, int(window_seconds - (now - bucket[0])) + 1)
        raise HTTPException(
            status_code=429,
            detail=(
                f"Rate limit exceeded on public {scope}: max {max_requests} "
                f"requests per {window_seconds}s."
            ),
            headers={"Retry-After": str(retry_after)},
        )
    bucket.append(now)


def _enforce_try_rate_limit(client_key: str) -> None:
    _enforce_sliding_rate_limit(
        _TRY_RATE_BUCKETS, client_key, TRY_RATE_LIMIT_MAX_REQUESTS, TRY_RATE_LIMIT_WINDOW_SECONDS, "Try it"
    )


def _enforce_ask_rate_limit(client_key: str) -> None:
    _enforce_sliding_rate_limit(
        _ASK_RATE_BUCKETS, client_key, ASK_RATE_LIMIT_MAX_REQUESTS, ASK_RATE_LIMIT_WINDOW_SECONDS, "Ask"
    )


def _dataset_label(dataset: DatasetName) -> str:
    return "Real drone video" if dataset == "video" else "Simulated patrol day"


def _get_seed_db(dataset: DatasetName = "simulated") -> WatchkeeperDB:
    if dataset == "video":
        db_path = Path(os.environ.get("WATCHKEEPER_VIDEO_DB_PATH", str(DEFAULT_VIDEO_DB)))
        if not db_path.exists():
            from scripts.build_seed import build_video_database

            build_video_database(db_path)
        return WatchkeeperDB(db_path)

    db_path = Path(os.environ.get("WATCHKEEPER_DB_PATH", str(DEFAULT_SEED_DB)))
    if not db_path.exists():
        from scripts.build_seed import build_simulated_patrol_database

        build_simulated_patrol_database(db_path)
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
    dataset: DatasetName = "simulated"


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
    db = _get_seed_db("simulated")
    vdb = _get_seed_db("video")
    try:
        frames_count = len(db.get_frames())
        alerts_count = len(db.get_alerts())
        video_frames_count = len(vdb.get_frames())
    finally:
        db.close()
        vdb.close()
    return {
        "status": "ok",
        "version": __version__,
        "seed_loaded": frames_count > 0,
        "frames": frames_count,
        "alerts": alerts_count,
        "video_loaded": video_frames_count > 0,
        "video_frames": video_frames_count,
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
def get_summary(dataset: DatasetName = Query(default="simulated")) -> dict[str, Any]:
    db = _get_seed_db(dataset)
    try:
        frames = db.get_frames()
        alerts = db.get_alerts(include_suppressed=False)
        suppressed = [a for a in db.get_alerts(include_suppressed=True) if a["status"] == "SUPPRESSED"]
        state = db.get_site_state()
        headline, fallback_summary = _build_plain_summary(alerts, suppressed, frames)
        ai_summary = db.get_meta("ai_summary")
        return {
            "dataset": dataset,
            "dataset_label": _dataset_label(dataset),
            "is_simulated": dataset == "simulated",
            "headline": headline,
            "summary": ai_summary or fallback_summary,
            "summary_provider": db.get_meta("ai_summary_provider") or "deterministic_fallback",
            "clip_title": db.get_meta("clip_title") or _dataset_label(dataset),
            "site_state": state.model_dump(mode="json"),
            "active_alerts": len(alerts),
            "suppressed_alerts": len(suppressed),
        }
    finally:
        db.close()


@app.post("/api/ask")
def ask_question(request: Request, payload: AskRequest) -> dict[str, Any]:
    client_host = request.client.host if request.client else "unknown"
    _enforce_ask_rate_limit(client_host)
    q = payload.question.strip()
    if not q:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    ds = payload.dataset
    ds_label = _dataset_label(ds)
    db = _get_seed_db(ds)
    try:
        return answer_question_with_tools(
            question=q,
            db=db,
            dataset=ds,
            dataset_label=ds_label,
        )
    finally:
        db.close()


@app.get("/api/frames")
def list_frames(dataset: DatasetName = Query(default="simulated")) -> list[dict[str, Any]]:
    db = _get_seed_db(dataset)
    try:
        return db.get_frames()
    finally:
        db.close()


@app.get("/api/alerts")
def list_alerts(
    dataset: DatasetName = Query(default="simulated"),
    include_suppressed: bool = Query(default=False),
    severity: Optional[str] = Query(default=None),
) -> list[dict[str, Any]]:
    db = _get_seed_db(dataset)
    try:
        return db.get_alerts(include_suppressed=include_suppressed, severity=severity)
    finally:
        db.close()


@app.get("/api/events")
def search_events(
    dataset: DatasetName = Query(default="simulated"),
    q: Optional[str] = Query(default=None),
    object_type: Optional[str] = Query(default=None),
    zone: Optional[str] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    start_time: Optional[datetime] = Query(default=None),
    end_time: Optional[datetime] = Query(default=None),
) -> list[dict[str, Any]]:
    db = _get_seed_db(dataset)
    try:
        rows = db.query_events(
            q=q,
            object_type=object_type,
            zone=zone,
            severity=severity,
            start_time=start_time,
            end_time=end_time,
        )
        for r in rows:
            r["dataset"] = dataset
            r["dataset_label"] = _dataset_label(dataset)
        return rows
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


TICKS_PATH = BASE_DIR / "data" / "property_human_ticks.json"


class FrameTickPayload(BaseModel):
    frame_id: str
    really_there: list[str] = []
    verdict: Optional[str] = None  # "right" | "wrong" | None
    missed_count: int = 0
    invented_count: int = 0


def _load_human_ticks() -> dict[str, dict[str, Any]]:
    if TICKS_PATH.exists():
        return json.loads(TICKS_PATH.read_text(encoding="utf-8"))
    return {}


def _compute_human_metrics(ticks: dict[str, dict[str, Any]], total_frames: int) -> dict[str, Any]:
    rated = [t for t in ticks.values() if t.get("verdict") in {"right", "wrong"}]
    right_count = sum(1 for t in rated if t.get("verdict") == "right")
    missed_total = sum(max(0, int(t.get("missed_count", 0))) for t in ticks.values())
    invented_total = sum(max(0, int(t.get("invented_count", 0))) for t in ticks.values())
    acc = round(right_count / len(rated), 3) if rated else None
    return {
        "total_frames": total_frames,
        "frames_ticked": len(rated),
        "right_count": right_count,
        "accuracy": acc,
        "missed_objects": missed_total,
        "invented_objects": invented_total,
    }


def _is_loopback_host(raw_ip: str) -> bool:
    s = (raw_ip or "").strip().lower()
    if not s:
        return False
    s = s.strip("[]").split("%")[0]
    if s in {"localhost", "testclient", "testserver"}:
        return True
    try:
        addr = ipaddress.ip_address(s)
        if getattr(addr, "ipv4_mapped", None) is not None:
            addr = addr.ipv4_mapped
        return addr.is_loopback
    except ValueError:
        return False


def _forwarding_has_non_loopback(request: Request) -> bool:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        for part in xff.split(","):
            if not _is_loopback_host(part):
                return True
    xri = request.headers.get("x-real-ip")
    if xri and not _is_loopback_host(xri):
        return True
    fwd = request.headers.get("forwarded")
    if fwd:
        # e.g. Forwarded: for=203.0.113.10;proto=https
        found_any = False
        for token in fwd.split(";"):
            t = token.strip()
            if t.lower().startswith("for="):
                found_any = True
                val = t[4:].strip().strip('"')
                if ":" in val and not val.startswith("["):
                    val = val.split(":")[0]
                if not _is_loopback_host(val):
                    return True
        if not found_any:
            return True
    return False


def _is_local_tick_editor(request: Request) -> bool:
    """Allow saving/clearing accuracy ticks only from localhost on the owner's machine (public site is read-only)."""
    if os.environ.get("RENDER") or os.environ.get("WATCHKEEPER_READONLY_TICKS") == "1":
        return False
    if _forwarding_has_non_loopback(request):
        return False
    raw_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").strip().lower()
    if raw_host:
        parsed_host = urlsplit(f"//{raw_host}").hostname or raw_host
        if not _is_loopback_host(parsed_host):
            return False
    client_host = (request.client.host if request.client else "").lower()
    return _is_loopback_host(client_host)


@app.get("/api/video-labels-review")
def get_video_labels_review(request: Request, response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    db = _get_seed_db("video")
    try:
        frames = db.get_frames()
    finally:
        db.close()
    manifest_p = BASE_DIR / "data" / "video_manifest.json"
    manifest = json.loads(manifest_p.read_text(encoding="utf-8")) if manifest_p.exists() else []
    manifest_map = {m["frame_id"]: m for m in manifest}
    ticks = _load_human_ticks()

    items = []
    for f in frames:
        fid = f["frame_id"]
        m = manifest_map.get(fid, {})
        items.append(
            {
                "frame_id": fid,
                "image_url": f.get("image_url") or f"/video_frames/{fid}.jpg",
                "video_time_s": m.get("video_time_s"),
                "zone": f.get("zone"),
                "log_line": f.get("log_line"),
                "parser_used": f.get("parser_used"),
                "telemetry": f.get("telemetry"),
                "ai_objects": f.get("objects", []),
                "human_tick": ticks.get(fid),
            }
        )
    return {
        "clip": "Drone House in the Suburbs (Pexels #17170558 — daytime orbiting clip, simulated telemetry)",
        "can_edit": _is_local_tick_editor(request),
        "items": items,
        "metrics": _compute_human_metrics(ticks, len(items)),
    }


@app.post("/api/video-review/ticks")
def save_video_review_tick(request: Request, payload: FrameTickPayload) -> dict[str, Any]:
    if not _is_local_tick_editor(request):
        raise HTTPException(
            status_code=403,
            detail="Accuracy ticks are read-only on the public site. Edit ticks locally and commit data/property_human_ticks.json.",
        )
    ticks = _load_human_ticks()
    ticks[payload.frame_id] = payload.model_dump()
    TICKS_PATH.parent.mkdir(parents=True, exist_ok=True)
    TICKS_PATH.write_text(json.dumps(ticks, indent=2), encoding="utf-8")
    db = _get_seed_db("video")
    try:
        total = len(db.get_frames())
    finally:
        db.close()
    return {"status": "saved", "metrics": _compute_human_metrics(ticks, total)}


@app.delete("/api/video-review/ticks")
def clear_video_review_ticks(request: Request) -> dict[str, Any]:
    if not _is_local_tick_editor(request):
        raise HTTPException(
            status_code=403,
            detail="Accuracy ticks are read-only on the public site. Edit ticks locally and commit data/property_human_ticks.json.",
        )
    if TICKS_PATH.exists():
        TICKS_PATH.unlink()
    db = _get_seed_db("video")
    try:
        total = len(db.get_frames())
    finally:
        db.close()
    return {"status": "cleared", "metrics": _compute_human_metrics({}, total)}


def _parse_heldout_md_table(path: Path) -> list[dict[str, str]]:
    """Parse markdown table rows from heldout_results.md or heldout_ai_results.md without modifying the files."""
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| **H"):
            continue
        cells = [c.strip().replace("<br>", " • ").replace("**", "").replace("`", "") for c in line.strip().strip("|").split("|")]
        if len(cells) >= 7:
            rows.append(
                {
                    "id": cells[0],
                    "input": cells[1],
                    "understood": cells[2],
                    "expected": cells[3],
                    "actual": cells[4],
                    "result": cells[5],
                    "why": cells[6],
                }
            )
    return rows


@app.get("/api/evaluation")
def get_evaluation() -> dict[str, Any]:
    from scripts.eval_heldout_after_fixes import run_heldout_after_fixes
    from scripts.eval_scenarios import compute_evaluation_report

    scenarios_report = compute_evaluation_report()

    kw_unseen = _parse_heldout_md_table(BASE_DIR / "data" / "heldout_results.md")
    ai_unseen = _parse_heldout_md_table(BASE_DIR / "data" / "heldout_ai_results.md")
    after_fixes_p = BASE_DIR / "data" / "heldout_after_fixes_results.json"
    after_fixes = (
        json.loads(after_fixes_p.read_text(encoding="utf-8"))
        if after_fixes_p.exists()
        else run_heldout_after_fixes(save=False)
    )

    vdb = _get_seed_db("video")
    try:
        total_video_frames = len(vdb.get_frames())
    finally:
        vdb.close()
    ticks = _load_human_ticks()
    video_metrics = _compute_human_metrics(ticks, total_video_frames)

    return {
        "scenarios": {
            "tuned_note": (
                "S1–S15 thresholds and rules were tuned after owner approval of these expected levels "
                "(so this measures system ablation, not unseen generalization). S6 and S12 rely on a scripted simulated second look."
            ),
            **scenarios_report,
        },
        "heldout": {
            "keyword_unseen": {
                "label": "Stage 1: Original keyword parser (unseen, before fixes)",
                "passed": sum(1 for r in kw_unseen if r["result"].upper() == "PASS"),
                "total": len(kw_unseen),
                "rows": kw_unseen,
            },
            "ai_unseen": {
                "label": "Stage 2: Gemini AI parser (unseen, before prompt/rule fixes)",
                "passed": sum(1 for r in ai_unseen if r["result"].upper() == "PASS"),
                "total": len(ai_unseen),
                "rows": ai_unseen,
            },
            "after_fixes": after_fixes,
        },
        "video_accuracy": {
            "clip": "Drone House in the Suburbs (Pexels #17170558 — 8 daytime sampled frames)",
            "provider": "gemini-3.5-flash-lite",
            "groq_benchmark": "Skipped by owner decision (Groq qwen/qwen3.8-27b comparison not run; Groq 8,000 TPM limit documented in DECISIONS.md).",
            "metrics": video_metrics,
        },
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
