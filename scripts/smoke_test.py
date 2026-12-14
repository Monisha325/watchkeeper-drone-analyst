"""Smoke test script against local or live deployed Watchkeeper URL (handles cold starts)."""

from __future__ import annotations

import argparse
import sys
import time

import httpx


def run_smoke_test(base_url: str, timeout_s: float = 90.0) -> None:
    base = base_url.rstrip("/")
    deadline = time.time() + timeout_s
    client = httpx.Client(timeout=20.0)

    # 1. Wait for /health (allows Render free-tier ~60s wake-up)
    last_err = None
    health = None
    while time.time() < deadline:
        try:
            r = client.get(f"{base}/health")
            if r.status_code == 200:
                health = r.json()
                break
        except Exception as exc:
            last_err = exc
        time.sleep(3.0)

    assert health is not None, f"/health failed before timeout: {last_err}"
    assert health.get("status") == "ok" and health.get("seed_loaded") is True, f"Bad health: {health}"
    assert int(health.get("alerts", 0)) >= 1, f"Expected active alerts in default simulated seed: {health}"
    assert health.get("video_loaded") is True and int(health.get("video_frames", 0)) == 8, f"Expected 8 video frames: {health}"
    print(f"[PASS] /health -> {health}")

    # 2. Check /api/summary (default simulated patrol day) and confirm alerts exist
    r_sum = client.get(f"{base}/api/summary")
    assert r_sum.status_code == 200
    sum_sim = r_sum.json()
    assert sum_sim["dataset"] == "simulated" and sum_sim["is_simulated"] is True
    assert sum_sim["active_alerts"] >= 3, f"Expected >= 3 alerts on simulated patrol day: {sum_sim}"
    print(f"[PASS] /api/summary (simulated) -> {sum_sim['headline']} ({sum_sim['active_alerts']} alerts)")

    r_alerts = client.get(f"{base}/api/alerts")
    assert r_alerts.status_code == 200
    alerts = r_alerts.json()
    summaries = [a["summary"] for a in alerts]
    assert "Person loitering at main gate, 00:01." in summaries, f"Missing expected midnight loitering alert: {summaries}"
    print(f"[PASS] /api/alerts (simulated) -> {len(alerts)} active alert(s): {summaries}")

    # 3. Check real drone video dataset (/api/summary?dataset=video, /api/frames?dataset=video, 0 alerts)
    r_vsum = client.get(f"{base}/api/summary", params={"dataset": "video"})
    assert r_vsum.status_code == 200
    vsum = r_vsum.json()
    assert vsum["dataset"] == "video" and vsum["active_alerts"] == 0, f"Unexpected video alerts: {vsum}"
    print(f"[PASS] /api/summary?dataset=video -> {vsum['headline']} | {vsum['summary']}")

    # 4. Check FTS5 search ("show all truck events") on BOTH datasets
    for ds in ("simulated", "video"):
        r_ev = client.get(f"{base}/api/events", params={"dataset": ds, "q": "show all truck events"})
        assert r_ev.status_code == 200
        events = r_ev.json()
        assert len(events) >= 1, f"Expected at least 1 truck event in dataset={ds}"
        assert all(ev.get("dataset") == ds for ev in events), f"Dataset tag mismatch in {ds}"
        print(f"[PASS] /api/events?dataset={ds}&q=show all truck events -> {len(events)} event(s)")

    # 5. Check /api/ask works on BOTH datasets and names which one it is using
    r_ask_sim = client.post(f"{base}/api/ask", json={"question": "What objects were in the patrol?", "dataset": "simulated"})
    assert r_ask_sim.status_code == 200 and "Simulated patrol day" in r_ask_sim.json()["answer"]
    print(f"[PASS] /api/ask (simulated) -> {r_ask_sim.json()['answer']}")

    r_ask_vid = client.post(f"{base}/api/ask", json={"question": "What objects were in the video?", "dataset": "video"})
    assert r_ask_vid.status_code == 200 and "Real drone video" in r_ask_vid.json()["answer"]
    print(f"[PASS] /api/ask (video) -> {r_ask_vid.json()['answer']}")

    # 6. Check /api/video-labels-review & /api/evaluation load cleanly
    r_rev = client.get(f"{base}/api/video-labels-review")
    assert r_rev.status_code == 200 and len(r_rev.json()["items"]) == 8
    print(f"[PASS] /api/video-labels-review -> {len(r_rev.json()['items'])} items, can_edit={r_rev.json()['can_edit']}")

    r_eval = client.get(f"{base}/api/evaluation")
    assert r_eval.status_code == 200
    ev = r_eval.json()
    assert len(ev["scenarios"]["summary"]) == 3 and ev["heldout"]["keyword_unseen"]["passed"] == 3
    print(f"[PASS] /api/evaluation -> scenarios modes={len(ev['scenarios']['summary'])}, heldout after_fixes={ev['heldout']['after_fixes']['keyword_after_fixes']['passed']}/5")

    # 7. Check Try-it isolated session (multi-frame dwell starting 23:57:30 -> 00:01:05) + reset
    sid = "smoke_test_session"
    for ts in ("2026-12-13T23:57:30Z", "2026-12-13T23:58:50Z", "2026-12-14T00:00:10Z"):
        r_step = client.post(
            f"{base}/api/try/frame",
            headers={"X-Session-Id": sid},
            json={"text": "Person spotted at main gate", "zone": "main_gate", "timestamp": ts},
        )
        assert r_step.status_code == 200 and len(r_step.json()["alerts_raised"]) == 0
    r_try2 = client.post(
        f"{base}/api/try/frame",
        headers={"X-Session-Id": sid},
        json={"text": "Person loitering at main gate", "zone": "main_gate", "timestamp": "2026-12-14T00:01:05Z"},
    )
    assert r_try2.status_code == 200
    raised = r_try2.json()["alerts_raised"]
    assert len(raised) == 1 and raised[0]["summary"] == "Person loitering at main gate, 00:01.", f"Unexpected: {raised}"
    print(f"[PASS] /api/try/frame -> {raised[0]['summary']}")

    r_rst = client.post(f"{base}/api/try/reset", headers={"X-Session-Id": sid})
    assert r_rst.status_code == 200 and r_rst.json()["status"] == "reset"
    print(f"[PASS] /api/try/reset -> {r_rst.json()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Smoke test a Watchkeeper deployment.")
    parser.add_argument("--url", default="http://127.0.0.1:8011", help="Base URL of the Watchkeeper server")
    args = parser.parse_args()
    try:
        run_smoke_test(args.url)
    except Exception as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        sys.exit(1)
