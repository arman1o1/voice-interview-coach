"""CLI and interactive-mode tests for VoiceMock."""

from __future__ import annotations

import pathlib

import pytest

from voice_interview_coach.cli import (
    _heuristic_score_answer,
    build_debrief_script,
    main,
    run_interactive_session,
)


def test_cli_list_scenarios(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify --list-scenarios prints all available scenarios and exits 0."""
    exit_code = main(["--list-scenarios"])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "rate-limiter" in captured.out
    assert "url-shortener" in captured.out
    assert "notification-service" in captured.out


def test_cli_unknown_scenario_returns_nonzero(capsys: pytest.CaptureFixture[str]) -> None:
    """Verify unknown scenario exits cleanly with code 2 and helpful error message."""
    exit_code = main(["--mode", "mock", "--scenario", "does-not-exist"])
    assert exit_code == 2
    captured = capsys.readouterr()
    assert "Unknown scenario_id" in captured.err


def test_cli_mock_mode_outputs_to_custom_dir(tmp_path: pathlib.Path) -> None:
    """Verify voicemock CLI writes artifacts to --output-dir."""
    exit_code = main(
        [
            "--mode",
            "mock",
            "--scenario",
            "url-shortener",
            "--candidate",
            "Samira Chen",
            "--output-dir",
            str(tmp_path),
        ]
    )
    assert exit_code == 0
    assert (tmp_path / "candidate_evaluation_report.md").exists()
    assert (tmp_path / "evaluation_scorecard.json").exists()
    assert (tmp_path / "interview_debrief.wav").exists()


def test_interactive_session_turn_by_turn(tmp_path: pathlib.Path) -> None:
    """Verify interactive terminal mode collects 4 phase answers and generates deliverables."""
    canned_answers = iter(
        [
            "We need 100k QPS, low latency under 20ms, high availability SLA, and clear read/write scale.",
            "Put an API gateway in front of stateless services with Redis cache and Kafka queue to the database.",
            "Use Redis Lua atomic scripts with sharding and idempotency keys to avoid race conditions.",
            "Add multi-region failover, circuit breakers, exponential backoff, and a DLQ for SPOF protection.",
        ]
    )
    logs: list[str] = []

    res = run_interactive_session(
        scenario_id="notification-service",
        candidate_name="Devon Park",
        output_dir=tmp_path,
        input_fn=lambda _prompt: next(canned_answers),
        print_fn=logs.append,
    )

    assert res["evaluation"]["status"] == "success"
    assert res["evaluation"]["overall_score"] >= 3.0
    assert res["audio"]["engine_mode"] == "synthetic_mock"
    assert "Devon Park" in res["debrief_script"]
    assert any("Session complete!" in line for line in logs)
    assert (tmp_path / "candidate_evaluation_report.md").exists()
    assert (tmp_path / "evaluation_scorecard.json").exists()
    assert (tmp_path / "interview_debrief.wav").exists()


def test_heuristic_word_boundaries_and_blank_answer() -> None:
    """Verify blank answers score 1 and substrings like 'already' do not match 'read'."""
    blank_score, blank_strengths, _ = _heuristic_score_answer("requirements", "   ")
    assert blank_score == 1
    assert "No response" in blank_strengths[0]

    score, strengths, _ = _heuristic_score_answer(
        "requirements",
        "We already escalated the battle plan for this clock payload with zero trademarks.",
    )
    assert score == 3
    assert "Addressed key" not in strengths[0]


def test_debrief_script_preserves_acronyms() -> None:
    """Verify opening word lowercasing keeps acronyms such as QPS intact."""
    script = build_debrief_script(
        candidate_name="Alex",
        scenario_title="Rate Limiter",
        overall_score=4.5,
        hire_recommendation="Strong Hire",
        key_strengths=["QPS estimates were spot-on", "Clear Redis Lua atomicity"],
        priority_improvements=["DLQ replay throttling"],
    )
    assert "highlight was QPS estimates were spot-on" in script
    assert "demonstrated clear Redis Lua atomicity" in script
    assert "watch is DLQ replay throttling" in script
