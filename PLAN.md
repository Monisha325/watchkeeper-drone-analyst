# Watchkeeper Phase 0 Plan

> **Note:** No assignment PDF was present in the repository at project start; this plan reflects the full requirements from the project brief provided at kickoff.

## 1. Architecture Diagram & Sanity Check

```mermaid
flowchart LR
    FS["Frame Source<br/>(Text / Video Frames)"] --> VLM["Perception Adapter<br/>(Gemini / Groq / Keyword Fallback)"]
    VLM --> CACHE["Disk Response Cache<br/>(frame_hash + crop + prompt_ver)"]
    CACHE --> OBS["Typed Observation Schema"]
    TEL["Telemetry Stream<br/>(t, lat/lon/xy, alt, bat, link)"] --> FUSE["Telemetry Fusion<br/>(Time Sync + Zone Mapping)"]
    OBS --> FUSE
    FUSE --> MEM["Entity Memory & Site State<br/>(Transparent Match Score)"]
    MEM --> RULES["Deterministic Rule Engine<br/>(YAML Thresholds + Known List)"]
    RULES -->|Ambiguous / Low Conf| VER["Verification Step<br/>(Second Look: Crop/Next Frame or Simulated)"]
    VER --> RULES
    RULES --> ALERTS["Alerts + Evidence Chain<br/>(De-duped + Recommended Action)"]
    FUSE --> DB["SQLite + FTS5 Index<br/>(Seed DB + Isolated Session DBs)"]
    MEM --> DB
    ALERTS --> DB
    DB --> API["FastAPI Backend<br/>(Replay, Search, Q&A, Try It, Eval)"]
    API --> UI["React Dashboard<br/>(2D Map, Timeline, Evidence, Ask, Try It)"]
```

### Architecture Sanity Check (Phase 0 Review)
1. **Out-of-order & missing telemetry handling:** If frames arrive out of order or telemetry is missing, naive sequential processing produces negative dwell times or crashes zone lookup. **Adjustment:** Fusion sorts/keys dwell timers by event timestamp and attaches explicit `telemetry_status` (`synced`, `interpolated`, `missing`) rather than failing silently.
2. **Cache key collision on "second look":** Caching strictly by `(frame_hash, prompt_version)` would return the same cached response when re-inspecting a cropped region of the same frame. **Adjustment:** Include `crop_box` (and `inspection_mode`) in the cache key: `(frame_hash, crop_box, prompt_version)`.
3. **Ephemeral disk & multi-visitor isolation on Render Free Tier:** Render free containers wipe disk on 15-min sleep/redeploy, and concurrent visitors using "Try it" would collide on a single SQLite file. **Adjustment:** Bake immutable `seed.db` and `cache/` into the Docker image; isolate "Try it" sessions in per-session ephemeral SQLite/in-memory stores keyed by `session_id` with explicit reset.
4. **Provider rate-limit asymmetry:** Official docs show Groq `qwen/qwen3.8-27b` free tier is capped at **8,000 TPM** (~2,048 tokens/image -> ~3 images/min), while Gemini `gemini-3.5-flash-lite` free tier allows **15 RPM / 250,000 TPM / 500 RPD**. **Adjustment:** Use `gemini-3.5-flash-lite` as primary VLM, `qwen/qwen3.8-27b` as fallback with rate-limit-aware backoff, and commit all demo/eval responses in `cache/`.

---

## 2. Verified External Specs (Checked Against Official Docs)

| Dependency | Verified Identifier / Tier | Verified Limits / Behavior |
|---|---|---|
| Google Gemini API (Primary) | `gemini-3.5-flash-lite` (Free Tier) | 15 RPM, 250,000 TPM, 500 RPD per project; HTTP 429 `RESOURCE_EXHAUSTED` on breach. |
| Groq API (Fallback) | `qwen/qwen3.8-27b` (Free Plan) | 30 RPM, 1,000 RPD, **8,000 TPM**, 200,000 TPD; 2,048 input tokens/image, max 3 images/req, 20 MB/req. |
| Render Hosting | Free Web Service (Docker) | Sleeps after 15 min inactivity (~1 min cold start); 750 free instance hours/month; ephemeral local disk (wiped on sleep/redeploy). |

---

## 3. Requirements -> Features -> Evaluation Mapping

