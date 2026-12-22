"""Unit tests for VoiceMock tools and ADK lifecycle callbacks."""

from __future__ import annotations

import json
import pathlib
import wave
from typing import Any

import pytest

from voice_interview_coach.schemas import (
    CandidateEvaluation,
    InterviewPhase,
    RubricCategory,
    RubricScore,
)
from voice_interview_coach.tools.audio_tools import (
    normalize_debrief_script,
    synthesize_debrief_audio,
)
from voice_interview_coach.tools.callbacks import (
    inject_rubric_audit_callback,
    validate_rubric_score_callback,
)
from voice_interview_coach.tools.report_tools import (
    format_evaluation_markdown,
    save_candidate_evaluation_report,
)
from voice_interview_coach.tools.rubric_tools import (
    evaluate_candidate_response,
    list_available_scenarios,
    load_scenario,
)


class MockToolContext:
    def __init__(self) -> None:
        self.state: dict[str, Any] = {}


def test_scenario_loader_tools_and_unknown_error() -> None:
    """Test scenario discovery, valid loading, and strict unknown-scenario ValueError."""
    scenarios = list_available_scenarios()
    assert len(scenarios) >= 3
    ids = {s["scenario_id"] for s in scenarios}
    assert {"rate-limiter", "url-shortener", "notification-service"}.issubset(ids)

    scenario = load_scenario("rate-limiter")
    assert scenario["scenario_id"] == "rate-limiter"
    assert "Distributed API Rate Limiter" in scenario["title"]
    assert len(scenario["functional_requirements"]) > 0

    with pytest.raises(ValueError, match="Unknown scenario_id"):
        load_scenario("non-existent-scenario")


def test_evaluate_candidate_response_with_context() -> None:
    """Test score evaluation recording and cumulative state aggregation."""
    ctx = MockToolContext()

    res1 = evaluate_candidate_response(
        phase="requirements",
        category="communication",
        score=4,
        criterion="Scale clarification",
        justification="Clarified write RPS and traffic spikes.",
        strengths=["Clear proactive inquiry"],
        growth_areas=[],
        tool_context=ctx,
    )
    assert res1["status"] == "recorded"
    assert res1["score"] == 4
    assert res1["total_evaluations"] == 1
    assert res1["cumulative_average"] == 4.0

    res2 = evaluate_candidate_response(
        phase="high_level_design",
        category="architecture",
        score=5,
        criterion="Gateway component placement",
        justification="Superb API Gateway integration.",
        strengths=["Modular microservice separation"],
        growth_areas=[],
        tool_context=ctx,
    )
    assert res2["total_evaluations"] == 2
    assert res2["cumulative_average"] == 4.5
    assert len(ctx.state["recorded_scores"]) == 2


def test_validate_rubric_score_callback_clamping_and_normalization() -> None:
    """Test before_tool_callback clamping, alias normalization, and fallback for invalid ints."""

    class DummyTool:
        name = "evaluate_candidate_response"

    args: dict[str, Any] = {
        "phase": "req",
        "category": "scale",
        "score": 10,
        "criterion": "  Throughput scaling  ",
        "justification": " Handled   massive traffic well.  ",
    }
    assert validate_rubric_score_callback(DummyTool(), args, None) is None
    assert args["score"] == 5
    assert args["phase"] == "requirements"
    assert args["category"] == "scalability"
    assert args["criterion"] == "Throughput scaling"
    assert args["justification"] == "Handled massive traffic well."

    args_low: dict[str, Any] = {"score": -2}
    validate_rubric_score_callback(DummyTool(), args_low, None)
    assert args_low["score"] == 1

    args_bad: dict[str, Any] = {"score": "not-a-number"}
    validate_rubric_score_callback(DummyTool(), args_bad, None)
    assert args_bad["score"] == 3

    args_bool: dict[str, Any] = {"score": True}
    validate_rubric_score_callback(DummyTool(), args_bool, None)
    assert args_bool["score"] == 3

    args_float: dict[str, Any] = {"score": 3.9, "phase": "search", "category": "knowledge"}
    validate_rubric_score_callback(DummyTool(), args_float, None)
    assert args_float["score"] == 4
    assert args_float["phase"] == "requirements"
    assert args_float["category"] == "architecture"

    class OtherTool:
        name = "my_evaluate_candidate_response_wrapper"

    untouched: dict[str, Any] = {"score": 99}
    validate_rubric_score_callback(OtherTool(), untouched, None)
    assert untouched["score"] == 99


def test_inject_rubric_audit_callback() -> None:
    """Test after_tool_callback event telemetry logging."""

    class DummyTool:
        name = "evaluate_candidate_response"

    ctx = MockToolContext()
    args = {"phase": "deep_dive", "category": "architecture", "score": 4}
    tool_resp = {"status": "recorded", "message": "Recorded deep dive"}

    returned_resp = inject_rubric_audit_callback(DummyTool(), args, ctx, tool_resp)
    assert returned_resp == tool_resp
    assert len(ctx.state["rubric_audit_trail"]) == 1
    entry = ctx.state["rubric_audit_trail"][0]
    assert entry["phase"] == "deep_dive"
    assert entry["score"] == 4


