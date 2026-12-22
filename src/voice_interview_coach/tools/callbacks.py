"""Programmatic lifecycle callbacks and deterministic guardrails for VoiceMock.

Implements ADK ``before_tool_callback`` for score bounds enforcement and input
sanitization, and ``after_tool_callback`` for rubric audit state logging.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any

VALID_PHASES = frozenset(
    {"requirements", "high_level_design", "deep_dive", "bottlenecks_tradeoffs"}
)
VALID_CATEGORIES = frozenset(
    {"architecture", "scalability", "data_modeling", "communication", "edge_cases"}
)
_PHASE_ALIASES = (
    (re.compile(r"\breq(?:uirements?)?\b"), "requirements"),
    (re.compile(r"\b(?:high|arch(?:itecture)?)\b"), "high_level_design"),
    (re.compile(r"\bdeep\b"), "deep_dive"),
    (re.compile(r"\b(?:bottle(?:necks?)?|trade(?:offs?)?)\b"), "bottlenecks_tradeoffs"),
)
_CATEGORY_ALIASES = (
    (re.compile(r"\bscal(?:e|ability)\b"), "scalability"),
    (re.compile(r"\b(?:data|model(?:ing)?)\b"), "data_modeling"),
    (re.compile(r"\bcomm(?:unication)?\b"), "communication"),
    (re.compile(r"\bedge\b"), "edge_cases"),
)


def validate_rubric_score_callback(
    tool: Any,
    args: dict[str, Any],
    tool_context: Any | None,
) -> dict[str, Any] | None:
    """ADK ``before_tool_callback`` validating and sanitizing rubric evaluation args.

    Clamps scores to ``[1, 5]``, normalizes phase/category aliases, and collapses
    excess whitespace in text fields. Returns ``None`` to allow execution.
    """
    del tool_context  # unused in pre-tool validation
    tool_name = getattr(tool, "name", getattr(tool, "__name__", str(tool)))

    if tool_name == "evaluate_candidate_response":
        if "score" in args:
            raw_val = args["score"]
            if isinstance(raw_val, bool):
                args["score"] = 3
            else:
                try:
                    numeric = float(raw_val)
                    args["score"] = (
                        3 if not math.isfinite(numeric) else max(1, min(5, round(numeric)))
                    )
                except (ValueError, TypeError):
                    args["score"] = 3

        if "phase" in args and isinstance(args["phase"], str):
            p = args["phase"].lower().replace("-", "_").replace(" ", "_").strip()
            if p not in VALID_PHASES:
                normalized_phase = "requirements"
                p_tokens = p.replace("_", " ")
                for pattern, canonical in _PHASE_ALIASES:
                    if pattern.search(p_tokens):
                        normalized_phase = canonical
                        break
                p = normalized_phase
            args["phase"] = p

        if "category" in args and isinstance(args["category"], str):
            c = args["category"].lower().replace("-", "_").replace(" ", "_").strip()
            if c not in VALID_CATEGORIES:
                normalized_cat = "architecture"
                c_tokens = c.replace("_", " ")
                for pattern, canonical in _CATEGORY_ALIASES:
                    if pattern.search(c_tokens):
                        normalized_cat = canonical
                        break
                c = normalized_cat
            args["category"] = c

        for text_field in ("criterion", "justification"):
            if text_field in args and isinstance(args[text_field], str):
                args[text_field] = " ".join(args[text_field].split())

    return None


def inject_rubric_audit_callback(
    tool: Any,
    args: dict[str, Any],
    tool_context: Any | None,
    tool_response: Any,
) -> Any:
    """ADK ``after_tool_callback`` logging tool execution into ``rubric_audit_trail``."""
    tool_name = getattr(tool, "name", getattr(tool, "__name__", str(tool)))

    if tool_context is not None and getattr(tool_context, "state", None) is not None:
        audit_trail: list[dict[str, Any]] = tool_context.state.setdefault("rubric_audit_trail", [])
        entry: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tool": tool_name,
            "status": "success",
            "phase": args.get("phase"),
            "category": args.get("category"),
            "score": args.get("score"),
        }

        if isinstance(tool_response, dict):
            entry["status"] = tool_response.get("status", "success")
            if "message" in tool_response:
                entry["details"] = tool_response["message"]

        audit_trail.append(entry)

    return tool_response