| Requirement | Planned Feature | Evaluation / Verification Criterion | Phase |
|---|---|---|---|
| Two frame sources, one `Observation` schema | `Observation` Pydantic model; deterministic text parser + VLM JSON parser | Unit tests validate identical schema from text & VLM JSON; invalid JSON fallback tested. | 1, 3 |
| Telemetry fusion & named zones | Time-sync matcher (`lat/lon` or `(x,y)` -> named zone polygons) + missing-telemetry guard | `pytest` tests for exact/nearest sync, zone mapping, missing telemetry, out-of-order frames. | 1 |
| Human-readable logs & alerts | Formatters yielding `"Blue Ford F150 spotted at garage, 12:00."` & `"Person loitering at main gate, 00:01."` | `pytest`: `"truck logged correctly"` and `"alert raised at midnight"`. | 1 |
| 7 YAML-configured deterministic rules + known list + dedup | `rules.yaml` + deterministic `RuleEngine` + `known_entities.yaml` + alert deduplicator | Unit tests for all 7 rules, emergency bypass, resident suppression, delivery window, dedup. | 1 |
| Entity memory & transparent matching | Weighted scorer (type, color, make, zone, time gap) with `"possibly the same"` band | Ablation (`+memory` vs baseline) + entity-matching error count on scenario suite. | 2 |
| Running site state | Live `SiteState` (who is inside, visit counts, open alerts) updated per frame | Verified in scenario assertions and visible on live dashboard. | 1, 2, 4 |
| Active verification step | Drone `reposition_to_zone` / `second_look` command; crop/next frame on video, labeled `"simulated"` on text | Ablation (`+verification` vs `+memory`) showing false-alarm reduction without dropping fire/safety recall. | 2, 3 |
| Model adapter + 20-frame comparison + cache | `ModelAdapter` (`gemini-3.5-flash-lite` primary, `qwen/qwen3.8-27b` fallback) + SHA256 cache | 20 hand-labelled frames benchmark: object/attr accuracy, latency, calls/frame, winner logged. | 3 |
| SQLite + FTS5 index & typed Q&A | FTS5 tables (`frames`, `telemetry`, `observations`, `entities`, `visits`, `alerts`) + typed query tools + citation check | Query tests (`"show all truck events"`) + Q&A citation/no-evidence tests (`"What objects were in the video?"`). | 1, 4 |
| Evaluation suite + held-out set | ~15 dev scenarios (labels locked before tuning) + separate held-out noisy set | Precision, recall, false alarms, entity errors reported separately for dev & held-out + failure analysis. | 2, 5 |
| React dashboard + Try it sandbox | Replay timeline, 2D map, evidence chain, Search, Ask, Evaluation tab, isolated Try-it (LLM + keyword fallback), 1-line summary | Works on live Render URL in <10s with 0 setup and 0 API quota; tested via Playwright/API tests. | 4, 5 |
| Deployment + Scale design + Report/Video prep | Multi-stage Dockerfile (`uvicorn` serving React build), `/health`, live smoke test, README Scale math, report outline, 5-8 min shot list | Live smoke test passes against deployed Render URL; `COMPLIANCE.md` all verified. | 1, 5 |

---

## 4. Risk Register

| Risk | Impact | Likelihood | Mitigation |
|---|---|---|---|
| **Circular evaluation** (rules tuned on dev scenarios overfit to 100%) | High | High | Lock dev scenario labels with user BEFORE tuning rules; author a separate held-out set with varied phrasing, typos, and edge cases; report failures honestly. |
| **Groq 8K TPM / Gemini 15 RPM quota exhaustion** during video eval or live demo | High | High | Cache every model call by `(frame_hash, crop_box, prompt_version)` and commit cache + `seed.db`; rate-limit batch evals; keyword fallback for "Try it" and Q&A. |
| **Render free-tier 15-min sleep & ephemeral disk** breaks demo or corrupts state | Medium | High | Bake `seed.db` and `cache/` into Docker image; copy/isolate per-session "Try it" state in memory or `/tmp/sessions/`; document ~1-min cold start in README & `/health`. |
| **VLM JSON hallucinations or schema drift** | Medium | Medium | Enforce strict JSON schema + Pydantic validation + retry-once-then-fallback + record invalid JSON rate in benchmark. |
| **Video clip licensing / availability** | Medium | Medium | Select a verified CC0 / Pexels / Wikimedia Commons aerial/elevated security-style clip early in Phase 3 and record exact URL, author, and license. |
| **Scope creep slowing down end-to-end delivery** | High | Medium | Ship Phase 1 skeleton + live Render deploy first, then layer memory/verification (Phase 2), video/VLM (Phase 3), full dashboard (Phase 4), and hardening (Phase 5). |

---

## 5. Phased Execution Roadmap
- **Phase 0 (Current):** Plan, Feature Spec, Architecture sanity check, Compliance/Decisions/AI Usage logs. **No code.**
- **Phase 1:** Core Pydantic schemas, deterministic text parser, telemetry fusion & zone mapper, YAML rules (all 7 + known list + dedup), SQLite + FTS5 index, FastAPI skeleton + minimal static UI, `pytest` suite (`"truck logged correctly"`, `"alert raised at midnight"`, etc.), Dockerfile + live Render skeleton deploy.
- **Phase 2:** Entity memory/tracker (`"possibly the same"`), running site state, verification step (`reposition_to_zone` / `second_look`), ~15 pre-labelled scenarios + held-out set, ablation evaluation script (`baseline` -> `+memory` -> `+verification`).
- **Phase 3:** Licensed aerial/elevated video clip + frame sampler (dedup near-identical frames) + simulated telemetry, `ModelAdapter` (`gemini-3.5-flash-lite` + `qwen/qwen3.8-27b`), response cache, 20-frame hand-labelled provider benchmark, real second-look crop/frame verification.
- **Phase 4:** Full React dashboard (Replay + 2D map, Alert evidence chain, Search, Ask Q&A with citations, isolated Try-it with LLM/keyword toggle indicator, Evaluation table, 1-sentence summary) built and served by FastAPI.
- **Phase 5:** End-to-end hardening, live URL smoke test, architecture diagram update, README (with measured Scale cost-per-drone-hour math), Report outline with real numbers, Video shot list (5–8 min), final `COMPLIANCE.md` verification.
