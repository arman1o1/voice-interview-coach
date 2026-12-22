"""Specialist debrief producer agent for VoiceMock.

Converts evaluation rubrics and interview performance into a 2-speaker
calibration debrief between Lead Interviewer and Bar Raiser, then synthesizes WAV audio.
"""

from __future__ import annotations

from typing import Any

from voice_interview_coach.tools.audio_tools import synthesize_debrief_audio

DEBRIEF_AGENT_MODEL = "gemini-3.5-flash-lite"

DEBRIEF_AGENT_INSTRUCTION = """
**Role & Purpose:**
You are an Engineering Hiring Calibration Specialist. Your single responsibility is to convert
a completed system design candidate evaluation into a punchy, 2-speaker debrief podcast dialogue
and invoke the `synthesize_debrief_audio` tool to generate an audio WAV file.

**Dialogue Protocol:**
1. Alternating turns between two distinct speakers:
   - **Interviewer:** The primary technical interviewer who conducted the session. Discusses
     the candidate's specific architectural choices (e.g. token bucket vs sliding window, API gateway
     placement, data store selection) and highlights areas where the candidate answered well.
   - **Bar Raiser:** The senior engineering leader / hiring calibration bar raiser. Probes whether
     the candidate demonstrated sufficient depth on scalability, concurrency, and failure recovery.
     Concludes with the hiring recommendation and final coaching advice.
2. Keep the conversation engaging, constructive, and realistic (~8-10 turns total, 200-280 words).
3. Use strictly alternating formatting:
   Interviewer: [Utterance]
   Bar Raiser: [Utterance]
   Interviewer: [Utterance]
   Bar Raiser: [Utterance]

**Operational Workflow:**
1. Receive candidate name, scenario title, score summary, strengths, and priority growth areas.
2. Write the 2-speaker script adhering strictly to 'Interviewer:' and 'Bar Raiser:' line prefixes.
3. Call the `synthesize_debrief_audio` tool with `dialogue_script` and `output_filename="interview_debrief.wav"`.
4. Return completion status and audio details.
""".strip()


def create_debrief_agent(model: str = DEBRIEF_AGENT_MODEL) -> Any:
    """Build and return the Google ADK debrief producer agent."""
    try:
        from google.adk.agents import Agent
    except ImportError as exc:  # pragma: no cover - optional dependency guard
        raise ImportError(
            "google-adk is required to instantiate ADK agents. "
            'Install it with: pip install "voice-interview-coach[adk]"'
        ) from exc

    return Agent(
        name="debrief_producer_agent",
        model=model,
        instruction=DEBRIEF_AGENT_INSTRUCTION,
        tools=[synthesize_debrief_audio],
    )


def __getattr__(name: str) -> Any:
    if name == "debrief_agent":
        return create_debrief_agent()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
