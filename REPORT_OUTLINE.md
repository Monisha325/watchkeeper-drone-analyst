# Watchkeeper — Report Outline (Facts Only)

> Headings and verified facts/numbers for the final PDF / Google Doc report. Every metric below comes from scripts and artifacts in this repository.

## 1. Problem & Approach
- Conventional camera scripts alert on isolated frame captions -> false alarms from known vehicles/deliveries + missed multi-visit patterns.
- Watchkeeper architecture: **Perception (LLM / parser) -> Observation schema -> Telemetry Fusion (time sync + zone mapping) -> Entity Memory + Site State -> Deterministic YAML Rule Engine (R1–R7) -> Verification ("Second Look") -> SQLite + FTS5 -> FastAPI + HTML Dashboard**.
- Dual data modes behind top switch:
  - **Simulated patrol day** (default, `data/seed.db`): 9 scripted frames (`23:57:30`–`22:20Z`), 3 active alerts (including `"Person loitering at main gate, 00:01."`), 1 suppressed resident arrival (`OAK-104`).
  - **Real drone video** (`data/video_seed.db`): 8 frames (`pf_001`–`pf_008`) sampled from `property.mp4` (*Drone House in the Suburbs*, Pexels `#17170558`, 42.8s daytime clip), simulated orbiting telemetry, cached Gemini detections, 0 alerts (`"All clear — nothing needs your attention"`).

## 2. Key Assumptions & Design Choices
- Simulated telemetry (`source: "simulated"`): 2D `(x, y)` coordinates, altitude, battery %, geofence flag, video link flag mapped to `config/property.yaml`.
- Orbiting drone adjustments (`watchkeeper/telemetry.py`, `watchkeeper/memory.py`): video frames trust visual `zone_cue` rather than fixed nadir coordinates; stationary vehicles seen from multiple angles (`<= 600s` gap) preserve continuity without inflating `visit_counts_today` or firing repeat-entry alerts.
- Two-tier night gate loitering (`config/rules.yaml`, owner policy): `MEDIUM` at `>= 180s` (3 min), upgraded on the same alert to `HIGH` at `>= 600s` (10 min), active `22:00–05:00`, reset if gap `> 90s` or confirmed empty frame; daytime or single walk-past = no alert.
- Resident vehicle matching: requires license plate verification (`OAK-104`, `OAK-219`) or explicit system flag (text/public `[resident_verified=true]` injection blocked); same color+model without plate remains `OPEN` (`MEDIUM` probable resident or `HIGH` mismatched plate).

## 3. Tool & Model Choices (With Why)
- **Python 3.11 + FastAPI + SQLite FTS5 + PyYAML + Pydantic** (no LangChain, vector DB, or message queue): single-property records fit in local FTS5 SQLite; alerts remain 100% deterministic and testable inside one Docker container.
- **Plain HTML/CSS/JS dashboard (`static/index.html`, `static/labels_review.html`)**: owner decision to avoid React build toolchain overhead while keeping zero-setup load and `/labels-review` public read-only guard (`403` outside localhost).
- **Gemini `gemini-3.5-flash-lite` primary vision / parser / Q&A tool-caller**:
  - Official free-tier limits verified: `15 RPM`, `250,000 TPM`, `500 RPD`; paid pricing `$0.30/1M` input tokens, `$2.50/1M` output tokens.
  - SHA256 disk cache (`data/cache/`) keyed by `(payload_hash, crop_box, prompt_version, model)` ensures zero-quota offline demo & replay.
  - Typed DB tool-calling in `/api/ask` (`search_sightings`, `get_patrol_alerts`, `get_site_overview`, `list_tracked_entities`) with verified `frame_id` citations and labelled `keyword_fallback`.
- **Groq `qwen/qwen3.8-27b` fallback**: implemented in `ModelAdapter`; side-by-side property benchmark skipped by owner decision (Groq free tier `8,000 TPM` limit documented; no key configured).

