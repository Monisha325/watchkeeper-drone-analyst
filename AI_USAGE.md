# AI Usage Log

This file records what AI tools generated, the prompts/context used, and every human review, correction, or modification made.

## Phase 0 — Planning, Spec, and Risk Analysis
- **Component:** `FEATURE_SPEC.md`, `PLAN.md`, `COMPLIANCE.md`, `DECISIONS.md`, `AI_USAGE.md`.
- **Prompt / Context:** Kickoff instructions specifying Watchkeeper architecture, 7 security/drone rules, evaluation criteria, Render deployment, and compliance checklist (no assignment PDF present in repo at start; built from provided specification).
- **First prompt (summary):** Build Watchkeeper to the supplied architecture, seven security/drone rules, evaluation criteria, Render deployment, and compliance checklist; the original instructions are summarized above.
- **What AI Generated:**
  - Verified current official model IDs (`gemini-3.5-flash-lite`, `qwen/qwen3.8-27b`), free-tier rate limits, and Render Free Tier Docker spin-down/ephemeral-disk behavior via web search.
  - Drafted the Phase 0 Feature Spec, Mermaid architecture diagram + sanity-check adjustments (crop-aware cache keys, timestamp-ordered dwell calculation, isolated Try-it sessions), Requirements-to-Eval mapping, Risk Register, and tracking documents.
- **What Human Changed / Approved:** Approved Phase 0 plan to proceed to Phase 1.

## Phase 1 — Core Pipeline, Rules, SQLite FTS5, Skeleton API & Tests
- **Component:** `watchkeeper/{schemas,text_parser,telemetry,rules,db,pipeline,api}.py`, `config/{property,rules}.yaml`, `scripts/build_seed.py`, `static/index.html`, `Dockerfile`, `render.yaml`, `tests/test_*.py`.
- **Prompt / Context:** Implement Phase 1 end-to-end deterministic text+telemetry pipeline with all 7 YAML-configurable rules, known-entity suppression/downgrade, repeat dedup, SQLite FTS5 index, isolated Try-it API, seed DB, and `pytest` suite.
- **What AI Generated:** Full typed schemas, deterministic text parser, 2D zone mapper & time-sync fusion, rule engine, SQLite+FTS5 schema/query layer, FastAPI server + skeleton HTML UI, Dockerfile, and 14 unit/integration tests.
- **What Human Changed / Approved:** Human reviewer flagged 5 Phase 1 gaps (single-frame vs multi-frame R1 loitering thresholds, `"entering"` / `>600s` dwell-reset edge cases, color+model-only resident suppression vulnerability, R1–R7 positive/negative coverage table, and private GitHub + Render deployment steps), then requested 4 additional Phase 1 fixes (R1 gap/absence reset, `resident_verified` guard, probable-resident `MEDIUM` severity, different-people test) plus a redesigned 4-tab owner dashboard wireframe & 7 UI revisions. Next, reviewer set owner rules (`3m` MEDIUM / `10m` HIGH gate loitering, `23:00` resident, noon ignore, single pass ignore), approved S1–S15, and ran a 5-case held-out test (`3/5` in `data/heldout_results.md`).

## Phase 2 & Phase 3 — Memory, Second Look, Real Drone Clip, Gemini Vision & Caching
- **Component:** `watchkeeper/{memory,verification,llm,video}.py`, `scripts/{eval_scenarios,sample_video,eval_video}.py`, `data/{video_frames,video_labels.json,video_manifest.json,video_eval_results.json,cache}`, `LICENSES.md`, `tests/test_{memory_and_verification,llm_and_video}.py`.
- **Prompt / Context:** Build entity memory (`"possibly the same"`), second-look verification, 3-way S1–S15 ablation, licensed drone video sampler, `ModelAdapter` (`gemini-3.5-flash-lite` primary + Groq `qwen/qwen3.8-27b` fallback) with disk caching, real video crop second look, and LLM-with-keyword-fallback for `"Try it"`.
- **What AI Generated:** Full Phase 2 & 3 modules, 20-frame hand-labelled dataset, real Gemini benchmark + crop second look, and 37 passing `pytest` tests.
- **What Human Changed / Approved:** Replaced the early motorway clip experiment (`data/video_eval_results.json`) with 8 `property.mp4` frames, skipped the Groq benchmark (kept `qwen/qwen3.8-27b` fallback code in `watchkeeper/llm.py` without running a side-by-side comparison), and kept Gemini (`gemini-3.5-flash-lite`) only.


## Phase 3b–5 — Property Video, Dual Dashboard, Tool-Calling Ask, & Final Deliverables
- **Component:** `watchkeeper/{video,telemetry,memory,pipeline,qa,api}.py`, `scripts/{build_seed,sample_video,eval_heldout_after_fixes,eval_scenarios,smoke_test}.py`, `static/{index,labels_review}.html`, `README.md`, `REPORT_OUTLINE.md`, `VIDEO_SHOT_LIST.md`, `COMPLIANCE.md`, `DECISIONS.md`, `LICENSES.md`.
- **Prompt / Context:** Replace motorway clip with Pexels `property.mp4` (8 frames); fix held-out parser/zone gaps generally; preserve both simulated patrol alerts and real video behind a top switch; make public `/labels-review` ticks read-only; implement Gemini typed-DB-tool Q&A with rate limiting and labelled fallback; add live `Evaluation` tab; keep plain HTML dashboard (no React); use Gemini only (Groq fallback written in code but not benchmarked); compile `README.md`, `REPORT_OUTLINE.md`, and `VIDEO_SHOT_LIST.md`.
- **What AI Generated:** Orbiting-camera telemetry/memory updates, dual-DB `build_seed.py`, dataset-aware UI & API endpoints, loopback/proxy guard for human ticks, Gemini `functionDeclarations` Q&A wrapper (`watchkeeper/qa.py`), reproducible post-fix held-out script, live `Evaluation` tab, estimated scale cost math, and final documentation files.
- **What Human Changed / Approved:**
  - Supplied held-out evaluation sentences (`H1`–`H5`), enforced unseen logging discipline (`3/5`), then directed the 4 general post-mortem fixes (Stage 3: `3 correct, 1 not understood, 1 failed`).
  - Replaced AI-written accuracy labels (`video_labels.json`) with owner-only `/labels-review` ticks (`8/8` frames ticked by the owner, `2` missed, `0` invented in `data/property_human_ticks.json`), requested the dual-dataset switch, enforced local-only writable / public-read-only ticks, chose a plain HTML dashboard (no React), and chose Gemini only for the property frames (`gemini-3.5-flash-lite`); Groq fallback code was written but not benchmarked.
