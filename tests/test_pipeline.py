"""End-to-end integration tests for VoiceMock."""

from __future__ import annotations

import importlib.util
import os
import pathlib
import wave

import pytest

from voice_interview_coach.cli import run_live_gemini_test, run_mock_simulation


@pytest.mark.parametrize(
    "scenario_id",
    ["rate-limiter", "url-shortener", "notification-service"],
)
def test_mock_simulation_pipeline_all_scenarios(
    scenario_id: str, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify full offline mock simulation across every scenario without polluting repo root."""
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-must-be-ignored-in-mock")
    res = run_mock_simulation(
        scenario_id=scenario_id,
        candidate_name="Priya Nair",
        output_dir=tmp_path,
    )

    eval_info = res["evaluation"]
    audio_info = res["audio"]
    debrief_script = res["debrief_script"]

    assert eval_info["status"] == "success"
    assert eval_info["overall_score"] >= 4.0
    assert "Hire" in eval_info["hire_recommendation"]
    assert audio_info["engine_mode"] == "synthetic_mock"

    # Debrief script must use dynamic candidate name and recommendation (never hardcoded Jordan)
    assert "Priya Nair" in debrief_script
    assert "Jordan" not in debrief_script
    assert eval_info["hire_recommendation"] in debrief_script

    md_path = pathlib.Path(eval_info["markdown_path"])
    json_path = pathlib.Path(eval_info["json_path"])
    audio_path = pathlib.Path(audio_info["audio_path"])

    assert md_path.parent == tmp_path
    assert json_path.parent == tmp_path
    assert audio_path.parent == tmp_path
    assert md_path.exists() and md_path.stat().st_size > 200
    assert json_path.exists() and json_path.stat().st_size > 100
    assert audio_path.exists() and audio_info["byte_size"] > 0

    with wave.open(str(audio_path), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getframerate() == 24000
        assert wf.getsampwidth() == 2


def _has_google_genai() -> bool:
    try:
        return importlib.util.find_spec("google.genai") is not None
    except ModuleNotFoundError:
        return False


@pytest.mark.skipif(
    not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")) or not _has_google_genai(),
    reason="GEMINI_API_KEY and voice-interview-coach[adk] required for live test",
)
def test_live_gemini_api_pipeline(tmp_path: pathlib.Path) -> None:
    """Verify live Gemini API extraction and preview TTS synthesis when key is present."""
    res = run_live_gemini_test(
        scenario_id="rate-limiter",
        candidate_name="Live Test Candidate",
        output_dir=tmp_path,
    )

    assert "evaluation" in res
    assert res["evaluation"]["overall_score"] >= 1.0

    tts_res = res["tts_result"]
    assert tts_res["status"] == "success"
    assert tts_res["byte_size"] > 1000

    audio_path = pathlib.Path(tts_res["audio_path"])
    assert audio_path.exists()
    with wave.open(str(audio_path), "rb") as wf:
        assert wf.getframerate() == 24000
        assert wf.getnframes() > 0
