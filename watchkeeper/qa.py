"""Grounded Q&A module: Gemini answers ONLY via typed WatchkeeperDB query functions, with labelled keyword fallback."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from typing import Any, Callable, Optional

import httpx

from watchkeeper.db import WatchkeeperDB
from watchkeeper.llm import _strip_json_fences

PRIMARY_ASK_MODEL = "gemini-3.5-flash-lite"

FUNCTION_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "search_sightings",
        "description": "Search recorded patrol frames and sightings in SQLite by natural query, object type, zone, alert severity, or ISO time window.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query": {"type": "STRING", "description": "Natural-language keyword query (e.g. 'truck', 'main gate', 'F150')."},
                "object_type": {"type": "STRING", "description": "Filter by normalized object type: person, car, truck, van, smoke, fire, package."},
                "zone": {"type": "STRING", "description": "Filter by zone ID: main_gate, driveway, garage, courtyard, perimeter, restricted_zone, road."},
                "severity": {"type": "STRING", "description": "Filter by alert severity: LOW, MEDIUM, HIGH, CRITICAL."},
                "start_time_iso": {"type": "STRING", "description": "Optional inclusive ISO-8601 start timestamp."},
                "end_time_iso": {"type": "STRING", "description": "Optional inclusive ISO-8601 end timestamp."},
            },
        },
    },
    {
        "name": "get_patrol_alerts",
        "description": "Retrieve security and drone safety alerts triggered during the patrol.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "include_suppressed": {"type": "BOOLEAN", "description": "Include known-resident or scheduled-delivery suppressed alerts."},
                "severity": {"type": "STRING", "description": "Optional severity filter: LOW, MEDIUM, HIGH, CRITICAL."},
            },
        },
    },
    {
        "name": "get_site_overview",
        "description": "Get overall patrol summary: detected object counts across all frames, frame IDs, site state (who is inside, visit counts), and open alert IDs.",
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        },
    },
    {
        "name": "list_tracked_entities",
        "description": "List vehicles or people tracked across sightings by entity memory, including visit counts and match confidence.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "entity_type": {"type": "STRING", "description": "Optional object type filter such as 'person', 'truck', or 'car'."},
            },
        },
    },
]


def _parse_iso_opt(val: Optional[str]) -> Optional[datetime]:
    if not val:
        return None
    try:
        return datetime.fromisoformat(str(val).replace("Z", "+00:00"))
    except ValueError:
        return None


def build_typed_db_tools(db: WatchkeeperDB) -> tuple[dict[str, Callable[..., dict[str, Any]]], dict[str, dict[str, Any]]]:
    """Build strictly typed database query callables and a valid-frame lookup table."""
    all_frames = db.get_frames()
    frames_by_id = {f["frame_id"]: f for f in all_frames}

    def search_sightings(
        query: Optional[str] = None,
        object_type: Optional[str] = None,
        zone: Optional[str] = None,
        severity: Optional[str] = None,
        start_time_iso: Optional[str] = None,
        end_time_iso: Optional[str] = None,
    ) -> dict[str, Any]:
        rows = db.query_events(
            q=query,
            object_type=object_type,
            zone=zone,
            severity=severity,
            start_time=_parse_iso_opt(start_time_iso),
            end_time=_parse_iso_opt(end_time_iso),
        )
        items = [
            {
                "frame_id": r["frame_id"],
                "timestamp": r["timestamp"],
                "zone": r["zone"],
                "log_line": r["log_line"],
                "objects": [
                    {
                        "object_type": o.get("object_type"),
                        "color": o.get("color"),
                        "make_model": o.get("make_model"),
                        "activity": o.get("activity"),
                    }
                    for o in r.get("objects", [])
                ],
            }
            for r in rows
        ]
        return {"count": len(items), "events": items}

    def get_patrol_alerts(include_suppressed: bool = False, severity: Optional[str] = None) -> dict[str, Any]:
        alerts = db.get_alerts(include_suppressed=bool(include_suppressed), severity=severity)
        items = [
            {
                "alert_id": a["alert_id"],
                "rule_id": a["rule_id"],
                "severity": a["severity"],
                "status": a["status"],
                "zone": a["zone"],
                "timestamp": a["timestamp"],
                "summary": a["summary"],
                "frame_ids": a.get("frame_ids", []),
                "history_note": a.get("history_note"),
                "suppressed_reason": a.get("suppressed_reason"),
            }
            for a in alerts
        ]
        return {"count": len(items), "alerts": items}

    def get_site_overview() -> dict[str, Any]:
        state = db.get_site_state().model_dump(mode="json")
        counts: dict[str, list[str]] = {}
        frame_briefs = []
        for f in all_frames:
            frame_briefs.append(
                {
                    "frame_id": f["frame_id"],
                    "timestamp": f["timestamp"],
                    "zone": f["zone"],
                    "log_line": f["log_line"],
                }
            )
            for o in f.get("objects", []):
                lbl = " ".join(p for p in [o.get("color"), o.get("make_model") or o.get("object_type")] if p)
                counts.setdefault(lbl, []).append(f["frame_id"])
        return {
            "total_frames": len(all_frames),
            "object_sightings": {k: {"count": len(v), "frame_ids": v} for k, v in counts.items()},
            "site_state": state,
            "frames": frame_briefs,
        }

    def list_tracked_entities(entity_type: Optional[str] = None) -> dict[str, Any]:
        ents = db.get_entities(entity_type=entity_type)
        return {"count": len(ents), "entities": ents}

    tools: dict[str, Callable[..., dict[str, Any]]] = {
        "search_sightings": search_sightings,
        "get_patrol_alerts": get_patrol_alerts,
        "get_site_overview": get_site_overview,
        "list_tracked_entities": list_tracked_entities,
    }
    return tools, frames_by_id


def keyword_ask_fallback(
    question: str,
    db: WatchkeeperDB,
    dataset: str,
    dataset_label: str,
) -> dict[str, Any]:
    """Deterministic SQLite + FTS5 keyword Q&A fallback when Gemini is unavailable or fails."""
    q_low = question.lower()
    frames = db.get_frames()
    if "what objects" in q_low or "objects were" in q_low:
        seen: dict[str, list[str]] = {}
        for f in frames:
            for obj in f.get("objects", []):
                label = " ".join(p for p in [obj.get("color"), obj.get("make_model") or obj.get("object_type")] if p)
                seen.setdefault(label, []).append(f["frame_id"])
        if not seen:
            return {
                "dataset": dataset,
                "dataset_label": dataset_label,
                "parser_used": "keyword_fallback",
                "tools_called": ["keyword_fts5_fallback"],
                "answer": f"[{dataset_label}] No objects were detected in this dataset.",
                "citations": [],
            }
        desc = ", ".join(
            f"{label} ({len(fids)} sighting{'s' if len(fids) > 1 else ''}: {', '.join(fids)})"
            for label, fids in seen.items()
        )
        cits = [
            {"frame_id": f["frame_id"], "timestamp": f["timestamp"], "log_line": f["log_line"]}
            for f in frames
            if f.get("objects")
        ]
        return {
            "dataset": dataset,
            "dataset_label": dataset_label,
            "parser_used": "keyword_fallback",
            "tools_called": ["keyword_fts5_fallback"],
            "answer": f"[{dataset_label}] Observed across {dataset_label.lower()}: {desc}.",
            "citations": cits,
        }

    matches = db.query_events(q=question)
    if not matches:
        return {
            "dataset": dataset,
            "dataset_label": dataset_label,
            "parser_used": "keyword_fallback",
            "tools_called": ["keyword_fts5_fallback"],
            "answer": f"[{dataset_label}] No matching evidence found in {dataset_label.lower()}.",
            "citations": [],
        }
    lines = [f"[{m['frame_id']}] {m['log_line']}" for m in matches[:4]]
    cits = [{"frame_id": m["frame_id"], "timestamp": m["timestamp"], "log_line": m["log_line"]} for m in matches]
    return {
        "dataset": dataset,
        "dataset_label": dataset_label,
        "parser_used": "keyword_fallback",
        "tools_called": ["keyword_fts5_fallback"],
        "answer": f"[{dataset_label}] Found {len(matches)} matching patrol event(s): " + " ".join(lines),
        "citations": cits,
    }


def _default_gemini_post(url: str, params: dict[str, str], body: dict[str, Any], timeout_s: float) -> dict[str, Any]:
    r = httpx.post(url, params=params, json=body, timeout=timeout_s)
    r.raise_for_status()
    return r.json()


def answer_question_with_tools(
    question: str,
    db: WatchkeeperDB,
    dataset: str,
    dataset_label: str,
    model: str = PRIMARY_ASK_MODEL,
    timeout_s: float = 15.0,
    post_fn: Optional[Callable[[str, dict[str, str], dict[str, Any], float], dict[str, Any]]] = None,
) -> dict[str, Any]:
    """
    Ask Gemini to answer by calling ONLY typed WatchkeeperDB query functions.
    Falls back cleanly to keyword_ask_fallback if offline, out of quota, or invalid output.
    """
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key and post_fn is None:
        return keyword_ask_fallback(question, db, dataset, dataset_label)

    tools, frames_by_id = build_typed_db_tools(db)
    poster = post_fn or _default_gemini_post
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    system_text = (
        f"You are Watchkeeper's patrol analyst answering questions ONLY about the selected dataset: '{dataset_label}'. "
        "You MUST call one or more provided database functions to inspect evidence BEFORE answering. "
        "Never answer from memory or guess. Every factual claim must cite exact frame_id values returned by the tools. "
        "If the tools return no supporting evidence, explicitly state that there is no matching evidence in this dataset "
        "and return an empty frame_ids list. "
        'When finished calling tools, respond with STRICT JSON ONLY (no markdown fences): '
        '{"answer": "Concise plain-English answer citing frame IDs", "frame_ids": ["id1", "id2"]}.'
    )

    contents: list[dict[str, Any]] = [
        {"role": "user", "parts": [{"text": f"Dataset: {dataset_label}\nQuestion: {question}"}]}
    ]
    tools_called: list[str] = []
    observed_tool_frame_ids: list[str] = []

    try:
        for _round in range(5):
            body = {
                "systemInstruction": {"parts": [{"text": system_text}]},
                "contents": contents,
                "tools": [{"functionDeclarations": FUNCTION_DECLARATIONS}],
                "generationConfig": {"temperature": 0.1},
            }
            resp_json = poster(url, {"key": api_key or "test-key"}, body, timeout_s)
            cand_content = resp_json["candidates"][0]["content"]
            parts = cand_content.get("parts", [])
            func_calls = [p["functionCall"] for p in parts if "functionCall" in p]

            if func_calls:
                contents.append({"role": "model", "parts": parts})
                response_parts = []
                for fc in func_calls:
                    fname = str(fc.get("name", ""))
                    fargs = fc.get("args") or {}
                    if fname not in tools or not isinstance(fargs, dict):
                        tool_result: dict[str, Any] = {"error": f"Unknown typed function: {fname}"}
                    else:
                        tools_called.append(fname)
                        try:
                            tool_result = tools[fname](**fargs)
                        except TypeError as exc:
                            tool_result = {"error": f"Invalid arguments for {fname}: {exc}"}
                        # Track grounded frame IDs seen in tool responses
                        for ev in tool_result.get("events", []):
                            if ev.get("frame_id") in frames_by_id:
                                observed_tool_frame_ids.append(ev["frame_id"])
                        for al in tool_result.get("alerts", []):
                            for fid in al.get("frame_ids", []):
                                if fid in frames_by_id:
                                    observed_tool_frame_ids.append(fid)
                        for fr in tool_result.get("frames", []):
                            if fr.get("frame_id") in frames_by_id:
                                observed_tool_frame_ids.append(fr["frame_id"])
                    response_parts.append({"functionResponse": {"name": fname, "response": tool_result}})
                contents.append({"role": "user", "parts": response_parts})
                continue

            # Final model response
            text_out = "".join(str(p.get("text", "")) for p in parts).strip()
            if not tools_called or not text_out:
                raise RuntimeError("Gemini did not call any typed database function before answering.")

            parsed = json.loads(_strip_json_fences(text_out))
            raw_answer = str(parsed.get("answer", "")).strip()
            raw_fids = parsed.get("frame_ids") or []
            if not raw_answer:
                raise RuntimeError("Empty answer from Gemini.")

            # Ground citations strictly to real DB frame IDs
            grounded_fids: list[str] = []
            for fid in raw_fids:
                s = str(fid)
                if s in frames_by_id and s not in grounded_fids:
                    grounded_fids.append(s)

            if not grounded_fids and "no matching evidence" not in raw_answer.lower() and "no evidence" not in raw_answer.lower():
                # Extract any real frame IDs mentioned in answer or tool results
                for fid in observed_tool_frame_ids:
                    if re.search(rf"\b{re.escape(fid)}\b", raw_answer) and fid not in grounded_fids:
                        grounded_fids.append(fid)

            citations = [
                {
                    "frame_id": frames_by_id[fid]["frame_id"],
                    "timestamp": frames_by_id[fid]["timestamp"],
                    "log_line": frames_by_id[fid]["log_line"],
                }
                for fid in grounded_fids
            ]
            answer = raw_answer if raw_answer.startswith(f"[{dataset_label}]") else f"[{dataset_label}] {raw_answer}"
            if citations and not any(re.search(rf"\b{re.escape(c['frame_id'])}\b", answer) for c in citations):
                answer += f" (Frames: {', '.join(c['frame_id'] for c in citations)})"

            return {
                "dataset": dataset,
                "dataset_label": dataset_label,
                "parser_used": model,
                "tools_called": tools_called,
                "answer": answer,
                "citations": citations,
            }
    except Exception:
        return keyword_ask_fallback(question, db, dataset, dataset_label)

    return keyword_ask_fallback(question, db, dataset, dataset_label)
