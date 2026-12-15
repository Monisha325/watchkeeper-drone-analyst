# Feature Spec: Watchkeeper — Drone Security Analyst Agent

## 1. Value to a Property Owner
A conventional security camera or basic drone script alerts on every raw detection ("person detected", "car detected"), flooding property owners with false alarms from their own family vehicles, scheduled deliveries, and one-frame shadows—while failing to notice when an unfamiliar vehicle keeps returning or someone lingers by a gate at night.

**Watchkeeper** acts as an autonomous, memory-aware security analyst for a single residential or small commercial property:
- **Remembers the property across time:** Distinguishes known residents and expected deliveries from unfamiliar visitors, tracks returning vehicles/people across visits ("blue Ford F150, 2nd entry today"), and maintains live site state (who is currently inside, open alerts).
- **Verifies before escalating:** When a sighting is ambiguous or low-confidence, Watchkeeper issues a drone repositioning / second-look command to confirm, downgrade, or dismiss the alert—while still escalating immediate life-safety hazards (smoke/fire, drone emergencies) with zero verification delay.
- **Justifies every alert with evidence:** Every alert links directly to frame IDs, telemetry, named property zone, entity history, severity, and a concrete recommended action—plus natural-language search and Q&A grounded in frame citations.

## 2. Core Requirements

### Requirement 1: Stateful Perception-to-Alert Pipeline with Entity Memory
- Ingest either deterministic text frames (for reproducible scenarios/tests) or real drone/elevated-camera video frames via a strict-JSON vision-language model adapter (`Observation` schema) fused with time-synced telemetry mapped to named property zones (`main_gate`, `garage`, `driveway`, `perimeter`, `courtyard`, `restricted_zone`).
- Match detections across frames and visits using transparent, inspectable scoring (type, color, make, zone, time gap) without silently merging uncertain matches (`"possibly the same"`).
- Evaluate 7 configurable YAML security & drone-safety rules using deterministic Python logic (never LLM guesswork for alerting), incorporating known-entity suppression/downgrading, repeat de-duplication, and running site state.
- Produce human-readable, audit-ready logs (`"Blue Ford F150 spotted at garage, 12:00."`) and alerts (`"Person loitering at main gate, 00:01."`).

### Requirement 2: Active Verification Loop ("Second Look")
- On low-confidence or ambiguous non-emergency sightings, trigger a verification command (`reposition_to_zone` / `second_look`) before raising a high-severity alert.
- On real video, perform an actual second look by analyzing a zoomed crop or subsequent frame (distinct cache key); on text scenarios, execute a scripted follow-up observation clearly labeled **simulated**.
- Never delay `CRITICAL` emergencies (smoke/fire or drone safety breaches).

### Requirement 3: Searchable Index, Evidence Dashboard & Measured Evaluation
- Persist frames, telemetry, observations, entities, visits, and alerts in SQLite with FTS5 for sub-second filtering by time range, object, zone, entity, and severity, plus cited follow-up Q&A (`"What objects were in the video?"`).
- Serve a public, zero-setup web dashboard (FastAPI + plain HTML/CSS/JS dashboard, no React, in a single Docker container) featuring a dataset switch, one-sentence summary, replay timeline + 2D property map, alert evidence drawer, search, cited Q&A, evaluation metrics table, owner accuracy review, and an isolated/resettable **"Try it"** sandbox.
- Quantify the value of memory and verification on a ~15-scenario development suite (S1–S15 tuned after approval), a separate 5-sentence held-out set, and 8 sampled `property.mp4` frames analyzed with Gemini (`gemini-3.5-flash-lite` only; Groq `qwen/qwen3.8-27b` fallback code was written but not benchmarked).
