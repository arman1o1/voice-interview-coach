"""VoiceMock Google ADK agent builders (lazy-loaded)."""

from voice_interview_coach.agents.debrief_agent import create_debrief_agent
from voice_interview_coach.agents.interview_agent import create_interview_agent

__all__ = [
    "create_debrief_agent",
    "create_interview_agent",
]
