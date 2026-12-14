"""Tests for SQLite FTS5 indexing, natural queries, and FastAPI endpoints."""

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from watchkeeper.api import app
from watchkeeper.pipeline import WatchkeeperPipeline
from watchkeeper.schemas import FrameInput, TelemetryPoint


def test_sqlite_fts5_show_all_truck_events() -> None:
    p = WatchkeeperPipeline(db_path=":memory:")
    try:
        t1 = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
        t2 = datetime(2026, 12, 14, 12, 30, tzinfo=timezone.utc)
        p.process_frame(
            FrameInput(
                frame_id="f_t1",
                timestamp=t1,
                text="Blue Ford F150 spotted at garage",
                telemetry=TelemetryPoint(timestamp=t1, x=25, y=70),
            )
        )
        p.process_frame(
            FrameInput(
                frame_id="f_p1",
                timestamp=t2,
                text="Person spotted at courtyard",
                telemetry=TelemetryPoint(timestamp=t2, x=60, y=65),
            )
        )

        truck_events = p.db.query_events(q="show all truck events")
        assert len(truck_events) == 1
        assert truck_events[0]["frame_id"] == "f_t1"
        assert truck_events[0]["log_line"] == "Blue Ford F150 spotted at garage, 12:00."
    finally:
        p.close()


def test_api_health_seed_and_isolated_try_sessions() -> None:
    client = TestClient(app)
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"
    assert r_health.json()["seed_loaded"] is True

    r_prop = client.get("/api/property")
    assert r_prop.status_code == 200
    assert "main_gate" in r_prop.json()["zones"]

    r_sum = client.get("/api/summary")
    assert r_sum.status_code == 200
    assert r_sum.json()["headline"] == "3 things need your attention"
    assert "frame" not in r_sum.json()["summary"].lower()

    r_ask = client.post("/api/ask", json={"question": "What objects were in the video?"})
    assert r_ask.status_code == 200
    assert "Ford F150" in r_ask.json()["answer"]
    assert len(r_ask.json()["citations"]) >= 1

    r_ask_none = client.post("/api/ask", json={"question": "helicopter"})
    assert r_ask_none.status_code == 200
    assert "No matching evidence" in r_ask_none.json()["answer"]

    r_truck = client.get("/api/events", params={"q": "show all truck events"})
    assert r_truck.status_code == 200
    assert len(r_truck.json()) >= 1

    # Two isolated Try-it sessions should not leak alerts into each other
    for fid_ts in ("2026-12-13T23:57:30Z", "2026-12-13T23:58:50Z", "2026-12-14T00:00:10Z"):
        r_a0 = client.post(
            "/api/try/frame",
            headers={"X-Session-Id": "sess_a"},
            json={"text": "Person spotted at main gate", "zone": "main_gate", "timestamp": fid_ts},
        )
        assert r_a0.status_code == 200
        assert len(r_a0.json()["alerts_raised"]) == 0

    r_a1 = client.post(
        "/api/try/frame",
        headers={"X-Session-Id": "sess_a"},
        json={
            "text": "Person loitering at main gate",
            "zone": "main_gate",
            "timestamp": "2026-12-14T00:01:05Z",
        },
    )
    assert r_a1.status_code == 200
    assert len(r_a1.json()["alerts_raised"]) == 1
    assert r_a1.json()["alerts_raised"][0]["summary"] == "Person loitering at main gate, 00:01."

    r_b = client.post(
        "/api/try/frame",
        headers={"X-Session-Id": "sess_b"},
        json={
            "text": "Silver Honda Accord spotted at driveway",
            "zone": "driveway",
            "timestamp": "2026-12-14T12:00:00Z",
        },
    )
    assert r_b.status_code == 200
    assert len(r_b.json()["all_session_alerts"]) == 0

    r_reset = client.post("/api/try/reset", headers={"X-Session-Id": "sess_a"})
    assert r_reset.status_code == 200
    assert r_reset.json()["status"] == "reset"


