# Compliance Tracker

Statuses: `not started` | `done` | `verified` (counts only when visible proof exists in the live app, report, or test output).

| # | Requirement | Status | Visible Proof (Live App / Report / Video / Test) |
|---|---|---|---|
| 1 | **Feature spec** (Phase 0: value to property owner + 2–3 key requirements) | done | `FEATURE_SPEC.md` in repo; summarized in Report & Phase 0 sign-off. |
| 2 | **Architecture diagram** (pipeline, storage, alerting + AI sanity check & logged changes) | done | Mermaid diagram + sanity-check log in `PLAN.md` & `DECISIONS.md` (to be updated after implementation). |
| 3 | **Prototype: text frames + simulated telemetry + rules** | not started | Phase 1: `pytest` output + live `/api/events` & Replay/Try-it on deployed URL. |
| 4 | **Prototype: real video analysis** | not started | Phase 3: Cached VLM observations on licensed clip visible in Replay on live URL. |
| 5 | **Entity memory & site state** | not started | Phase 2: `"2nd entry today"` / `"possibly the same"` visible in UI & ablation script output. |
| 6 | **Verification step ("second look")** | not started | Phase 2/3: Evidence drawer shows drone command + follow-up frame (`simulated` tag on text). |
| 7 | **At least one AI-generated component** (record component, prompt, human edits) | not started | `AI_USAGE.md` logs component, exact prompt, and edits made. |
| 8 | **Log wording** (`"Blue Ford F150 spotted at garage, 12:00."`) | not started | Phase 1: `pytest` test & log viewer in dashboard. |
| 9 | **Alert wording** (`"Person loitering at main gate, 00:01."`) | not started | Phase 1: `pytest` test & Alert panel in dashboard. |
| 10 | **Index** (SQLite FTS5 queryable by time & object, e.g. `"show all truck events"`) | not started | Phase 1/4: Search bar on live dashboard + `pytest` query tests. |
| 11 | **Tests** (`"truck logged correctly"`, `"alert raised at midnight"`, changed inputs, emergencies, Try-it parsers) | not started | Phase 1–5: Re-runnable `pytest` suite output. |
| 12 | **Dashboard** (Replay + 2D map, Alert evidence, Search, Ask, Try-it, Eval table, 1-sentence summary in <10s) | not started | Phase 4: Live URL walkthrough & screenshots. |
| 13 | **Follow-up Q&A** (typed DB queries, frame citations, `"What objects were in the video?"`) | not started | Phase 4: Ask tab on live dashboard + `pytest` Q&A tests. |
| 14 | **Evaluation** (~15 pre-approved scenarios, held-out set, baseline/+memory/+verification, 20-frame VLM comparison) | not started | Phase 2/3/5: Evaluation script output + Dashboard Evaluation tab + Report table. |
| 15 | **Deployed live link** (single Docker container on Render, public, no login, smoke-tested) | not started | Phase 1 (skeleton) & Phase 5 (final): Live URL + `scripts/smoke_test.py` output. |
| 16 | **Scale section** (design only, cost/drone-hour from measured calls/frame) | not started | Phase 5: `README.md` Scale section. |
| 17 | **Report outline** (approach, assumptions, tool choices, tests, results, AI usage, next steps, new tools) | not started | Phase 5: `REPORT_OUTLINE.md` ready for prose & Google Doc/PDF export. |
| 18 | **Video shot list** (5–8 min, 80% demo / 20% process, timings, no verbatim script) | not started | Phase 5: `VIDEO_SHOT_LIST.md`. |
| 19 | **Integrity** (original work; source & license recorded for every clip, dataset, library) | not started | Phase 3/5: `LICENSES.md` / `README.md` attribution table. |
