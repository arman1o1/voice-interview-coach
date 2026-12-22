"""Report generation and persistence tool for VoiceMock.

Exports candidate evaluations into formatted Markdown (``candidate_evaluation_report.md``)
and machine-readable JSON (``evaluation_scorecard.json``).
"""

from __future__ import annotations

import pathlib
from datetime import datetime, timezone
from typing import Any

from voice_interview_coach.schemas import (
    AuditEntry,
    CandidateEvaluation,
    RubricScore,
)


def _single_line(text: str) -> str:
    """Collapse embedded newlines into spaces."""
    return " ".join(text.splitlines()).strip()


def _escape_markdown_cell(text: str) -> str:
    """Escape pipe characters and collapse newlines so Markdown table rows stay intact."""
    return _single_line(text).replace("|", r"\|")


def format_evaluation_markdown(
    evaluation: CandidateEvaluation,
    evaluator_engine: str = "Google ADK + Gemini Live API",
) -> str:
    """Render a CandidateEvaluation into a clean GitHub Flavored Markdown report."""
    rec_badge = evaluation.hire_recommendation.value
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    candidate_label = _single_line(evaluation.candidate_name)
    scenario_label = _single_line(evaluation.scenario_title)

    md_lines = [
        "# Candidate Technical Evaluation Report",
        "",
        f"**Candidate**: {candidate_label}  ",
        f"**Scenario**: {scenario_label} (`{evaluation.scenario_id}`)  ",
        f"**Date**: {now_str}  ",
        f"**Overall Rating**: `{evaluation.overall_score:.2f} / 5.00`  ",
        f"**Hiring Recommendation**: **{rec_badge}**  ",
        "",
        "---",
        "",
        "## Executive Summary",
        "",
        evaluation.executive_summary,
        "",
        "---",
        "",
        "## Rubric Scoring Breakdown",
        "",
        "| Phase | Category | Score | Criterion | Justification |",
        "| :--- | :--- | :---: | :--- | :--- |",
    ]

    for s in evaluation.scores:
        phase_label = s.phase.value.replace("_", " ").title()
        category_label = s.category.value.replace("_", " ").title()
        criterion_cell = _escape_markdown_cell(s.criterion)
        justification_cell = _escape_markdown_cell(s.justification)
        md_lines.append(
            f"| {phase_label} | {category_label} | {s.score}/5 | "
            f"{criterion_cell} | {justification_cell} |"
        )

    md_lines.extend(
        [
            "",
            "---",
            "",
            "## Demonstrated Strengths",
            "",
        ]
    )

    if evaluation.key_strengths:
        for str_item in evaluation.key_strengths:
            md_lines.append(f"- **{str_item}**")
    else:
        md_lines.append("- Candidate maintained professional demeanor and attempted all phases.")

    md_lines.extend(
        [
            "",
            "## Priority Coaching & Growth Areas",
            "",
        ]
    )

    if evaluation.priority_improvements:
        for grw_item in evaluation.priority_improvements:
            md_lines.append(f"- {grw_item}")
    else:
        md_lines.append("- Continue refining deep-dive trade-off verbalization.")

    md_lines.extend(
        [
            "",
            "---",
            "",
            "## Assessment Telemetry & Audit",
            "",
            f"- Total Dimensions Evaluated: `{len(evaluation.scores)}`",
            f"- Audit Events Logged: `{len(evaluation.audit_trail)}`",
            f"- Evaluator Engine: {evaluator_engine}",
            "",
        ]
    )

    return "\n".join(md_lines)


def _resolve_output_path(
    filename: str,
    output_dir: str | None,
) -> pathlib.Path:
    """Resolve output filename strictly inside output_dir (defaulting to ./outputs)."""
    base_dir = (
        pathlib.Path(output_dir).resolve()
        if output_dir is not None
        else (pathlib.Path.cwd() / "outputs").resolve()
    )
    rel_path = pathlib.Path(filename)
    if rel_path.is_absolute():
        raise ValueError(f"Absolute output filename is not allowed: {filename!r}")
    resolved = (base_dir / rel_path).resolve()
    if not resolved.is_relative_to(base_dir):
        raise ValueError(f"Output filename escapes output_dir: {filename!r}")
    return resolved


def save_candidate_evaluation_report(
    candidate_name: str = "Candidate",
    scenario_id: str = "rate-limiter",
    scenario_title: str = "Distributed API Rate Limiter",
    scores: list[dict[str, Any]] | None = None,
    markdown_filename: str = "candidate_evaluation_report.md",
    json_filename: str = "evaluation_scorecard.json",
    output_dir: str | None = None,
    evaluator_engine: str = "Google ADK + Gemini Live API",
    tool_context: Any | None = None,
) -> dict[str, Any]:
    """Persist the candidate's interview evaluation report to disk in Markdown and JSON."""
    raw_scores: list[dict[str, Any]] = []

    if scores is not None:
        if not scores:
            raise ValueError("scores must contain at least one rubric evaluation.")
        raw_scores = scores
    elif tool_context is not None and getattr(tool_context, "state", None) is not None:
        raw_scores = tool_context.state.get("recorded_scores", [])

    if not raw_scores:
        raw_scores = [
            {
                "phase": "requirements",
                "category": "communication",
                "score": 3,
                "criterion": "General engagement",
                "justification": "Completed introductory requirements phase.",
                "strengths": ["Clear communication"],
                "growth_areas": ["Quantify non-functional constraints"],
            }
        ]

    parsed_scores = [RubricScore.model_validate(s) for s in raw_scores]

    audit_entries: list[AuditEntry] = []
    if tool_context is not None and getattr(tool_context, "state", None) is not None:
        raw_audit = tool_context.state.get("rubric_audit_trail", [])
        for a in raw_audit:
            if isinstance(a, dict):
                details_val = a.get("details") or f"Status: {a.get('status', 'success')}"
                audit_entries.append(
                    AuditEntry(
                        timestamp=str(a.get("timestamp", datetime.now(timezone.utc).isoformat())),
                        event=str(a.get("tool", "audit_event")),
                        phase=a.get("phase"),
                        details=str(details_val),
                    )
                )
            else:
                audit_entries.append(
                    AuditEntry(
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        event="audit_event",
                        phase=None,
                        details=str(a),
                    )
                )

    evaluation = CandidateEvaluation.compute_from_scores(
        candidate_name=candidate_name,
        scenario_id=scenario_id,
        scenario_title=scenario_title,
        scores=parsed_scores,
        audit_trail=audit_entries,
    )

    md_path = _resolve_output_path(markdown_filename, output_dir)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(
        format_evaluation_markdown(evaluation, evaluator_engine=evaluator_engine),
        encoding="utf-8",
    )

    json_path = _resolve_output_path(json_filename, output_dir)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(evaluation.model_dump_json(indent=2), encoding="utf-8")

    return {
        "status": "success",
        "markdown_path": str(md_path),
        "json_path": str(json_path),
        "overall_score": evaluation.overall_score,
        "hire_recommendation": evaluation.hire_recommendation.value,
        "key_strengths": evaluation.key_strengths,
        "priority_improvements": evaluation.priority_improvements,
        "message": (
            f"Successfully generated evaluation report ({evaluation.hire_recommendation.value}) "
            f"at {md_path.name}."
        ),
    }
