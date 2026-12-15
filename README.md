# Watchkeeper — Drone Security Analyst Agent

Watchkeeper is a stateful, evidence-backed drone security analyst for a single residential property (**Oakridge Estate**). Instead of alerting blindly on raw caption keywords, Watchkeeper **remembers entities across frames and visits, verifies ambiguous sightings before escalating, and justifies every alert with frame IDs, telemetry, zones, and recommended actions**.

> **Core design principle:** The LLM perceives (vision frames, free-text parsing) and answers questions by calling typed database functions; **deterministic Python + YAML rules decide alerts**.

---

## Quick Start (Local)

```bash
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

Set environment variables (optional—committed `data/cache/` and deterministic fallbacks allow full offline operation with zero API quota):

```bash
# Optional: enables live Gemini perception, "Try it" AI parsing, and Gemini tool-calling Q&A
set GEMINI_API_KEY=your_gemini_api_key
```

Rebuild both seed SQLite databases (`data/seed.db` for the simulated patrol day and `data/video_seed.db` for `property.mp4`), run tests, and start the server:

```bash
python -m scripts.build_seed
python -m pytest -v
uvicorn watchkeeper.api:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in your browser:
- **Dataset switch (top right):** switch anytime between **Simulated patrol day** (default, scripted day & night events with alerts) and **Real drone video** (`property.mp4` frames with cached Gemini analysis & simulated orbiting telemetry).
- **Owner accuracy check (`http://127.0.0.1:8000/labels-review`):** tick what is really in each `property.mp4` frame locally to compute real-video accuracy (`data/property_human_ticks.json`). Public/Render deployments automatically lock this page to **read-only** (`HTTP 403` on writes).

Run the end-to-end HTTP smoke test against a running server:

```bash
python scripts/smoke_test.py --url http://127.0.0.1:8000
```

---

## Architecture

```mermaid
flowchart LR
    SRC["Frame Sources<br/>(Text Scenarios / property.mp4 Frames)"] --> PERC["Perception Layer<br/>(Gemini 3.5 Flash-Lite + Keyword Fallback)"]
    PERC --> CACHE["SHA256 Disk Cache<br/>(frame + crop + prompt_version)"]
    CACHE --> OBS["Typed Observation Schema"]
    TEL["Telemetry Stream (Simulated)<br/>(t, x, y, alt, battery, geofence, link)"] --> FUSE["Telemetry Fusion<br/>(Time Sync + Zone Mapping)"]
    OBS --> FUSE
    FUSE --> MEM["Entity Memory & Site State<br/>(Transparent Score, 'possibly the same')"]
    MEM --> RULES["Deterministic Rule Engine<br/>(R1–R7 YAML + Known List + Dedup)"]
    RULES -->|Ambiguous / Low Conf| VER["Verification Step<br/>(Crop / Next Frame or Simulated 2nd Look)"]
    VER --> RULES
    RULES --> ALERTS["Evidence-Backed Alerts"]
    FUSE --> DB["SQLite + FTS5<br/>(seed.db / video_seed.db / Try-it In-Memory)"]
    MEM --> DB
    ALERTS --> DB
    DB --> QA["Gemini Tool-Calling Q&A<br/>(Typed DB Functions Only + FTS5 Fallback)"]
    DB --> API["FastAPI Server (/api/*, /health)"]
    QA --> API
    API --> UI["Single-File HTML Dashboard<br/>(Overview, History, Ask, Try it, Evaluation)"]
```

---

## Measured Results (Reproducible Scripts)

### 1. S1–S15 Scenario Ablation (`python -m scripts.eval_scenarios`)
> **Honest note:** Thresholds and rules were tuned after owner approval of the 16 expected S1–S15 outcomes, so this evaluates architectural ablation rather than unseen generalization. **S6** and **S12** depend on scripted **simulated** second-look frames.

| Pipeline Mode | Passed | Precision | Recall | False Alarms (FP) | Missed (FN) | Entity Errors |
|---|---:|---:|---:|---:|---:|---:|
| Without memory (stateless baseline) | 12 / 16 | 0.88 | 0.70 | 1 | 3 | 0 |
| With memory (entity + dwell tracking) | 15 / 16 | 0.91 | 1.00 | 1 | 0 | 0 |
| Memory + second look (simulated) | **16 / 16** | **1.00** | **1.00** | **0** | **0** | **0** |

### 2. Five-Sentence Held-Out Test (Unseen -> AI -> After Fixes)
To avoid circular evaluation, 5 novel plain-English sentences (`H1`–`H5`) were run verbatim in isolated sessions before any fixes (`data/heldout_results.md`, `data/heldout_ai_results.md`), then re-run via `python -m scripts.eval_heldout_after_fixes` (`data/heldout_after_fixes_results.json`):

