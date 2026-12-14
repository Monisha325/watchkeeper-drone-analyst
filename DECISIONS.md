# Architectural & Engineering Decisions

## D001 — Stack & Simplicity (No LangChain / Vector DB / Message Queue)
- **Decision:** Build Watchkeeper with Python 3.11, FastAPI, Pydantic, SQLite (FTS5), PyYAML, and React (Vite + TypeScript), calling Gemini and Groq HTTP/SDK clients directly.
- **Alternatives Considered:** LangChain/LangGraph for orchestration; Qdrant/Chroma vector DB for memory; Celery + Redis for ingestion.
- **Why:** Single-property history fits cleanly in SQLite + FTS5 with exact SQL predicates (time, zone, entity, severity) and zero external service dependencies. Direct typed function calls make alerting 100% deterministic and easy to inspect in a single Docker container on Render Free Tier.
- **What Failed / Trade-offs:** Requires implementing our own lightweight `ModelAdapter` retry/fallback and cache layer (~100 lines), which is simpler and more transparent than debugging framework abstractions.

## D002 — Primary vs. Fallback Vision Model Selection (Pre-Benchmark)
- **Decision:** Configure `gemini-3.5-flash-lite` as primary perception model and `qwen/qwen3.8-27b` on Groq as fallback, subject to empirical 20-frame evaluation in Phase 3.
- **Alternatives Considered:** Groq Qwen as primary; OpenAI/Anthropic paid APIs.
- **Why:** Checking current official docs (2026-12-14) revealed Groq's free tier for `qwen/qwen3.8-27b` enforces an **8,000 TPM** cap (~2,048 tokens per image -> ~3 images/min), whereas Gemini `gemini-3.5-flash-lite` free tier provides **15 RPM / 250,000 TPM / 500 RPD**. Both will be benchmarked identically on 20 hand-labelled frames in Phase 3 before finalizing the production default.
- **What Failed / Trade-offs:** Free-tier quotas on both providers can still exhaust during repeated demos; mitigated by deterministic disk caching keyed on `(frame_hash, crop_box, prompt_version)` and committing the cache.

## D003 — Render Free Tier Ephemeral Disk & Session Isolation
- **Decision:** Commit an immutable `seed.db` and `cache/` inside the Docker image. On startup, load read-only seed data for the main Replay/Search/Ask/Eval views, and isolate each "Try it" visitor session in ephemeral per-session state (in-memory / `/tmp/sessions/<id>.db`) with a reset endpoint.
- **Alternatives Considered:** External managed Postgres (Render free Postgres expires in 30 days and adds network latency); single shared mutable SQLite file.
- **Why:** Render Free Web Services sleep after 15 minutes of inactivity and wipe local filesystem changes on wake/redeploy. Keeping `seed.db` immutable inside the image guarantees zero-setup first load in <10 seconds even after cold start, while isolated sessions prevent concurrent reviewers from overwriting each other.
- **What Failed / Trade-offs:** "Try it" sessions do not persist across container sleep/restart, which is acceptable and expected for an isolated sandbox.

## D004 — Timestamp-Aware Fusion & Crop-Aware Cache Keys (Phase 0 Sanity Check)
- **Decision:** (1) Telemetry fusion sorts/tracks dwell timers by event timestamp and records `telemetry_status` (`synced`, `interpolated`, `missing`) to handle out-of-order and missing telemetry. (2) VLM cache keys include `(frame_hash, crop_box, prompt_version)`.
- **Alternatives Considered:** Processing frames strictly in arrival order; caching only by `(frame_hash, prompt_version)`.
- **Why:** Arrival-order dwell timers break on out-of-order frames (one of our explicit evaluation hard negatives), and un-cropped cache keys would defeat the real video "second look" step by returning the exact same cached low-confidence output.
- **What Failed / Trade-offs:** Slightly more state bookkeeping in the fusion/cache layer, easily covered by unit tests.

## D005 — Continuous-Presence Gap Reset & Exact JSON Frame Matching (Phase 1)
- **Decision:** (1) Reset dwell timers in `RuleEngine` when activity is `entering` or the gap since the previous sighting exceeds `600s`. (2) Query alert-to-frame links in SQLite via `json_each(frame_ids_json)` instead of `LIKE '%id%'`.
- **Alternatives Considered:** Unbounded dwell accumulation across visits; substring `LIKE` matching on JSON arrays.
- **Why:** Caught two real bugs during Phase 1 testing: (a) a returning vehicle seen 3.5 hours later (`11:00` then `14:30`) falsely accumulated `12,600s` dwell and triggered `R5_stationary_vehicle_gate_or_garage` alongside `R3_repeat_unknown_vehicle_same_day`; (b) `LIKE '%f1%'` would collide with `f10` or `f100`.
- **What Failed / Trade-offs:** Initial `test_r3_repeat_unknown_vehicle_same_day` failed (`2 == 1` alerts) before adding the gap reset; fixed and verified with 14/14 passing tests.

