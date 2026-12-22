"""Unit tests for VoiceMock Pydantic schemas and bundled question bank."""

from __future__ import annotations

import json
from importlib import resources

import pytest
from pydantic import ValidationError

from voice_interview_coach.schemas import (
    AuditEntry,
    CandidateEvaluation,
    DebriefDialogueTurn,
    DebriefScript,
    HireRecommendation,
    InterviewPhase,
    RubricCategory,
    RubricScore,
    SystemDesignScenario,
)


def test_question_bank_loads_and_validates() -> None:
    """Verify all bundled scenarios conform to SystemDesignScenario."""
    raw_text = (
        resources.files("voice_interview_coach.bank")
        .joinpath("interview_questions.json")
        .read_text(encoding="utf-8")
    )
    data = json.loads(raw_text)

    assert "scenarios" in data
    assert len(data["scenarios"]) >= 3

    for raw in data["scenarios"]:
        scenario = SystemDesignScenario.model_validate(raw)
        assert scenario.scenario_id in {"rate-limiter", "url-shortener", "notification-service"}
        assert len(scenario.functional_requirements) > 0
        assert len(scenario.suggested_questions) == 4
        assert len(scenario.rubric_guidelines) == 4


def test_rubric_score_bounds_and_enums() -> None:
    """Test valid and out-of-bounds rubric score validation."""
    score = RubricScore(
        phase=InterviewPhase.REQUIREMENTS,
        category=RubricCategory.COMMUNICATION,
        score=4,
        criterion="Scale probing",
        justification="Asked insightful clarifying questions regarding QPS and write ratio.",
        strengths=["Clear articulation"],
        growth_areas=["Could clarify SLA expectations"],
    )
    assert score.score == 4
    assert score.category == RubricCategory.COMMUNICATION

    with pytest.raises(ValidationError):
        RubricScore(
            phase=InterviewPhase.REQUIREMENTS,
            category=RubricCategory.COMMUNICATION,
            score=0,
            criterion="Too low",
            justification="Invalid score",
        )

    with pytest.raises(ValidationError):
        RubricScore(
            phase=InterviewPhase.REQUIREMENTS,
            category=RubricCategory.COMMUNICATION,
            score=6,
            criterion="Too high",
            justification="Invalid score",
        )


@pytest.mark.parametrize(
    ("raw_scores", "expected_rec"),
    [
        ([5, 5, 4], HireRecommendation.STRONG_HIRE),
        ([4, 4, 4], HireRecommendation.HIRE),
        ([3, 3, 4], HireRecommendation.LEANING_HIRE),
        ([2, 3, 2], HireRecommendation.LEANING_NO_HIRE),
        ([1, 2, 1], HireRecommendation.NO_HIRE),
        ([], HireRecommendation.NO_HIRE),
    ],
)
def test_candidate_evaluation_thresholds(
    raw_scores: list[int], expected_rec: HireRecommendation
) -> None:
    """Verify automatic overall score and recommendation calibration thresholds."""
    scores = [
        RubricScore(
            phase=InterviewPhase.REQUIREMENTS,
            category=RubricCategory.COMMUNICATION,
            score=s,
            criterion="Test criterion",
            justification="Test justification",
            strengths=["Clear framing"],
            growth_areas=["More metrics"],
        )
        for s in raw_scores
    ]

    evaluation = CandidateEvaluation.compute_from_scores(
        candidate_name="Alex Doe",
        scenario_id="rate-limiter",
        scenario_title="Distributed API Rate Limiter",
        scores=scores,
        audit_trail=[
            AuditEntry(
                timestamp="2026-11-03T12:00:00Z",
                event="session_started",
                phase=InterviewPhase.REQUIREMENTS.value,
            )
        ],
    )

    assert evaluation.hire_recommendation == expected_rec
    assert "Alex Doe" in evaluation.executive_summary
    assert len(evaluation.audit_trail) == 1


def test_debrief_script_formatting_and_speaker_validation() -> None:
    """Test text serialization and strict speaker validation of debrief turns."""
    script = DebriefScript(
        scenario_title="Distributed API Rate Limiter",
        hire_recommendation="Hire",
        turns=[
            DebriefDialogueTurn(
                speaker="Interviewer",
                dialogue="Alex showed great understanding of token bucket rate limiting today.",
            ),
            DebriefDialogueTurn(
                speaker="Bar Raiser",
                dialogue="Agreed! Especially their use of Redis Lua scripts to avoid race conditions.",
            ),
        ],
    )
    formatted = script.to_formatted_text()
    assert "Interviewer: Alex showed great" in formatted
    assert "Bar Raiser: Agreed! Especially" in formatted

    with pytest.raises(ValidationError):
        DebriefDialogueTurn(speaker="RandomHost", dialogue="Invalid speaker")  # type: ignore[arg-type]
