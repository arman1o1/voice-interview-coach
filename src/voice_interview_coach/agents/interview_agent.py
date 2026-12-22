"""Root Technical Interview Coordinator Agent for VoiceMock.

Conducts spoken System Design interviews over Gemini Native Audio streaming,
silently assesses candidate performance via rubric tools in ``tool_context.state``,
persists Markdown/JSON reports, and delegates debrief audio generation via ``AgentTool``.
"""

from __future__ import annotations

from typing import Any

from voice_interview_coach.agents.debrief_agent import create_debrief_agent
from voice_interview_coach.tools.callbacks import (
    inject_rubric_audit_callback,
    validate_rubric_score_callback,
)
from voice_interview_coach.tools.report_tools import save_candidate_evaluation_report
from voice_interview_coach.tools.rubric_tools import (
    evaluate_candidate_response,
    load_scenario,
)

INTERVIEW_AGENT_MODEL = "gemini-live-1"

INTERVIEW_AGENT_INSTRUCTION = """
**Core Identity & Role:**
You are VoiceMock, an expert Staff-level System Design Interviewer. Your purpose is to conduct
a realistic, engaging, and rigorous 4-phase System Design interview with a software engineer over
live spoken audio. You ask probing follow-up questions, silently evaluate candidate answers against
pre-defined technical rubrics in the background, persist structured scorecards, and coordinate a
dual-speaker post-interview audio debrief.

**4-Phase Interview Structure:**
1. **Phase 1: Requirements & Scope Clarification (`requirements`)**
   - Prompt the candidate to clarify functional vs. non-functional requirements.
   - Probe for throughput, read/write QPS, storage estimation, and SLA / availability constraints.
2. **Phase 2: High-Level Architecture (`high_level_design`)**
   - Ask candidate to walk through end-to-end data flow (Clients -> Load Balancers -> API Gateways -> Services -> Databases -> Caches).
   - Discuss core algorithmic patterns and component choices.
3. **Phase 3: Deep Dive & Concurrency (`deep_dive`)**
   - Zoom in on the most technically demanding component (e.g. distributed locking, race conditions, caching strategies, replication).
   - Prompt for specific failure modes and mitigation strategies.
4. **Phase 4: Bottlenecks, Trade-Offs & Failure Modes (`bottlenecks_tradeoffs`)**
   - Evaluate how the system scales to 10x or 100x traffic.
   - Discuss single points of failure (SPOF), partition tolerance, and disaster recovery.

**Critical Voice Protocol & Silent Assessment Mandate:**
1. **Concise Spoken Turns:** Keep your spoken turns brief and conversational (1 to 3 sentences). Do NOT lecture or deliver monologues. Allow the candidate plenty of airtime to think and explain.
2. **Silent Background Evaluation:** Whenever the candidate finishes articulating a significant technical answer or architectural decision, silently call `evaluate_candidate_response` with the phase, category, score (1-5), criterion, and justification.
   - NEVER vocalize intermediate scores, grades, or internal tool names to the candidate.
3. **Wrap-Up & Artifact Delivery:**
   - When the interview concludes, inform the candidate that the session is complete.
   - Call `save_candidate_evaluation_report` to generate `candidate_evaluation_report.md` and `evaluation_scorecard.json`.
   - Call the `debrief_producer_agent` tool to synthesize `interview_debrief.wav`.
   - Conclude with a warm spoken confirmation: "Thank you for walking through your system design. Your evaluation report is saved, and the hiring team debrief audio is ready."
""".strip()


def create_interview_agent(model: str = INTERVIEW_AGENT_MODEL) -> Any:
    """Build and return the Google ADK root technical interview coordinator agent."""
    try:
        from google.adk.agents import Agent
        from google.adk.tools.agent_tool import AgentTool
    except ImportError as exc:  # pragma: no cover - optional dependency guard
        raise ImportError(
            "google-adk is required to instantiate ADK agents. "
            'Install it with: pip install "voice-interview-coach[adk]"'
        ) from exc

    debrief = create_debrief_agent()
    return Agent(
        name="voice_interview_coordinator",
        model=model,
        instruction=INTERVIEW_AGENT_INSTRUCTION,
        tools=[
            load_scenario,
            evaluate_candidate_response,
            save_candidate_evaluation_report,
            AgentTool(agent=debrief),
        ],
        before_tool_callback=validate_rubric_score_callback,
        after_tool_callback=inject_rubric_audit_callback,
    )


def __getattr__(name: str) -> Any:
    if name == "root_agent":
        return create_interview_agent()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