## D006 — Review Fixes: No Activity-Based Dwell Wipe & Plate-Verified Resident Suppression (Phase 1)
- **Decision:** (1) Remove `activity == "entering"` from the dwell reset condition in `RuleEngine`; only reset dwell when `gap > 600s` since last sighting in that zone. (2) Require license plate (or explicit `resident_verified`) match in `_match_resident_vehicle` before suppressing alerts; color + make/model matches without a matching plate remain `OPEN` with an explanatory `history_note`.
- **Alternatives Considered:** Resetting dwell on any `"entering"` caption; suppressing resident vehicles on `(color, make_model)` alone.
- **Why:** (1) A noisy `"entering"` caption on a person already lingering at the gate wiped active dwell and hid real loitering. (2) Suppressing by color+model alone silently suppressed an unknown night vehicle sharing the same appearance (e.g., another Silver Honda Accord).
- **What Failed / Trade-offs:** Any hard `> 600s` gap reset can still hide real loitering if frames at a zone arrive >10 min apart without intermediate sightings; mitigated in Phase 3 by sampling at fixed low intervals and keeping dedup heartbeats, and explicitly tested/documented in `test_sparse_frames_gap_over_600s_resets_dwell`.

## D007 — Confirmed Zone Absence Reset, Probable-Resident Severity, & Property-Owner Dashboard (Phase 1 Polish)
- **Decision:** (1) Clear active dwell timers in a zone when a frame in that zone observes zero matching subjects (confirmed absence), and allow `[resident_verified=true]` only when no conflicting plate is present. (2) Classify color+make/model resident matches with missing plates as `probable_resident_severity: MEDIUM` (`OPEN`) rather than silent suppression or full `HIGH` impostor severity; mismatched plates remain `HIGH`. (3) Redesign `static/index.html` with 4 complete tabs (`Overview`, `History`, `Ask`, `Try it`), dynamic `property.yaml`-driven SVG map (`/api/property`), plain-English `/api/summary`, and grounded `/api/ask` Q&A.
- **Alternatives Considered:** Keeping `HIGH` for unplated probable residents; leaving an unfinished `Evaluation` tab with "pending" labels; hardcoding SVG zone coordinates in JS.
- **Why:** Empty-gate intermediate frames failed an absence test because `fuse_frame` left `zone="unknown"` when `objects=[]` and telemetry was missing; fixed in `telemetry.py`. Owner-facing UI removes all rule/frame IDs behind `"Why this alert?"` and uses simulated drone labels with zero unfinished screens.
- **What Failed / Trade-offs:** Initial `test_r1_empty_frame_between_sightings_resets_dwell` failed before fixing `fuse_frame` zone extraction on empty frames; headless mobile screenshot revealed Edge's 500px minimum OS window width and overlapping SVG zone labels, both fixed and visually re-verified.

## D008 — Phase 2 Memory/Verification & Phase 3 Vision Adapter + Licensed Video Cache
- **Decision:** (1) Implement transparent weighted scoring in `watchkeeper/memory.py` (never merging unplated vehicles/generic people silently; marking `"possibly the same"`) and simulated/crop second-look verification in `watchkeeper/verification.py`. (2) Use `Köln West, Ausfahrt A4 Klettenberg, von oben. März 2024.webm` (`CC BY-SA 4.0`, Wikimedia Commons) sampled at 2.5s intervals (22 frames) with simulated telemetry. (3) Benchmark `gemini-3.5-flash-lite` on 20 hand-labelled frames (`data/video_labels.json`) with SHA256 disk caching (`data/cache/`) and fail-fast `keyword_fallback` for `"Try it"`.
- **Alternatives Considered:** Synthetic video generation; retrying DNS failures on interactive `"Try it"` requests.
- **Why:** Real aerial drone footage tests genuine overhead object/color perception (`obj_acc=1.0`, `color_acc=1.0`, `valid_json=1.0`, `3,875.3ms` avg latency), while failing fast on `httpx.ConnectError` prevents 30s+ UI/test stalls when offline or sandboxed.
- **What Failed / Trade-offs:** Initial `ModelAdapter._call_gemini` retried 3x on offline DNS errors, slowing `pytest` to `31.99s`; adding fast-fail on `ConnectError` brought `pytest` back to `2.45s`. Groq `qwen/qwen3.8-27b` comparison awaits `GROQ_API_KEY`.


