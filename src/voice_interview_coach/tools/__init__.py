"""VoiceMock rubric, callback, report, and audio tools."""

from voice_interview_coach.tools.audio_tools import (
    generate_synthetic_pcm,
    normalize_debrief_script,
    synthesize_debrief_audio,
    write_wave_file,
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

__all__ = [
    "evaluate_candidate_response",
    "format_evaluation_markdown",
    "generate_synthetic_pcm",
    "inject_rubric_audit_callback",
    "list_available_scenarios",
    "load_scenario",
    "normalize_debrief_script",
    "save_candidate_evaluation_report",
    "synthesize_debrief_audio",
    "validate_rubric_score_callback",
    "write_wave_file",
]