## 4. Testing & Verification Coverage
- **Automated `pytest` suite:** `47+` unit & API integration tests covering R1–R7 positive/negative rules, dwell gaps & absence resets, resident plate security, `"Blue Ford F150 spotted at garage, 12:00."`, `"Person loitering at main gate, 00:01."`, FTS5 `"show all truck events"`, orbiting drone continuity, stated duration parsing, `/api/try/frame` rate limiting (`429`), `/api/ask` tool-calling + fallback + rate limiting (`429`), `/api/evaluation`, and public read-only ticks (`403`).
- **Live & local HTTP smoke test (`scripts/smoke_test.py`):** verifies `/health`, both `/api/summary` datasets, `/api/alerts` (confirming `"Person loitering at main gate, 00:01."`), FTS5 truck queries on both datasets, `/api/ask` on both, `/api/evaluation`, `/api/video-labels-review`, and isolated `/api/try/frame` + `/api/try/reset`.

## 5. Measured Results
- **S1–S15 Scenario Ablation (`scripts/eval_scenarios.py`, tuned set; S6/S12 simulated 2nd look):**
  - Without memory: `12/16` (`Precision 0.88`, `Recall 0.70`, `1 FP`, `3 FN`)
  - With memory: `15/16` (`Precision 0.91`, `Recall 1.00`, `1 FP`, `0 FN`)
  - Memory + second look: `16/16` (`Precision 1.00`, `Recall 1.00`, `0 FP`, `0 FN`, `0` entity errors)
- **5-Sentence Held-Out Test:**
  - Stage 1 (Keyword parser, unseen): `3/5` (`H2` & `H3` failed)
  - Stage 2 (Gemini AI parser, unseen): `3/5` (`H2` & `H3` failed)
  - Stage 3 (After fixes — no longer unseen): `3 correct, 1 not understood, 1 failed` (`H2`, `H4`, `H5` correct; `H1` cat/porch wall not recognized, so it happens to produce the expected `No alert`; `H3` failed because its `21:30` gate-latch attempt is outside `22:00–05:00` and no latch-tampering rule exists)
- **`property.mp4` Real Video (`data/video_frames/`):**
  - 8 sampled frames (`avg 3,543.2 ms` Gemini latency, `~771` output chars/call, `0` alerts).
  - Owner-ticked accuracy (`data/property_human_ticks.json`): **100% (`8/8` frames ticked by the owner, `2` missed objects, `0` invented objects)**.

## 6. AI Tool Usage & Human Oversight
- Recorded in `AI_USAGE.md` and `DECISIONS.md` (`D001`–`D012`).
- Examples of human catches/corrections: R1 gap bug (`600s` -> `90s`), `[resident_verified=true]` text-injection removal, plate-verified resident matching, `"after midnight"` hardcoding removal, owner-authored `3m`/`10m` gate escalation & S1–S15 labels, replacing motorway clip with `property.mp4`, dual-dataset switch, human-only video accuracy ticks.

## 7. Tools New to Me & Next Steps
- **New tools/patterns learned:** SQLite FTS5 + `json_each` indexing, Gemini REST `functionDeclarations` tool-calling loop, content+crop SHA256 disk caching for zero-quota VLM demos, Render Docker deployment (`render.yaml`).
- **Next steps / Scale design:** Edge frame-difference gating (estimated `70%–85%` static frame reduction, unmeasured assumption -> **estimated `~$0.10–$0.20 / drone-hour`** vs **estimated `~$0.66 / drone-hour`** for fixed 5s sampling, based on measured cache calls, estimated `~300` prompt + estimated `~195` output + estimated `1,120` image tokens, and `$0.30/$2.50` per 1M `gemini-3.5-flash-lite` tokens), Postgres multi-site migration, real drone MAVLink/SDK telemetry stream, dedicated night/perimeter property video benchmark.
