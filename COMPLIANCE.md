# Compliance Tracker

Statuses: `not started` | `done` | `verified` (counts only when visible proof exists in the live app, report, or test output).

| # | Requirement | Status | Visible Proof (Live App / Report / Video / Test) |
|---|---|---|---|
| 1 | **Feature spec** (Phase 0: value to property owner + 2–3 key requirements) | verified | `FEATURE_SPEC.md` in repo; summarized in `README.md` and `REPORT_OUTLINE.md`. |
| 2 | **Architecture diagram** (pipeline, storage, alerting + AI sanity check & logged changes) | verified | Mermaid diagram + sanity-check log in `PLAN.md`, `README.md`, and `DECISIONS.md` (`D004`, `D009`–`D012`). |
| 3 | **Prototype: text frames + simulated telemetry + rules** | verified | `data/seed.db` (`Simulated patrol day` default): 9 frames, 3 active + 1 suppressed alerts; `47/47` pytest passing + `scripts/smoke_test.py`. |
| 4 | **Prototype: real video analysis** | verified | `property.mp4` (`Pexels #17170558`, 8 daytime frames in `data/video_frames/`), `gemini-3.5-flash-lite` cached in `data/cache/`, served in `Real drone video` (`data/video_seed.db`). Groq benchmark skipped by owner decision. |
| 5 | **Entity memory & site state** | verified | `watchkeeper/memory.py` (`"possibly the same"`, orbiting vehicle continuity), tested in `test_memory_and_verification.py` & `scripts/eval_scenarios.py` (`15/16` vs `12/16` baseline). |
| 6 | **Verification step ("second look")** | verified | Simulated text second look (`scripts/eval_scenarios.py` `16/16`) + real video crop helper (`crop_image_bytes` tested). |
| 7 | **At least one AI-generated component** (record component, prompt, human edits) | verified | `AI_USAGE.md` logs Phases 0–5 generated modules, prompts, and owner-driven fixes. |
| 8 | **Log wording** (`"Blue Ford F150 spotted at garage, 12:00."`) | verified | `test_truck_logged_correctly` passed + present in `Simulated patrol day` & `/api/events?q=show%20all%20truck%20events`. |
| 9 | **Alert wording** (`"Person loitering at main gate, 00:01."`) | verified | `test_r1_just_below_and_at_3min_threshold_behavior` + `/api/alerts` + `scripts/smoke_test.py` passed. |
| 10 | **Index** (SQLite FTS5 queryable by time & object, e.g. `"show all truck events"`) | verified | `test_sqlite_fts5_show_all_truck_events` passed + live `/api/events?q=show%20all%20truck%20events` returns matching truck events on both datasets. |
| 11 | **Tests** (`"truck logged correctly"`, `"alert raised at midnight"`, changed inputs, emergencies, Try-it, Q&A, read-only ticks) | verified | `pytest` (`47` passing tests) + `scripts/smoke_test.py` passing. |
| 12 | **Dashboard** (Replay + 2D map, Alert evidence, Search, Ask, Try-it, Evaluation tab, 1-sentence summary in <10s) | verified | Plain HTML 5-tab dashboard (`static/index.html`, no React by owner decision) + top dataset switch + `/labels-review` (owner-only edit, public read-only). |
| 13 | **Follow-up Q&A** (typed DB query functions, frame citations, dataset switch, rate limit, keyword fallback) | verified | `watchkeeper/qa.py` + `/api/ask`: Gemini typed DB tools + `frame_id` citations + rate limit (`429`) + labelled `keyword_fallback`. |
| 14 | **Evaluation** (S1–S15 ablation, 5-sentence held-out 3 stages, owner-ticked video accuracy) | verified | Live `Evaluation` tab + `/api/evaluation` (`12/16 -> 15/16 -> 16/16`, held-out `3/5 -> 3/5 -> 3 correct, 1 not understood, 1 failed`, owner ticks: `8/8` = `100%`, `2` missed, `0` invented). |
| 15 | **Deployed live link** (single Docker container on Render, public, no login, smoke-tested) | verified | `https://watchkeeper-agent.onrender.com` (`scripts/smoke_test.py` all PASS, `/health` 200 OK). |
| 16 | **Scale section** (design only, estimated cost/drone-hour from measured calls & assumptions) | verified | `README.md` **Scale Design** (estimated `~$0.66/hr` fixed 5s sampling -> estimated `~$0.10–$0.20/hr` with estimated `70%–85%` motion gate, based on measured `data/cache/` calls & estimated token counts). |
| 17 | **Report outline** (approach, assumptions, tool choices, tests, results, AI usage, next steps, new tools) | verified | `REPORT_OUTLINE.md` in repo (headings & verified facts ready for owner's prose/PDF). |
| 18 | **Video shot list** (5–8 min, 80% demo / 20% process, timings, no verbatim script) | verified | `VIDEO_SHOT_LIST.md` in repo (`~6:45` shot list). |
| 19 | **Integrity** (original work; source & license recorded for every clip, dataset, library) | verified | `LICENSES.md` records `property.mp4` (`Pexels #17170558`, Pexels License), archived early motorway clip, and library licenses. |
