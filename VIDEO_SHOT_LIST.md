# Watchkeeper — Demo & Process Video Shot List (Target: ~6 min 45 sec)

> Format: ~80% live product demo (`0:00–5:20`) + ~20% engineering process (`5:20–6:45`). Talk in your own words over live clicks—do not read a script.

## Part 1: Live Demo (~80% — `0:00` to `5:20`)

| Time | Screen / Action | What to Show & Point Out |
|---|---|---|
| **0:00 – 0:45** | Open live Render URL on **Overview** (`Simulated patrol day`, default) | Point out the 10-second owner readout: `"3 things need your attention"`, plain-English summary, simulated badge, and `"1 routine visit handled automatically"` (resident Honda Accord `OAK-104`). |
| **0:45 – 1:40** | Expand `"Why this alert?"` on alerts + click **Show on map →** + scrub **Replay** slider | Show evidence chain on `"Person loitering at main gate, 00:01."` (all 4 frames `f001a`–`f001d`, telemetry, `R1_night_gate_loitering`), Blue Ford F150 2nd visit, and the 2D `property.yaml` zone map tracking simulated drone telemetry. |
| **1:40 – 2:30** | Click top switch -> **`Real drone video [property.mp4]`** | Show the real daytime drone frame photo, `AI saw: ...`, `"Telemetry: simulated"`, Gemini's one-sentence summary, and `"All clear — nothing needs your attention"` (explain why 0 alerts here is right—orbiting camera, daytime parked vehicles). |
| **2:30 – 3:05** | Click **Verify real drone video AI accuracy →** (`/labels-review`) | Show your ticked frames & accuracy metric computed strictly from your ticks, and point out the yellow **read-only public view** banner protecting live visitors from overwriting your ticks. |
| **3:05 – 3:55** | **History** tab + **Ask** tab on **both** datasets | Search `"show all truck events"` on Real drone video (`pf_005`–`pf_008`), switch back to Simulated patrol day (`f004`, `f005`), then ask `"What objects were in the video?"` and `"When did the blue truck return?"` showing `[Dataset]` badge, engine (`gemini-3.5-flash-lite` typed DB tools vs `keyword_fallback`), and clickable frame citations. |
| **3:55 – 4:45** | **Try it** tab (Presets + custom held-out input) | Run Preset 3 (`Resident car at night` -> suppressed) vs Preset 4 (`Lookalike` -> alerted), Preset 2 (`Smoke` -> Critical), then type `"At 1:40 pm, an unmarked white cargo van idles near the driveway entrance for 8 minutes"` -> show stated `480s` duration + Low alert, then `"Something weird"` -> `"I did not understand this"`. |
| **4:45 – 5:20** | **Evaluation** tab | Walk through S1–S15 ablation (`12/16 -> 15/16 -> 16/16`, noting tuned set + scripted 2nd look), the 5-sentence held-out progression (`3/5` unseen keyword & AI -> Stage 3 after fixes: `3 correct, 1 not understood, 1 failed`), and owner-ticked video accuracy (`8/8` = `100%`, `2` missed, `0` invented). |

## Part 2: Process & Architecture (~20% — `5:20` to `6:45`)

| Time | Screen / Files | What to Explain in Your Own Words |
|---|---|---|
| **5:20 – 6:05** | IDE: `PLAN.md`, `AI_USAGE.md`, `config/rules.yaml`, `watchkeeper/qa.py`, `DECISIONS.md` | Open `AI_USAGE.md` to show the **first prompt** (Phase 0 kickoff summary) and later prompts/edits; explain what you decided **before prompting** (`PLAN.md` diagram, why "LLM perceives / deterministic code decides", official docs check on `gemini-3.5-flash-lite` vs Groq 8K TPM), and bugs caught reviewing AI code (dwell gap reset, removing `[resident_verified=true]` text injection, held-out `H2`/`H3`). |
| **6:05 – 6:45** | Terminal: run `python -m pytest -v` and `python scripts/smoke_test.py --url <LIVE_URL>` | Show the real test suite (`47` passing tests) and live Render smoke test output, mention `LICENSES.md` (`Pexels License`) and scale design (estimated `$0.10–$0.20/drone-hour` with estimated `70%–85%` motion-skip assumption), and wrap up. |
