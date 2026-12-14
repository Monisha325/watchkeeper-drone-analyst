# Compliance Tracker

Statuses: `not started` | `done` | `verified` (counts only when visible proof exists in the live app, report, or test output).

| # | Requirement | Status | Visible Proof (Live App / Report / Video / Test) |
|---|---|---|---|
| 1 | **Feature spec** (Phase 0: value to property owner + 2–3 key requirements) | done | `FEATURE_SPEC.md` in repo; summarized in Report & Phase 0 sign-off. |
| 2 | **Architecture diagram** (pipeline, storage, alerting + AI sanity check & logged changes) | done | Mermaid diagram + sanity-check log in `PLAN.md` & `DECISIONS.md` (to be updated after implementation). |
| 3 | **Prototype: text frames + simulated telemetry + rules** | verified | Phase 1: 21/21 `pytest` tests pass; `scripts/smoke_test.py` passed against local `uvicorn` (`/health`, `/api/summary`, `/api/events`, `/api/try/frame`, `/api/try/reset`). |
| 4 | **Prototype: real video analysis** | verified | Phase 3: 22 sampled frames from `CC BY-SA 4.0` clip in `data/video_frames/`, analyzed by `gemini-3.5-flash-lite` (`obj_acc=1.0`, `color_acc=1.0`, `valid_json=1.0`) and cached in `data/cache/`. |
| 5 | **Entity memory & site state** | verified | Phase 2: `watchkeeper/memory.py` (`"possibly the same"`), tested in `test_memory_and_verification.py` & `scripts/eval_scenarios.py` (15/16 vs 12/16 baseline). |
| 6 | **Verification step ("second look")** | verified | Phase 2/3: Simulated text second look (`scripts/eval_scenarios.py` 16/16) + real video crop second look on `vf_018` (`simulated=False`, `conf=0.98`). |
| 7 | **At least one AI-generated component** (record component, prompt, human edits) | done | `AI_USAGE.md` logs Phase 0–3 components, prompts, and owner reviews. |
| 8 | **Log wording** (`"Blue Ford F150 spotted at garage, 12:00."`) | verified | `test_truck_logged_correctly` passed + returned by `/api/events?q=show%20all%20truck%20events`. |
| 9 | **Alert wording** (`"Person loitering at main gate, 00:01."`) | verified | `test_r1_just_below_and_at_3min_threshold_behavior` & `scripts/smoke_test.py` passed. |
| 10 | **Index** (SQLite FTS5 queryable by time & object, e.g. `"show all truck events"`) | verified | `test_sqlite_fts5_show_all_truck_events` passed + live `/api/events?q=show%20all%20truck%20events` returned 2 truck frames. |
| 11 | **Tests** (`"truck logged correctly"`, `"alert raised at midnight"`, changed inputs, emergencies, Try-it parsers) | verified | Phase 3: `37/37` `pytest` tests passing (R1–R7, memory, verification, LLM cache/fallback, Try-it LLM + keyword fallback, video crop). |
| 12 | **Dashboard** (Replay + 2D map, Alert evidence, Search, Ask, Try-it, Eval table, 1-sentence summary in <10s) | done | Redesigned 4-tab owner dashboard (`Overview`, `History`, `Ask`, `Try it`) in `static/index.html` with `property.yaml`-driven map & `"Why this alert?"` drawer; Eval tab returns in Phase 2 with real results. |
| 13 | **Follow-up Q&A** (typed DB queries, frame citations, `"What objects were in the video?"`) | done | `/api/ask` grounded in `WatchkeeperDB` tested in `test_api_health_seed_and_isolated_try_sessions`; Phase 4 adds LLM tool-calling wrapper. |
| 14 | **Evaluation** (~15 pre-approved scenarios, held-out set, baseline/+memory/+verification, 20-frame VLM comparison) | not started | Phase 2/3/5: Evaluation script output + Dashboard Evaluation tab + Report table. |
| 15 | **Deployed live link** (single Docker container on Render, public, no login, smoke-tested) | not started | `Dockerfile` and `render.yaml` ready in Phase 1; pending GitHub push & Render deploy. |
| 16 | **Scale section** (design only, cost/drone-hour from measured calls/frame) | not started | Phase 5: `README.md` Scale section. |
| 17 | **Report outline** (approach, assumptions, tool choices, tests, results, AI usage, next steps, new tools) | not started | Phase 5: `REPORT_OUTLINE.md` ready for prose & Google Doc/PDF export. |
| 18 | **Video shot list** (5–8 min, 80% demo / 20% process, timings, no verbatim script) | not started | Phase 5: `VIDEO_SHOT_LIST.md`. |
| 19 | **Integrity** (original work; source & license recorded for every clip, dataset, library) | verified | `LICENSES.md` records Wikimedia Commons clip source, author, `CC BY-SA 4.0`, and library licenses. |
