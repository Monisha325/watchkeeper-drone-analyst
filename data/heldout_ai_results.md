# Held-Out Evaluation Results — AI Parser (`gemini-3.5-flash-lite`)

> **Separate from original `3/5` keyword-parser run (`data/heldout_results.md`).**
> Same 5 unseen sentences fed verbatim via `POST /api/try/frame` using `gemini-3.5-flash-lite`, fresh session per sentence, stated timestamps, and zero changes to rules or config.

**Score:** **3 / 5 passed (60%)** — **2 real failures (`H2`, `H3`)**

| ID | Input Sentence & Time | What AI Parser Understood (Object, Place, Activity, Duration) | Expected | Actual | Result | Why |
|---|---|---|---|---|---|---|
| **H1** | `"At 7:15 am, a neighbour's cat jumps onto the porch wall, sits for a moment, and hops down."` (`07:15Z`) | Object: `unknown`<br>Place: `perimeter`<br>Activity: `spotted`<br>Duration: `none (0s)` | No alert | No alert | **PASS** | `unknown` object triggers no rules; `cat` isn't in the schema's object enum. |
| **H2** | `"At 1:40 pm, an unmarked white cargo van idles near the driveway entrance for 8 minutes with no one stepping out."` (`13:40Z`) | Object: `white van`<br>Place: `driveway`<br>Activity: `lingering`<br>Duration: `none (0s)` | Low | No alert | **FAIL** | AI recognized `"lingering"`, but `duration_seconds` is not extracted from `"for 8 minutes"`, and `R5` only watches `main_gate` and `garage` (not `driveway`). |
| **H3** | `"At 9:30 pm, someone in a dark hoodie tries the side gate latch once, pauses, and walks back toward the road."` (`21:30Z`) | Object: `dark person`<br>Place: `perimeter`<br>Activity: `moving`<br>Duration: `none (0s)` | Medium | High (`R4_person_perimeter_or_restricted`) | **FAIL** | AI mapped `"side gate"` to `perimeter` instead of `main_gate`, causing `R4` to escalate to `HIGH` instead of `Medium` (and no gate-tampering rule exists). |
| **H4** | `"At 2:10 am, a person climbs over the back garden fence carrying a flashlight."` (`02:10Z`) | Object: `person`<br>Place: `perimeter`<br>Activity: `entering`<br>Duration: `none (0s)` | High | High (`R4_person_perimeter_or_restricted`) | **PASS** | `person` at `perimeter` matched `R4_person_perimeter_or_restricted` (`HIGH`). |
| **H5** | `"At 3:45 pm, thick grey smoke begins pouring out from under the garage eaves."` (`15:45Z`) | Object: `grey smoke`<br>Place: `garage`<br>Activity: `rising`<br>Duration: `none (0s)` | Critical | Critical (`R6_smoke_or_fire`) | **PASS** | `grey smoke` at `garage` triggered `R6_smoke_or_fire` (`CRITICAL`, immediate). |
