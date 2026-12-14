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
