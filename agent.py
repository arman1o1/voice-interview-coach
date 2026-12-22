"""Standard Google ADK entrypoint for VoiceMock.

Exposes ``root_agent`` and ``agent`` for the ADK Web UI (``adk web``).
"""

from __future__ import annotations

import pathlib
import sys

from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv())

_SRC_DIR = pathlib.Path(__file__).parent.resolve() / "src"
if _SRC_DIR.exists() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from voice_interview_coach.agents.interview_agent import create_interview_agent  # noqa: E402

root_agent = create_interview_agent()
agent = root_agent
