# Data, Clip & Library Attribution (`LICENSES.md`)

## Active Property Video Clip
- **File:** `property.mp4`
- **Title:** *Drone House in the Suburbs* (`1920×1080`, `42.8s`)
- **Source:** https://www.pexels.com/video/drone-house-in-the-suburbs-17170558/
- **Creator:** Jaxon Matthew Willis (via Pexels)
- **License:** **Pexels License** (https://www.pexels.com/license/)
  - Free for personal and commercial use; modifications (frame sampling, cropping) allowed; attribution not required.
  - Prohibits standalone resale of unaltered footage, stock redistribution, implied endorsement, or training ML models (Watchkeeper runs inference only; no model training).
- **Usage in Watchkeeper:** Sampled daytime frames stored in `data/video_frames/` with **simulated** orbiting drone telemetry attached for dashboard replay, cached Gemini vision analysis, and human-ticked accuracy verification.

## Archived Early Experiment (Replaced)
- *Köln West, Ausfahrt A4 Klettenberg, von oben. März 2024.webm* (Wikimedia Commons, Maximilian Schönherr, `CC BY-SA 4.0`). Kept only as early experiment results in `data/video_eval_results.json`.

## Core Libraries
- **FastAPI** (`MIT`), **Uvicorn** (`BSD-3-Clause`), **Pydantic** (`MIT`), **PyYAML** (`MIT`), **httpx** (`BSD-3-Clause`), **OpenCV (`opencv-python-headless`)** (`Apache-2.0`), **Pillow** (`HPND`), **python-dotenv** (`BSD-3-Clause`), **pytest** (`MIT`).