## D009 — General Fixes After Unseen Held-Out Evaluation (`H2` & Unknown Input)
- **Decision:** After locking the original unseen `3/5` keyword and `3/5` AI held-out records (`data/heldout_results.md`, `data/heldout_ai_results.md`), implemented four general improvements without altering owner-approved S1–S15 rules: (1) stated-duration extraction for typed text (`"for 8 minutes"` -> `480s`), (2) mapping `"idling"` / `"waiting"` / `"parked"` to `stationary` and supporting `driveway` / `"driveway entrance"` in `R5`, (3) mapping `"side gate"` / `"back gate"` to `main_gate` rather than `perimeter`, and (4) explicit `"I did not understand this"` response on unrecognized Try-it inputs.
- **Alternatives Considered:** Overfitting special-case regexes for `H3` (`21:30` outside `22:00–05:00`); silencing failures.
- **Why:** Fixes real general usability weaknesses exposed by held-out testing while preserving honest `4/5` post-fix tracking in `scripts/eval_heldout_after_fixes.py` (`H3` stays a documented rule-scope gap).
- **What Failed / Trade-offs:** Post-fix `4/5` is explicitly labeled **"no longer an unseen test"**.

## D010 — Property Video Replacement (`property.mp4`) & Skipping Groq Comparison
- **Decision:** Replaced the earlier motorway clip (kept only as an archived historical experiment in `data/video_eval_results.json`) with `property.mp4` (*Drone House in the Suburbs*, Pexels `#17170558`), sampled 8 daytime frames with simulated orbiting telemetry, updated `telemetry.py` (`SourceType.VIDEO` trusts visual `zone_cue`) and `memory.py` (orbiting stationary vehicles preserve continuity without inflating `visit_counts_today`), and removed AI-authored `video_labels.json` in favor of owner-ticked `/labels-review`. Skipped the Groq `qwen/qwen3.8-27b` side-by-side benchmark by owner decision.
- **Alternatives Considered:** Synthesizing night/person overlays on daytime footage; keep AI-written video labels; benchmark Groq without a configured key.
- **Why:** An orbiting drone over a suburban house tests realistic property geometry without faking alerts (`0` alerts is truthful for daytime parked street cars), and accuracy metrics must come solely from independent human ground truth.
- **What Failed / Trade-offs:** Early Phase 3 motorway `1.0` scores reflected motorway vehicles rather than residential patrol footage and could not be used to claim property-video accuracy.

## D011 — Dual-Dataset Top Switch & Local-Only Writable Ticks
- **Decision:** Build and serve both `data/seed.db` (`Simulated patrol day`, default, 3 alerts including `"Person loitering at main gate, 00:01."`) and `data/video_seed.db` (`Real drone video`, `property.mp4`, 0 alerts) behind a top-bar switcher across Overview, History (Search), and Ask; enforce read-only public `/labels-review` ticks via loopback + proxy-header + `RENDER` env checks (`HTTP 403` remotely).
- **Alternatives Considered:** Overwriting scripted patrol alerts with the 0-alert video DB; leaving `/labels-review` writable on the public Render host.
- **Why:** Visitors need immediate visibility of Watchkeeper's alert & memory workflow on the landing view AND transparent access to the real drone video without losing owner-verified ticks on ephemeral/public instances.
- **What Failed / Trade-offs:** Requires ticking frames locally on `http://127.0.0.1:8000/labels-review` and committing `data/property_human_ticks.json` before deploying.

## D012 — Plain HTML Dashboard, Gemini Typed-Tool Q&A, & Live Evaluation Tab
- **Decision:** Keep the zero-build single-file HTML/CSS/JS dashboard (`static/index.html`, no React by owner decision), add a 5th `Evaluation` tab backed by `/api/evaluation` (S1–S15 tuned ablation, 3-stage 5-sentence held-out comparison, and ticks-only video accuracy), and upgrade `/api/ask` (`watchkeeper/qa.py`) so Gemini answers ONLY by calling 4 typed `WatchkeeperDB` functions (`search_sightings`, `get_patrol_alerts`, `get_site_overview`, `list_tracked_entities`) under a sliding rate limit (`15 req/60s`), citing grounded `frame_id`s and falling back cleanly to labelled SQLite FTS5 `keyword_fallback`.
- **Alternatives Considered:** Migrating UI to React + Vite; letting Gemini answer from prompt history without tool calls.
- **Why:** Eliminates Node build complexity while satisfying every functional Q&A, citation, isolation, and evaluation requirement with verifiable non-hallucinated database citations.
- **What Failed / Trade-offs:** No React component library; Q&A falls back to keyword FTS5 matching when offline or without `GEMINI_API_KEY`.