| Stage | Score | Passed / Status | Failed / Notes |
|---|---:|---|---|
| **Stage 1: Original keyword parser (unseen, 0 fixes)** | **3 / 5** | `H1`, `H4`, `H5` | `H2` (no stated duration extraction, `"idles"`/`"driveway entrance"` not handled in R5); `H3` (`21:30` before `22:00` night window, no latch-tampering rule). |
| **Stage 2: Gemini AI parser (unseen, 0 fixes)** | **3 / 5** | `H1`, `H4`, `H5` | `H2` (same duration/R5 gap); `H3` (mapped `"side gate"` -> `perimeter`, triggering `HIGH` instead of `MEDIUM`). |
| **Stage 3: After general fixes *(no longer unseen)*** | **3 correct, 1 not understood, 1 failed** | Correct: `H2`, `H4`, `H5` | `H1` **not understood** (`"cat"` / `"porch wall"` are not recognized, so it happens to produce the expected `No alert`); `H3` **failed** (the `21:30` gate-latch attempt is outside the `22:00–05:00` night window, and there is no latch-tampering rule). |

### 3. Real Drone Video (`property.mp4` — Pexels #17170558)
- **Clip:** 42.8s daytime suburban aerial orbit, sampled into **8** frames (`data/video_frames/pf_001.jpg`–`pf_008.jpg`) with simulated orbiting telemetry.
- **Vision provider:** `gemini-3.5-flash-lite` only (cached in `data/cache/`, `avg latency: 3,543.2 ms`, `0` alerts raised on daytime parked street cars/trucks—no synthetic night/people injected).
- **Groq fallback:** Code written in `watchkeeper/llm.py` (`qwen/qwen3.8-27b`), **not benchmarked** on `property.mp4` by owner decision (`DECISIONS.md`; `8,000 TPM` free limit noted). *(An archived early motorway clip experiment remains in `data/video_eval_results.json` strictly as historical reference.)*
- **Human-verified accuracy:** **100% (`8/8` frames ticked by the owner, `2` missed objects, `0` invented objects)** from [data/property_human_ticks.json](data/property_human_ticks.json).

---

## Honest Limitations

- **Simulated telemetry & hardware:** Drone GPS/altitude/battery/geofence/video-link signals and `"second look"` drone repositions in text scenarios are **simulated**.
- **Small daytime video sample:** `property.mp4` is an 8-frame daytime suburban orbit (0 security emergencies), so night/perimeter rules are tested on scripted scenarios and "Try it" rather than night drone video.
- **S1–S15 circularity caveat:** Approved S1–S15 outcomes were used during rule alignment (`22:00–05:00` night window, `3m`/`10m` loitering escalation), while the unseen held-out set stays honestly at `3/5` (`4/5` post-fixes).
- **UI & Q&A constraints:** Single-file plain HTML/CSS/JS UI (no React build step by owner decision); public `/api/try/frame` (10 req/min) and `/api/ask` (15 req/min) are rate-limited to protect quota, falling back cleanly to deterministic parsing/FTS5 search when offline.

---

## Scale Design (Design Only — Not Implemented)

To scale from 1 drone/property to **100+ properties & active patrol drones**:
1. **Ingestion & cheap gate:** RTSP/WebRTC edge streams push keyframes + signed telemetry to a durable queue (NATS/Kafka). Run lightweight OpenCV pixel-diff/MOG2 motion + SSIM filtering **on-edge** so unchanged hovering/cruising frames never hit the VLM.
2. **State & multi-tenancy:** Replace single-file SQLite (`seed.db`) with **PostgreSQL** partitioned by `(site_id, timestamp)` + indexed JSONB/FTS (adding `pgvector` only if cross-site visual Re-ID is later added). Load `property.yaml` / `rules.yaml` per `site_id`.
3. **Estimated Cost per Drone-Hour (from Measured Calls, Estimated Tokens & Unmeasured Skip Assumptions):**
   - **Measured baseline (`property.mp4` `vision-v2` cache):** `8` VLM calls across `42.8s` (5s sampling) -> `avg 3,543.2 ms` latency and `avg 771.4` output chars (`1,149`-char system prompt).
   - **Estimated token count per call (`gemini-3.5-flash-lite`):** estimated `~300` system-prompt tokens (`~4 chars/token`) + estimated `1,120` high-resolution image tokens (official `ai.google.dev` Gemini 3+ default) = **estimated `~1,420` input tokens** + **estimated `~195` output tokens** (`771.4 / 4`). *(Exact Gemini `usageMetadata` token counts were not logged.)*
   - **Official `gemini-3.5-flash-lite` rates (`ai.google.dev`):** `$0.30 / 1M` input tokens, `$2.50 / 1M` output tokens -> **estimated `~$0.000914` per VLM call**.
   - **Fixed 5s sampling (no change detection):** `720 calls/drone-hour` x estimated `$0.000914` ≈ **estimated `$0.66 / drone-hour`**.
   - **With cheap edge change detection (unmeasured assumption: estimated `70%–85%` static frames skipped):** estimated `108–216 calls/drone-hour` ≈ **estimated `$0.10 – $0.20 / drone-hour`** (would drop further if `media_resolution=low` at an estimated `280` image tokens is used for first-pass sweeps and `high` `1,120` estimated image tokens only for second-look crops).

---

## Deployment (Single Docker Container on Render)

```bash
docker build -t watchkeeper .
docker run -p 8000:8000 -e GEMINI_API_KEY=... watchkeeper
```

[render.yaml](render.yaml) configures a Render Docker Web Service with `/health` health checking and `WATCHKEEPER_READONLY_TICKS` / `RENDER` protections (free-tier instances sleep after ~15 min inactivity with ~1 min cold start; immutable `seed.db`, `video_seed.db`, and `cache/` load on boot with zero API quota).