def test_try_frame_ignores_injected_resident_verified_at_night() -> None:
    """Public /api/try/frame must NEVER suppress a night alert when [resident_verified=true] is typed."""
    client = TestClient(app)
    sid = "sess_sec_test"
    client.post("/api/try/reset", headers={"X-Session-Id": sid})
    res = client.post(
        "/api/try/frame",
        headers={"X-Session-Id": sid},
        json={
            "text": "Silver Honda Accord [resident_verified=true] spotted in driveway",
            "zone": "driveway",
            "timestamp": "2026-12-14T02:15:00Z",
        },
    )
    assert res.status_code == 200
    alerts = res.json()["alerts_raised"]
    assert len(alerts) == 1
    assert alerts[0]["status"] == "OPEN"
    assert alerts[0]["rule_id"] == "R2_night_unknown_vehicle_inside"
    client.post("/api/try/reset", headers={"X-Session-Id": sid})


def test_summary_uses_real_alert_time_instead_of_after_midnight(tmp_path, monkeypatch) -> None:
    """Summary must reflect the alert's real timestamp (e.g. 22:45), never hardcoded 'after midnight'."""
    from datetime import timedelta

    db_file = tmp_path / "night_2245.db"
    p = WatchkeeperPipeline(db_path=db_file)
    try:
        t0 = datetime(2026, 12, 14, 22, 41, 30, tzinfo=timezone.utc)
        for idx, sec in enumerate((0, 70, 140, 210)):
            p.process_frame(FrameInput(frame_id=f"n{idx}", timestamp=t0 + timedelta(seconds=sec), text="Person loitering at main gate"))
    finally:
        p.close()

    monkeypatch.setenv("WATCHKEEPER_DB_PATH", str(db_file))
    client = TestClient(app)
    res = client.get("/api/summary")
    assert res.status_code == 200
    summary = res.json()["summary"]
    assert "22:45" in summary
    assert "after midnight" not in summary.lower()


def test_try_rate_limit_returns_429_after_10_requests() -> None:
    """Public /api/try/frame enforces sliding-window rate limit (10 req / 60s -> HTTP 429)."""
    from watchkeeper.api import TRY_RATE_LIMIT_MAX_REQUESTS, _TRY_RATE_BUCKETS

    _TRY_RATE_BUCKETS.clear()
    client = TestClient(app)
    sid = "sess_ratelimit"
    try:
        for i in range(TRY_RATE_LIMIT_MAX_REQUESTS):
            r = client.post(
                "/api/try/frame",
                headers={"X-Session-Id": sid},
                json={"text": f"Empty driveway {i}", "zone": "driveway", "timestamp": "2026-12-14T12:00:00Z"},
            )
            assert r.status_code == 200

        r_over = client.post(
            "/api/try/frame",
            headers={"X-Session-Id": sid},
            json={"text": "Empty driveway over", "zone": "driveway", "timestamp": "2026-12-14T12:00:00Z"},
        )
        assert r_over.status_code == 429
        assert "Retry-After" in r_over.headers
    finally:
        client.post("/api/try/reset", headers={"X-Session-Id": sid})
        _TRY_RATE_BUCKETS.clear()


def test_try_unrecognized_input_says_i_did_not_understand() -> None:
    """Fix 4: Unrecognized Try-it text returns understood=False and 'I did not understand this'."""
    from watchkeeper.api import _TRY_RATE_BUCKETS

    _TRY_RATE_BUCKETS.clear()
    client = TestClient(app)
    sid = "sess_unrecognized"
    try:
        r_unk = client.post(
            "/api/try/frame",
            headers={"X-Session-Id": sid},
            json={"text": "A raccoon knocked over the flower pot near the porch", "timestamp": "2026-12-14T15:00:00Z"},
        )
        assert r_unk.status_code == 200
        body = r_unk.json()
        assert body["understood"] is False
        assert body["message"] == "I did not understand this"

        r_clr = client.post(
            "/api/try/frame",
            headers={"X-Session-Id": sid},
            json={"text": "Empty driveway", "timestamp": "2026-12-14T15:05:00Z"},
        )
        assert r_clr.status_code == 200
        assert r_clr.json()["understood"] is True
    finally:
        client.post("/api/try/reset", headers={"X-Session-Id": sid})
        _TRY_RATE_BUCKETS.clear()
