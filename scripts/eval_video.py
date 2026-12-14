"""Evaluate vision provider(s) on 20 hand-labelled real drone video frames + real crop second look."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from watchkeeper.llm import ModelAdapter
from watchkeeper.video import crop_image_bytes

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
LABELS_PATH = BASE_DIR / "data" / "video_labels.json"
MANIFEST_PATH = BASE_DIR / "data" / "video_manifest.json"
OUT_REPORT_PATH = BASE_DIR / "data" / "video_eval_results.json"


def _normalize_type(t: str) -> str:
    t = t.lower().strip()
    if t in {"sedan", "suv", "hatchback", "coupe", "vehicle"}:
        return "car"
    if t in {"semi", "semi-truck", "lorry", "pickup"}:
        return "truck"
    return t


def _normalize_color(c: str) -> str:
    c = c.lower().strip()
    if c in {"grey", "dark gray", "light gray"}:
        return "gray"
    if c in {"dark", "charcoal"}:
        return "black"
    return c


def eval_provider(adapter: ModelAdapter, provider: str, labels: list[dict], manifest_map: dict, pace_s: float) -> dict:
    rows = []
    object_hits = 0
    color_hits = 0
    color_total = 0
    total_latency_ms = 0.0
    total_calls = 0
    valid_json_count = 0

    for item in labels:
        fid = item["frame_id"]
        img_path = Path(manifest_map[fid]["image_path"])
        img_bytes = img_path.read_bytes()
        ts = datetime.fromisoformat(manifest_map[fid]["timestamp"])

        obs, metrics = adapter.analyze_image(
            image_bytes=img_bytes,
            frame_id=fid,
            timestamp=ts,
            image_path=str(img_path),
            provider_override=provider,
            allow_fallback=False,
        )
        if not metrics["cache_hit"] and pace_s > 0:
            time.sleep(pace_s)

        pred_types = {_normalize_type(o.object_type) for o in obs.objects}
        pred_colors = {_normalize_color(o.color) for o in obs.objects if o.color}

        if not item["expected_present"]:
            obj_ok = len(obs.objects) == 0
        else:
            exp_types = set(item["expected_types"])
            # Primary expected object type detected
            obj_ok = bool(exp_types & pred_types)

        if obj_ok:
            object_hits += 1

        if item["expected_colors"]:
            color_total += 1
            if set(item["expected_colors"]) & pred_colors:
                color_hits += 1

        total_latency_ms += metrics["latency_ms"]
        total_calls += metrics["calls"]
        if metrics["valid_json"]:
            valid_json_count += 1

        rows.append(
            {
                "frame_id": fid,
                "expected_present": item["expected_present"],
                "expected_types": item["expected_types"],
                "pred_types": sorted(pred_types),
                "pred_colors": sorted(pred_colors),
                "obj_ok": obj_ok,
                "num_objects": len(obs.objects),
                "latency_ms": metrics["latency_ms"],
                "cache_hit": metrics["cache_hit"],
            }
        )

    n = len(labels)
    return {
        "provider": provider,
        "frames_evaluated": n,
        "object_accuracy": round(object_hits / n, 3),
        "color_accuracy": round(color_hits / max(1, color_total), 3),
        "valid_json_rate": round(valid_json_count / n, 3),
        "avg_uncached_latency_ms": round(total_latency_ms / max(1, total_calls), 1) if total_calls else 0.0,
        "total_api_calls": total_calls,
        "calls_per_frame": round(total_calls / n, 2),
        "rows": rows,
    }


def run_video_second_look(adapter: ModelAdapter, manifest_map: dict) -> dict:
    """Real video second look: re-analyze a zoomed crop around the truck on vf_018."""
    fid = "vf_018"
    img_path = Path(manifest_map[fid]["image_path"])
    ts = datetime.fromisoformat(manifest_map[fid]["timestamp"])
    full_obs, full_m = adapter.analyze_image(img_path.read_bytes(), fid, ts, str(img_path), allow_fallback=True)

    # Crop around the center semi-truck region [x1, y1, x2, y2] in vf_018
    crop_box = (0.45, 0.30, 0.62, 0.46)
    crop_bytes = crop_image_bytes(img_path, crop_box)
    crop_obs, crop_m = adapter.analyze_image(
        crop_bytes,
        f"{fid}_crop",
        ts,
        str(img_path),
        crop_box=crop_box,
        allow_fallback=True,
    )
    return {
        "frame_id": fid,
        "crop_box": list(crop_box),
        "simulated": False,
        "full_frame_objects": [o.model_dump(mode="json") for o in full_obs.objects],
        "crop_second_look_objects": [o.model_dump(mode="json") for o in crop_obs.objects],
        "crop_latency_ms": crop_m["latency_ms"],
        "crop_cache_hit": crop_m["cache_hit"],
    }


def main() -> None:
    labels = json.loads(LABELS_PATH.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest_map = {m["frame_id"]: m for m in manifest}
    adapter = ModelAdapter()

    report: dict = {"clip": "Köln West, Ausfahrt A4 Klettenberg, von oben (CC BY-SA 4.0)", "providers": [], "second_look": None}

    if os.environ.get("GEMINI_API_KEY", "").strip():
        gem_res = eval_provider(adapter, "gemini-3.5-flash-lite", labels, manifest_map, pace_s=4.2)
        report["providers"].append(gem_res)
        print(
            f"[gemini-3.5-flash-lite] obj_acc={gem_res['object_accuracy']} color_acc={gem_res['color_accuracy']} "
            f"valid_json={gem_res['valid_json_rate']} avg_latency={gem_res['avg_uncached_latency_ms']}ms "
            f"calls={gem_res['total_api_calls']} ({gem_res['calls_per_frame']}/frame)"
        )
    else:
        print("[SKIP] GEMINI_API_KEY not set")

    if os.environ.get("GROQ_API_KEY", "").strip():
        groq_res = eval_provider(adapter, "qwen/qwen3.8-27b", labels, manifest_map, pace_s=20.0)
        report["providers"].append(groq_res)
        print(
            f"[qwen/qwen3.8-27b] obj_acc={groq_res['object_accuracy']} color_acc={groq_res['color_accuracy']} "
            f"valid_json={groq_res['valid_json_rate']} avg_latency={groq_res['avg_uncached_latency_ms']}ms "
            f"calls={groq_res['total_api_calls']} ({groq_res['calls_per_frame']}/frame)"
        )
    else:
        print("[NOTE] GROQ_API_KEY not set — Groq qwen/qwen3.8-27b comparison pending key.")

    if report["providers"]:
        sl = run_video_second_look(adapter, manifest_map)
        report["second_look"] = sl
        print(f"[Video Second Look on {sl['frame_id']}] crop={sl['crop_box']} -> {len(sl['crop_second_look_objects'])} object(s): {sl['crop_second_look_objects']}")

    OUT_REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved video evaluation report to {OUT_REPORT_PATH}")


if __name__ == "__main__":
    main()
