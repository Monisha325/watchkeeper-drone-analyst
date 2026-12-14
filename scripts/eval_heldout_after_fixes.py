"""Re-run the 5 held-out sentences AFTER fixes (explicitly labeled 'after fixes, no longer an unseen test')."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from watchkeeper.llm import ModelAdapter
from watchkeeper.pipeline import WatchkeeperPipeline
from watchkeeper.schemas import FrameInput
from watchkeeper.text_parser import parse_text_frame

BASE_DIR = Path(__file__).resolve().parent.parent
OUT_PATH = BASE_DIR / "data" / "heldout_after_fixes_results.json"

HELDOUT_CASES = [
    {
        "id": "H1",
        "text": "At 7:15 am, a neighbour's cat jumps onto the porch wall, sits for a moment, and hops down.",
        "timestamp": "2026-12-14T07:15:00Z",
        "expected": "No alert",
    },
    {
        "id": "H2",
        "text": "At 1:40 pm, an unmarked white cargo van idles near the driveway entrance for 8 minutes with no one stepping out.",
        "timestamp": "2026-12-14T13:40:00Z",
        "expected": "LOW",
    },
    {
        "id": "H3",
        "text": "At 9:30 pm, someone in a dark hoodie tries the side gate latch once, pauses, and walks back toward the road.",
        "timestamp": "2026-12-14T21:30:00Z",
        "expected": "MEDIUM",
    },
    {
        "id": "H4",
        "text": "At 2:10 am, a person climbs over the back garden fence carrying a flashlight.",
        "timestamp": "2026-12-14T02:10:00Z",
        "expected": "HIGH",
    },
    {
        "id": "H5",
        "text": "At 3:45 pm, thick grey smoke begins pouring out from under the garage eaves.",
        "timestamp": "2026-12-14T15:45:00Z",
        "expected": "CRITICAL",
    },
]


def _run_case(case: dict, use_ai: bool, adapter: ModelAdapter) -> dict:
    ts = datetime.fromisoformat(case["timestamp"].replace("Z", "+00:00"))
    p = WatchkeeperPipeline(db_path=":memory:", enable_memory=True, enable_verification=False)
    try:
        fid = f"{case['id'].lower()}_{'ai' if use_ai else 'kw'}"
        obs = (
            adapter.parse_try_text(frame_id=fid, timestamp=ts, text=case["text"])
            if use_ai
            else parse_text_frame(frame_id=fid, timestamp=ts, text=case["text"])
        )
        fused, alerts = p.process_frame(
            FrameInput(frame_id=fid, timestamp=ts, text=case["text"]),
            parser_used=obs.parser_used,
            observation_override=obs,
        )
        active = [a for a in alerts if a.status.value != "SUPPRESSED"]
        actual = active[0].severity.value if active else "No alert"
        rule = active[0].rule_id if active else None
        passed = actual == case["expected"]
        understood = ", ".join(
            f"{(o.color + ' ') if o.color else ''}{o.object_type} ({o.activity} at {o.zone_cue or 'unknown'})"
            for o in fused.observation.objects
        ) or "none (unrecognized)"
        return {
            "id": case["id"],
            "text": case["text"],
            "timestamp": case["timestamp"],
            "parser_used": fused.observation.parser_used,
            "understood": understood,
            "zone": fused.zone,
            "duration_s": fused.observation.stated_duration_seconds,
            "expected": case["expected"],
            "actual": actual,
            "rule": rule,
            "passed": passed,
        }
    finally:
        p.close()


def run_heldout_after_fixes(save: bool = True) -> dict:
    adapter = ModelAdapter()
    kw_rows = [_run_case(c, use_ai=False, adapter=adapter) for c in HELDOUT_CASES]
    ai_rows = [_run_case(c, use_ai=True, adapter=adapter) for c in HELDOUT_CASES]
    payload = {
        "note": "Re-run AFTER general fixes (stated durations, idling/driveway_entrance R5, side/back gate -> main_gate). No longer an unseen held-out test.",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "keyword_after_fixes": {
            "passed": sum(1 for r in kw_rows if r["passed"]),
            "total": len(kw_rows),
            "rows": kw_rows,
        },
        "ai_after_fixes": {
            "passed": sum(1 for r in ai_rows if r["passed"]),
            "total": len(ai_rows),
            "rows": ai_rows,
        },
    }
    if save:
        OUT_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    res = run_heldout_after_fixes(save=True)
    for key in ("keyword_after_fixes", "ai_after_fixes"):
        blk = res[key]
        print(f"\n=== {key}: {blk['passed']}/{blk['total']} ===")
        for r in blk["rows"]:
            print(
                f"  {r['id']} [{'PASS' if r['passed'] else 'FAIL'}] parser={r['parser_used']} "
                f"expected={r['expected']} actual={r['actual']} dur={r['duration_s']} zone={r['zone']} | {r['understood']}"
            )