def test_markdown_table_escaping() -> None:
    """Verify pipe characters and newlines are escaped inside Markdown table cells."""
    evaluation = CandidateEvaluation.compute_from_scores(
        candidate_name="Pat Lee",
        scenario_id="rate-limiter",
        scenario_title="Distributed API Rate Limiter",
        scores=[
            RubricScore(
                phase=InterviewPhase.DEEP_DIVE,
                category=RubricCategory.SCALABILITY,
                score=4,
                criterion="Redis | Lua\nAtomicity",
                justification="Handled race | conditions\nacross nodes.",
            )
        ],
    )
    rendered = format_evaluation_markdown(evaluation)
    assert (
        r"| Deep Dive | Scalability | 4/5 | Redis \| Lua Atomicity | Handled race \| conditions across nodes. |"
        in rendered
    )


def test_save_candidate_evaluation_report_isolated(tmp_path: pathlib.Path) -> None:
    """Test Markdown and JSON report generation inside an isolated output_dir."""
    scores = [
        {
            "phase": "requirements",
            "category": "communication",
            "score": 4,
            "criterion": "Requirement probing",
            "justification": "Asked about write ratio.",
            "strengths": ["Proactive questions"],
            "growth_areas": ["Clarify edge cases"],
        },
        {
            "phase": "high_level_design",
            "category": "architecture",
            "score": 4,
            "criterion": "High level pipeline",
            "justification": "Clean diagram.",
            "strengths": ["Decoupled services"],
            "growth_areas": [],
        },
    ]

    result = save_candidate_evaluation_report(
        candidate_name="Jane Developer",
        scenario_id="rate-limiter",
        scenario_title="Distributed API Rate Limiter",
        scores=scores,
        output_dir=str(tmp_path),
        evaluator_engine="Offline Unit Test",
    )

    md_file = pathlib.Path(result["markdown_path"])
    json_file = pathlib.Path(result["json_path"])
    assert result["status"] == "success"
    assert result["overall_score"] == 4.0
    assert md_file.parent == tmp_path
    assert json_file.parent == tmp_path
    assert md_file.exists()
    assert json_file.exists()

    md_content = md_file.read_text(encoding="utf-8")
    assert "Jane Developer" in md_content
    assert "| Requirements | Communication | 4/5 |" in md_content
    assert "Evaluator Engine: Offline Unit Test" in md_content

    data = json.loads(json_file.read_text(encoding="utf-8"))
    assert data["candidate_name"] == "Jane Developer"
    assert len(data["scores"]) == 2


def test_save_report_rejects_empty_scores_and_path_traversal(tmp_path: pathlib.Path) -> None:
    """Reject explicit empty scores and escaping/absolute report filenames."""
    with pytest.raises(ValueError, match="at least one rubric evaluation"):
        save_candidate_evaluation_report(scores=[], output_dir=str(tmp_path))

    with pytest.raises(ValueError, match="escapes output_dir"):
        save_candidate_evaluation_report(
            scores=[
                {
                    "phase": "requirements",
                    "category": "communication",
                    "score": 4,
                    "criterion": "Scale",
                    "justification": "Good.",
                }
            ],
            markdown_filename="../escape.md",
            output_dir=str(tmp_path),
        )

    with pytest.raises(ValueError, match="Absolute output filename"):
        save_candidate_evaluation_report(
            scores=[
                {
                    "phase": "requirements",
                    "category": "communication",
                    "score": 4,
                    "criterion": "Scale",
                    "justification": "Good.",
                }
            ],
            markdown_filename=str(tmp_path / "abs.md"),
            output_dir=str(tmp_path),
        )


def test_normalize_debrief_script() -> None:
    """Verify colon-terminated speaker normalization without mangling prose lines."""
    raw = (
        "Host: Great job today.\n"
        "Hiring Manager: Agreed, solid design.\n"
        "Hosting a cache reduces origin load."
    )
    normalized = normalize_debrief_script(raw)
    assert "Interviewer: Great job today." in normalized
    assert "Bar Raiser: Agreed, solid design." in normalized
    assert "Hosting a cache reduces origin load." in normalized


def test_audio_tools_force_mock_stays_offline(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify force_mock=True never calls Gemini API even when GEMINI_API_KEY is present."""
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-should-not-be-used")
    wav_file = tmp_path / "test_debrief.wav"
    script = (
        "Interviewer: Jane showed great mastery of sliding window counters today.\n"
        "Bar Raiser: Completely agree, their design was robust and low-latency."
    )

    result = synthesize_debrief_audio(
        dialogue_script=script,
        output_filename="test_debrief.wav",
        output_dir=str(tmp_path),
        force_mock=True,
    )

    assert result["status"] == "success"
    assert result["engine_mode"] == "synthetic_mock"
    assert wav_file.exists()
    assert wav_file.stat().st_size > 1000

    with wave.open(str(wav_file), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 24000
        assert wf.getnframes() > 0

    with pytest.raises(ValueError, match="escapes output_dir"):
        synthesize_debrief_audio(
            dialogue_script=script,
            output_filename="../escape.wav",
            output_dir=str(tmp_path),
            force_mock=True,
        )
