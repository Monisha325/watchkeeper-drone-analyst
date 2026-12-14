"""Phase 3 tests for ModelAdapter caching, fallback, invalid JSON handling, Try-it parsers, and video cropping."""

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from watchkeeper.llm import ModelAdapter, compute_cache_key
from watchkeeper.video import crop_image_bytes


def test_cache_key_distinguishes_crop_box_and_prompt_version() -> None:
    sample = b"fake-jpeg-bytes"
    k_full = compute_cache_key(sample, "gemini-3.5-flash-lite", "vision-v1", crop_box=None)
    k_crop = compute_cache_key(sample, "gemini-3.5-flash-lite", "vision-v1", crop_box=(0.4, 0.3, 0.6, 0.5))
    k_prov = compute_cache_key(sample, "qwen/qwen3.8-27b", "vision-v1", crop_box=None)
    assert len({k_full, k_crop, k_prov}) == 3


def test_model_adapter_falls_back_on_invalid_json_and_caches(tmp_path: Path) -> None:
    adapter = ModelAdapter(cache_dir=tmp_path)
    ts = datetime(2026, 12, 14, 14, 0, tzinfo=timezone.utc)

    with (
        patch.dict("os.environ", {"GEMINI_API_KEY": "test_g", "GROQ_API_KEY": "test_q"}),
        patch.object(adapter, "_call_gemini", return_value=("not valid json", 120.0)),
        patch.object(
            adapter,
            "_call_groq",
            return_value=('{"objects": [{"object_type": "truck", "color": "white", "activity": "moving", "confidence": 0.91}]}', 210.0),
        ),
    ):
        obs, m = adapter.analyze_image(b"img-bytes-1", "vf_test", ts)
        assert obs.parser_used == "qwen/qwen3.8-27b"
        assert obs.objects[0].object_type == "truck"
        assert m["cache_hit"] is False
        assert m["calls"] == 2

    # Second call with fallback provider should hit disk cache with 0 API calls
    obs2, m2 = adapter.analyze_image(b"img-bytes-1", "vf_test", ts, provider_override="qwen/qwen3.8-27b")
    assert m2["cache_hit"] is True
    assert m2["calls"] == 0
    assert obs2.objects[0].color == "white"


def test_parse_try_text_uses_llm_when_available_and_keyword_fallback_when_offline(tmp_path: Path) -> None:
    adapter = ModelAdapter(cache_dir=tmp_path)
    ts = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)

    # 1) Offline / no key -> keyword_fallback
    with patch.dict("os.environ", {}, clear=True):
        obs_fb = adapter.parse_try_text("t_fb", ts, "White van parked near garage")
        assert obs_fb.parser_used == "keyword_fallback"
        assert obs_fb.objects[0].object_type == "van"

    # 2) Online Gemini -> gemini-3.5-flash-lite
    with (
        patch.dict("os.environ", {"GEMINI_API_KEY": "test_g"}),
        patch.object(
            adapter,
            "_call_gemini",
            return_value=('{"objects": [{"object_type": "van", "color": "white", "activity": "stationary", "zone_cue": "garage", "confidence": 0.95}]}', 90.0),
        ),
    ):
        obs_llm = adapter.parse_try_text("t_llm", ts, "White delivery van idling outside garage")
        assert obs_llm.parser_used == "gemini-3.5-flash-lite"
        assert obs_llm.objects[0].object_type == "van"
        assert obs_llm.objects[0].activity == "stationary"


def test_crop_image_bytes_returns_valid_jpeg_from_sampled_frame() -> None:
    sample_frame = Path(__file__).resolve().parent.parent / "data" / "video_frames" / "vf_018.jpg"
    if sample_frame.exists():
        cropped = crop_image_bytes(sample_frame, (0.45, 0.30, 0.62, 0.46))
        assert cropped.startswith(b"\xff\xd8") and len(cropped) > 500
