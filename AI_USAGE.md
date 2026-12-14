# AI Usage Log

This file records what AI tools generated, the prompts/context used, and every human review, correction, or modification made.

## Phase 0 — Planning, Spec, and Risk Analysis
- **Component:** `FEATURE_SPEC.md`, `PLAN.md`, `COMPLIANCE.md`, `DECISIONS.md`, `AI_USAGE.md`.
- **Prompt / Context:** Kickoff instructions specifying Watchkeeper architecture, 7 security/drone rules, evaluation criteria, Render deployment, and compliance checklist (no assignment PDF present in repo at start; built from provided specification).
- **What AI Generated:**
  - Verified current official model IDs (`gemini-3.5-flash-lite`, `qwen/qwen3.8-27b`), free-tier rate limits, and Render Free Tier Docker spin-down/ephemeral-disk behavior via web search.
  - Drafted the Phase 0 Feature Spec, Mermaid architecture diagram + sanity-check adjustments (crop-aware cache keys, timestamp-ordered dwell calculation, isolated Try-it sessions), Requirements-to-Eval mapping, Risk Register, and tracking documents.
- **What Human Changed / Approved:** Approved Phase 0 plan to proceed to Phase 1.

## Phase 1 — Core Pipeline, Rules, SQLite FTS5, Skeleton API & Tests
- **Component:** `watchkeeper/{schemas,text_parser,telemetry,rules,db,pipeline,api}.py`, `config/{property,rules}.yaml`, `scripts/build_seed.py`, `static/index.html`, `Dockerfile`, `render.yaml`, `tests/test_*.py`.
- **Prompt / Context:** Implement Phase 1 end-to-end deterministic text+telemetry pipeline with all 7 YAML-configurable rules, known-entity suppression/downgrade, repeat dedup, SQLite FTS5 index, isolated Try-it API, seed DB, and `pytest` suite.
- **What AI Generated:** Full typed schemas, deterministic text parser, 2D zone mapper & time-sync fusion, rule engine, SQLite+FTS5 schema/query layer, FastAPI server + skeleton HTML UI, Dockerfile, and 14 unit/integration tests.
- **What Human Changed / Approved:** Human reviewer flagged 5 Phase 1 gaps (single-frame vs multi-frame R1 loitering thresholds, `"entering"` / `>600s` dwell-reset edge cases, color+model-only resident suppression vulnerability, R1–R7 positive/negative coverage table, and private GitHub + Render deployment steps), then requested 4 additional Phase 1 fixes (R1 gap/absence reset, `resident_verified` guard, probable-resident `MEDIUM` severity, different-people test) plus a redesigned 4-tab owner dashboard wireframe & 7 UI revisions. AI implemented the fixes, built the responsive dashboard (`static/index.html`, `/api/property`, `/api/summary`, `/api/ask`), verified 24/24 tests passing, and captured desktop & mobile screenshots. *(Pending final Phase 1 / UI sign-off)*
