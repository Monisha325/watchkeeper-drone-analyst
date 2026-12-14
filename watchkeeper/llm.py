"""Model adapter with Gemini Flash-Lite primary, Groq Qwen Vision fallback, and SHA256 disk caching."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Optional

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from watchkeeper.schemas import DetectedObject, Observation, SourceType
from watchkeeper.text_parser import extract_stated_duration_seconds, parse_text_frame

load_dotenv()

DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"

VISION_PROMPT_VERSION = "vision-v2"
TEXT_PROMPT_VERSION = "try-text-v2"
SUMMARY_PROMPT_VERSION = "summary-v1"

VISION_SYSTEM_PROMPT = (
    "You are Watchkeeper's drone perception module. The drone may be circling/orbiting a property (moving camera). "
    "Do NOT treat camera movement as vehicle movement: parked cars in driveways, yards, or along the street are 'stationary'. "
    "Only use 'moving' if a vehicle or person is clearly traveling on its own. "
    "Do NOT assume a fixed overhead camera: assign zone_cue based on where the detected object actually is in view. "
    "Inspect the image and return STRICT JSON ONLY (no markdown fences, no prose) matching this schema:\n"
    "{\n"
    '  "objects": [\n'
    "    {\n"
    '      "object_type": "car | truck | van | person | motorcycle | smoke | fire | package | unknown",\n'
    '      "color": "string or null",\n'
    '      "make_model": "string or null",\n'
    '      "activity": "stationary | moving | entering | lingering | rising | spotted",\n'
    '      "zone_cue": "main_gate | driveway | garage | courtyard | perimeter | restricted_zone | road | null",\n'
    '      "confidence": 0.0 to 1.0,\n'
    '      "bbox": [x1, y1, x2, y2] normalized 0..1 or null\n'
    "    }\n"
    "  ]\n"
    "}\n"
    "List up to 5 prominent security-relevant objects clearly visible. Do NOT invent people or vehicles. "
    'If none are clearly visible, return {"objects": []}.'
)

TRY_TEXT_PROMPT = (
    "Extract security detections from the user's sighting text as STRICT JSON ONLY matching:\n"
    '{"objects": [{"object_type": "person|car|truck|van|smoke|fire|package|unknown", '
    '"color": "string or null", "make_model": "string or null", '
    '"activity": "spotted|lingering|stationary|entering|moving|rising", '
    '"zone_cue": "main_gate|driveway|garage|courtyard|perimeter|restricted_zone|null", '
    '"confidence": 0.0..1.0, "plate": "string or null"}]}.\n'
    "Zone mapping rules: map any gate (main gate, front gate, side gate, back gate, rear gate) to 'main_gate'; "
    "map driveway or driveway entrance to 'driveway'; only use 'perimeter' when fence, perimeter, or boundary is mentioned. "
    "Activity rules: map idling, waiting, parked, or stopped to 'stationary'. "
    "If only animals, weather, or unrelated text appear (no person, vehicle, smoke, fire, or package), return {\"objects\": []}. "
    "Do NOT invent a license plate or resident status if not explicitly stated in the text."
)


class VisionPayload(BaseModel):
    objects: list[dict[str, Any]] = Field(default_factory=list)


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def compute_cache_key(
    payload_bytes: bytes,
    provider_model: str,
    prompt_version: str,
    crop_box: Optional[tuple[float, float, float, float]] = None,
) -> str:
    crop_str = ",".join(f"{c:.3f}" for c in crop_box) if crop_box else "full"
    h = hashlib.sha256()
    h.update(payload_bytes)
    h.update(f"|{crop_str}|{prompt_version}|{provider_model}".encode("utf-8"))
    return h.hexdigest()


class ModelAdapter:
    """
    Calls Gemini Flash-Lite (primary) or Groq Qwen Vision (fallback), handles 429/timeouts/invalid JSON,
    and caches every successful response on disk so demos run with zero API quota.
    """

    def __init__(
        self,
        cache_dir: Path = DEFAULT_CACHE_DIR,
        primary_model: str = "gemini-3.5-flash-lite",
        fallback_model: str = "qwen/qwen3.8-27b",
        timeout_s: float = 30.0,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.primary_model = primary_model
        self.fallback_model = fallback_model
        self.timeout_s = timeout_s

    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _read_cache(self, key: str) -> Optional[dict[str, Any]]:
        p = self._cache_path(key)
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
        return None

    def _write_cache(self, key: str, data: dict[str, Any]) -> None:
        self._cache_path(key).write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _call_gemini(
        self,
        prompt: str,
        image_bytes: Optional[bytes] = None,
        mime_type: str = "image/jpeg",
        model: Optional[str] = None,
        max_attempts: int = 3,
        timeout_s: Optional[float] = None,
    ) -> tuple[str, float]:
        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY not set")
        model_id = model or self.primary_model
        parts: list[dict[str, Any]] = [{"text": prompt}]
        if image_bytes is not None:
            parts.append(
                {
                    "inline_data": {
                        "mime_type": mime_type,
                        "data": base64.b64encode(image_bytes).decode("ascii"),
                    }
                }
            )
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent"
        body = {
            "contents": [{"parts": parts}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "temperature": 0.1,
            },
        }
        t0 = time.perf_counter()
        last_err: Optional[Exception] = None
        for attempt in range(max_attempts):
            try:
                r = httpx.post(url, params={"key": api_key}, json=body, timeout=timeout_s or self.timeout_s)
                if r.status_code == 429:
                    wait_s = min(12.0, 2.0 * (attempt + 1))
                    time.sleep(wait_s)
                    last_err = RuntimeError(f"Gemini 429 rate limited: {r.text[:200]}")
                    continue
                r.raise_for_status()
                latency_ms = (time.perf_counter() - t0) * 1000.0
                cand = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                return cand, latency_ms
            except httpx.ConnectError as exc:
                # Fail fast when offline/sandboxed rather than sleeping across retries
                raise RuntimeError(f"Gemini connection failed: {exc}") from exc
            except Exception as exc:
                last_err = exc
                if attempt + 1 < max_attempts:
                    time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"Gemini call failed: {last_err}")

    def _call_groq(
        self,
        prompt: str,
        image_bytes: Optional[bytes] = None,
        mime_type: str = "image/jpeg",
        model: Optional[str] = None,
    ) -> tuple[str, float]:
        api_key = os.environ.get("GROQ_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GROQ_API_KEY not set")
        model_id = model or self.fallback_model
        content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
        if image_bytes is not None:
            b64 = base64.b64encode(image_bytes).decode("ascii")
            content.append({"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}})

        body = {
            "model": model_id,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
        }
        t0 = time.perf_counter()
        last_err: Optional[Exception] = None
        for attempt in range(3):
            try:
                r = httpx.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json=body,
                    timeout=self.timeout_s,
                )
                if r.status_code == 429:
                    retry_after = float(r.headers.get("Retry-After", 4.0))
                    time.sleep(min(20.0, retry_after))
                    last_err = RuntimeError(f"Groq 429 rate limited: {r.text[:200]}")
                    continue
                r.raise_for_status()
                latency_ms = (time.perf_counter() - t0) * 1000.0
                text = r.json()["choices"][0]["message"]["content"]
                return text, latency_ms
            except Exception as exc:
                last_err = exc
                if attempt < 2:
                    time.sleep(2.0 * (attempt + 1))
        raise RuntimeError(f"Groq call failed: {last_err}")

    def _parse_objects(self, raw_json: str) -> list[DetectedObject]:
        parsed = VisionPayload.model_validate_json(_strip_json_fences(raw_json))
        objs: list[DetectedObject] = []
        for item in parsed.objects:
            attrs: dict[str, Any] = {}
            if item.get("plate"):
                attrs["plate"] = str(item["plate"]).upper()
            bbox = item.get("bbox")
            if not (isinstance(bbox, list) and len(bbox) == 4):
                bbox = None
            conf = float(item.get("confidence", 0.85))
            conf = max(0.0, min(1.0, conf))
            raw_act = str(item.get("activity", "spotted")).lower().strip()
            if raw_act in {"idling", "idle", "waiting", "parked", "stopped"}:
                raw_act = "stationary"
            objs.append(
                DetectedObject(
                    object_type=str(item.get("object_type", "unknown")).lower(),
                    color=item.get("color").lower() if isinstance(item.get("color"), str) else None,
                    make_model=item.get("make_model") if isinstance(item.get("make_model"), str) else None,
                    activity=raw_act,
                    zone_cue=item.get("zone_cue") if isinstance(item.get("zone_cue"), str) else None,
                    confidence=conf,
                    bbox=[float(v) for v in bbox] if bbox else None,
                    attributes=attrs,
                )
            )
        return objs

    def analyze_image(
        self,
        image_bytes: bytes,
        frame_id: str,
        timestamp: Any,
        image_path: Optional[str] = None,
        crop_box: Optional[tuple[float, float, float, float]] = None,
        provider_override: Optional[str] = None,
        allow_fallback: bool = True,
    ) -> tuple[Observation, dict[str, Any]]:
        """
        Describe an image frame using primary (Gemini) or fallback (Groq) with disk caching.
        Returns (Observation, metrics_dict).
        """
        providers = (
            [provider_override]
            if provider_override
            else ([self.primary_model, self.fallback_model] if allow_fallback else [self.primary_model])
        )
        errors: list[str] = []
        calls_made = 0

        for prov in providers:
            key = compute_cache_key(image_bytes, prov, VISION_PROMPT_VERSION, crop_box=crop_box)
            cached = self._read_cache(key)
            if cached is not None:
                objs = [DetectedObject.model_validate(o) for o in cached["objects"]]
                obs = Observation(
                    frame_id=frame_id,
                    timestamp=timestamp,
                    source_type=SourceType.VIDEO,
                    image_path=image_path,
                    objects=objs,
                    parser_used=prov,
                    prompt_version=VISION_PROMPT_VERSION,
                    raw_model_output=cached.get("raw_text"),
                )
                return obs, {"cache_hit": True, "provider": prov, "latency_ms": 0.0, "calls": 0, "valid_json": True}

            try:
                calls_made += 1
                if prov.startswith("gemini"):
                    raw_text, latency_ms = self._call_gemini(VISION_SYSTEM_PROMPT, image_bytes=image_bytes, model=prov)
                else:
                    raw_text, latency_ms = self._call_groq(VISION_SYSTEM_PROMPT, image_bytes=image_bytes, model=prov)
                objs = self._parse_objects(raw_text)
                self._write_cache(
                    key,
                    {
                        "provider": prov,
                        "prompt_version": VISION_PROMPT_VERSION,
                        "crop_box": list(crop_box) if crop_box else None,
                        "latency_ms": round(latency_ms, 1),
                        "raw_text": raw_text,
                        "objects": [o.model_dump(mode="json") for o in objs],
                    },
                )
                obs = Observation(
                    frame_id=frame_id,
                    timestamp=timestamp,
                    source_type=SourceType.VIDEO,
                    image_path=image_path,
                    objects=objs,
                    parser_used=prov,
                    prompt_version=VISION_PROMPT_VERSION,
                    raw_model_output=raw_text,
                )
                return obs, {"cache_hit": False, "provider": prov, "latency_ms": round(latency_ms, 1), "calls": calls_made, "valid_json": True}
            except Exception as exc:
                errors.append(f"{prov}: {exc}")

        raise RuntimeError("All vision providers failed: " + " | ".join(errors))

    def parse_try_text(self, frame_id: str, timestamp: Any, text: str) -> Observation:
        """
        Parse free-text Try-it input using Gemini Flash-Lite, falling back cleanly
        to the deterministic keyword parser when offline or out of quota.
        """
        stated_dur = extract_stated_duration_seconds(text)
        prompt = f"{TRY_TEXT_PROMPT}\n\nSighting text: {text}"
        key = compute_cache_key(text.encode("utf-8"), self.primary_model, TEXT_PROMPT_VERSION)
        cached = self._read_cache(key)
        if cached is not None:
            objs = [DetectedObject.model_validate(o) for o in cached["objects"]]
            return Observation(
                frame_id=frame_id,
                timestamp=timestamp,
                source_type=SourceType.TEXT,
                raw_text=text,
                objects=objs,
                parser_used=self.primary_model,
                prompt_version=TEXT_PROMPT_VERSION,
                raw_model_output=cached.get("raw_text"),
                stated_duration_seconds=stated_dur,
            )

        if os.environ.get("GEMINI_API_KEY", "").strip():
            try:
                raw_text, latency_ms = self._call_gemini(prompt, model=self.primary_model, max_attempts=1, timeout_s=12.0)
                objs = self._parse_objects(raw_text)
                self._write_cache(
                    key,
                    {
                        "provider": self.primary_model,
                        "prompt_version": TEXT_PROMPT_VERSION,
                        "latency_ms": round(latency_ms, 1),
                        "raw_text": raw_text,
                        "objects": [o.model_dump(mode="json") for o in objs],
                    },
                )
                return Observation(
                    frame_id=frame_id,
                    timestamp=timestamp,
                    source_type=SourceType.TEXT,
                    raw_text=text,
                    objects=objs,
                    parser_used=self.primary_model,
                    prompt_version=TEXT_PROMPT_VERSION,
                    raw_model_output=raw_text,
                    stated_duration_seconds=stated_dur,
                )
            except Exception:
                pass

        return parse_text_frame(
            frame_id=frame_id,
            timestamp=timestamp,
            text=text,
            source_type=SourceType.TEXT,
            parser_used="keyword_fallback",
        )

    def summarize_patrol(self, log_lines: list[str], alert_summaries: list[str]) -> tuple[str, str]:
        """Generate and cache a one-sentence plain-English AI summary of the patrol."""
        payload = json.dumps({"logs": log_lines, "alerts": alert_summaries}, sort_keys=True)
        key = compute_cache_key(payload.encode("utf-8"), self.primary_model, SUMMARY_PROMPT_VERSION)
        cached = self._read_cache(key)
        if cached and cached.get("summary"):
            return str(cached["summary"]), str(cached.get("provider", self.primary_model))

        prompt = (
            "Write ONE concise plain-English sentence summarizing this daytime/patrol drone inspection for a property owner. "
            "Mention what was actually seen (e.g., parked vehicles, empty yard) and whether any alerts fired. "
            "Do NOT say the word 'frames', do NOT invent people or night events, and return JSON {\"summary\": \"...\"}.\n\n"
            f"Sightings:\n- " + "\n- ".join(log_lines or ["None"]) + "\nAlerts:\n- " + "\n- ".join(alert_summaries or ["None"])
        )
        if os.environ.get("GEMINI_API_KEY", "").strip():
            try:
                raw_text, latency_ms = self._call_gemini(prompt, model=self.primary_model, max_attempts=2, timeout_s=12.0)
                data = json.loads(_strip_json_fences(raw_text))
                summary = str(data.get("summary", "")).strip()
                if summary:
                    self._write_cache(
                        key,
                        {
                            "provider": self.primary_model,
                            "prompt_version": SUMMARY_PROMPT_VERSION,
                            "latency_ms": round(latency_ms, 1),
                            "summary": summary,
                        },
                    )
                    return summary, self.primary_model
            except Exception:
                pass

        # Deterministic offline fallback
        if not alert_summaries:
            return "Daytime aerial patrol around the property showed routine parked surroundings with no security alerts.", "deterministic_fallback"
        return f"Patrol noted {len(alert_summaries)} alert(s): {'; '.join(alert_summaries)}.", "deterministic_fallback"
