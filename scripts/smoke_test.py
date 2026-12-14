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
    print(f"[PASS] /health -> {health}")

    # 2. Check /api/summary
    r_sum = client.get(f"{base}/api/summary")
    assert r_sum.status_code == 200
    print(f"[PASS] /api/summary -> {r_sum.json()['summary']}")

    # 3. Check FTS5 search ("show all truck events")
    r_ev = client.get(f"{base}/api/events", params={"q": "show all truck events"})
    assert r_ev.status_code == 200
    events = r_ev.json()
    assert len(events) >= 1, "Expected at least 1 truck event"
    print(f"[PASS] /api/events?q=show all truck events -> {len(events)} frame(s)")

    # 4. Check Try-it isolated session (two multi-frame sightings -> midnight alert) + reset
    sid = "smoke_test_session"
    r_try1 = client.post(
        f"{base}/api/try/frame",
        headers={"X-Session-Id": sid},
        json={"text": "Person spotted at main gate", "zone": "main_gate", "timestamp": "2026-12-14T00:00:00Z"},
    )
    assert r_try1.status_code == 200 and len(r_try1.json()["alerts_raised"]) == 0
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
