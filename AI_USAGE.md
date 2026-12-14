# AI Usage Log

This file records what AI tools generated, the prompts/context used, and every human review, correction, or modification made.

## Phase 0 — Planning, Spec, and Risk Analysis
- **Component:** `FEATURE_SPEC.md`, `PLAN.md`, `COMPLIANCE.md`, `DECISIONS.md`, `AI_USAGE.md`.
- **Prompt / Context:** Kickoff instructions specifying Watchkeeper architecture, 7 security/drone rules, evaluation criteria, Render deployment, and compliance checklist (no assignment PDF present in repo at start; built from provided specification).
- **What AI Generated:**
  - Verified current official model IDs (`gemini-3.5-flash-lite`, `qwen/qwen3.8-27b`), free-tier rate limits, and Render Free Tier Docker spin-down/ephemeral-disk behavior via web search.
  - Drafted the Phase 0 Feature Spec, Mermaid architecture diagram + sanity-check adjustments (crop-aware cache keys, timestamp-ordered dwell calculation, isolated Try-it sessions), Requirements-to-Eval mapping, Risk Register, and tracking documents.
- **What Human Changed / Approved:** *(Pending Phase 0 review)*
