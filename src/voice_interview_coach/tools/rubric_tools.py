"""Evaluation and rubric tools for VoiceMock.

Manages scenario selection, phase guidance, and rubric scoring persistence
into ADK ``tool_context.state``.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from typing import Any

from voice_interview_coach.schemas import (
    InterviewPhase,
    RubricCategory,
    RubricScore,
    SystemDesignScenario,
)


@lru_cache(maxsize=1)
def _get_raw_bank() -> dict[str, Any]:
    """Load the bundled question bank JSON via package resources."""
    bank_resource = resources.files("voice_interview_coach.bank").joinpath(
        "interview_questions.json"
    )
    raw_text = bank_resource.read_text(encoding="utf-8")
    data: dict[str, Any] = json.loads(raw_text)
    return data


def list_available_scenarios() -> list[dict[str, str]]:
    """Return metadata for all available system design interview scenarios."""
    bank = _get_raw_bank()
    return [
        {
            "scenario_id": str(s["scenario_id"]),
            "title": str(s["title"]),
            "domain": str(s["domain"]),
        }
        for s in bank.get("scenarios", [])
    ]


def load_scenario(scenario_id: str = "rate-limiter") -> dict[str, Any]:
    """Retrieve the complete definition, requirements, and rubric guidelines for a scenario.

    Args:
        scenario_id: Scenario identifier (e.g. 'rate-limiter', 'url-shortener',
            'notification-service').

    Raises:
        ValueError: If ``scenario_id`` does not match any scenario in the bank.
    """
    bank = _get_raw_bank()
    target = scenario_id.lower().strip()
    scenarios = bank.get("scenarios", [])

    for raw in scenarios:
        if str(raw["scenario_id"]).lower() == target:
            scenario = SystemDesignScenario.model_validate(raw)
            return scenario.model_dump()

    valid_ids = [str(s["scenario_id"]) for s in scenarios]
    raise ValueError(
        f"Unknown scenario_id '{scenario_id}'. Available scenarios: {', '.join(valid_ids)}"
    )


def evaluate_candidate_response(
    phase: str,
    category: str,
    score: int,
    criterion: str,
    justification: str,
    strengths: list[str] | None = None,
    growth_areas: list[str] | None = None,
    tool_context: Any | None = None,
) -> dict[str, Any]:
    """Silently evaluate a candidate's answer against a rubric criterion and save the score.

    Args:
        phase: Interview phase ('requirements', 'high_level_design', 'deep_dive',
            'bottlenecks_tradeoffs').
        category: Rubric category ('architecture', 'scalability', 'data_modeling',
            'communication', 'edge_cases').
        score: Rating from 1 (poor) to 5 (exceptional).
        criterion: The specific architectural aspect or requirement being evaluated.
        justification: Concrete technical evidence explaining the score.
        strengths: Notable positive technical decisions demonstrated.
        growth_areas: Specific coaching feedback or missed trade-offs.
        tool_context: Optional ADK ToolContext to record into session state.

    Returns:
        Dictionary confirmation of recorded score and cumulative statistics.
    """
    norm_phase = InterviewPhase(phase.lower().strip())
    norm_category = RubricCategory(category.lower().strip())
    clamped_score = max(1, min(5, int(score)))

    rubric_entry = RubricScore(
        phase=norm_phase,
        category=norm_category,
        score=clamped_score,
        criterion=criterion.strip(),
        justification=justification.strip(),
        strengths=strengths or [],
        growth_areas=growth_areas or [],
    )

    recorded_scores: list[dict[str, Any]]
    if tool_context is not None and getattr(tool_context, "state", None) is not None:
        state_scores: list[dict[str, Any]] = tool_context.state.setdefault("recorded_scores", [])
        state_scores.append(rubric_entry.model_dump())
        recorded_scores = state_scores
    else:
        recorded_scores = [rubric_entry.model_dump()]

    total_pts = sum(int(s["score"]) for s in recorded_scores)
    avg_score = round(total_pts / len(recorded_scores), 2)

    return {
        "status": "recorded",
        "phase": norm_phase.value,
        "category": norm_category.value,
        "score": clamped_score,
        "criterion": criterion.strip(),
        "total_evaluations": len(recorded_scores),
        "cumulative_average": avg_score,
        "message": (
            f"Successfully recorded {norm_category.value} score ({clamped_score}/5) "
            f"for {norm_phase.value}."
        ),
    }
