"""Multi-speaker text-to-speech audio synthesis tool for VoiceMock.

Synthesizes post-interview debrief conversations between Lead Interviewer ('Kore')
and Bar Raiser ('Puck') into standard 24 kHz 16-bit mono WAV audio using
Gemini 3.8 Flash TTS, with a deterministic synthetic PCM fallback.
"""

from __future__ import annotations

import logging
import math
import os
import pathlib
import struct
import wave
from typing import Any

logger = logging.getLogger(__name__)

TTS_MODEL = "gemini-3.8-flash-tts"
_INTERVIEWER_PREFIXES = ("interviewer:", "host:")
_BAR_RAISER_PREFIXES = ("bar raiser:", "bar_raiser:", "hiring manager:", "manager:")


def write_wave_file(
    filename: str | pathlib.Path,
    pcm_data: bytes,
    channels: int = 1,
    sample_rate: int = 24000,
    sample_width: int = 2,
) -> str:
    """Write raw PCM audio bytes into a standard WAV container."""
    path = pathlib.Path(filename).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_data)
    return str(path)


def generate_synthetic_pcm(duration_seconds: float = 2.0, sample_rate: int = 24000) -> bytes:
    """Generate a deterministic decaying harmonic chime for offline tests and fallback."""
    num_samples = int(duration_seconds * sample_rate)
    frames = bytearray()
    for i in range(num_samples):
        t = float(i) / sample_rate
        decay = math.exp(-2.5 * t / max(0.1, duration_seconds))
        sample = int(
            32767.0
            * 0.25
            * (math.sin(2.0 * math.pi * 523.25 * t) + 0.5 * math.sin(2.0 * math.pi * 659.25 * t))
            * decay
        )
        frames.extend(struct.pack("<h", max(-32768, min(32767, sample))))
    return bytes(frames)


def normalize_debrief_script(script_text: str) -> str:
    """Normalize speaker labels to strictly match 'Interviewer:' and 'Bar Raiser:'."""
    lines: list[str] = []
    for line in script_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        lower = stripped.lower()
        if lower.startswith(_INTERVIEWER_PREFIXES):
            _, _, text = stripped.partition(":")
            lines.append(f"Interviewer: {text.strip()}")
        elif lower.startswith(_BAR_RAISER_PREFIXES):
            _, _, text = stripped.partition(":")
            lines.append(f"Bar Raiser: {text.strip()}")
        else:
            lines.append(stripped)
    return "\n\n".join(lines)


def _resolve_audio_output_path(output_filename: str, output_dir: str | None) -> pathlib.Path:
    """Resolve output filename strictly inside output_dir (defaulting to ./outputs)."""
    base_dir = (
        pathlib.Path(output_dir).resolve()
        if output_dir is not None
        else (pathlib.Path.cwd() / "outputs").resolve()
    )
    rel_name = pathlib.Path(output_filename)
    if rel_name.is_absolute():
        raise ValueError(f"Absolute output_filename is not allowed: {output_filename!r}")
    out_path = (base_dir / rel_name).resolve()
    if not out_path.is_relative_to(base_dir):
        raise ValueError(f"output_filename escapes output_dir: {output_filename!r}")
    if out_path.suffix.lower() != ".wav":
        out_path = out_path.with_suffix(".wav")
    return out_path


def synthesize_debrief_audio(
    dialogue_script: str,
    output_filename: str = "interview_debrief.wav",
    output_dir: str | None = None,
    force_mock: bool = False,
    tool_context: Any | None = None,
) -> dict[str, Any]:
    """Synthesize a 2-speaker debrief WAV file between Interviewer (Kore) and Bar Raiser (Puck).

    Args:
        dialogue_script: Dialogue text alternating between 'Interviewer:' and 'Bar Raiser:'.
        output_filename: Relative WAV filename written inside ``output_dir``.
        output_dir: Optional directory path (defaults to ``./outputs``).
        force_mock: If True, skips live Gemini API calls and generates synthetic audio.
        tool_context: Optional ADK tool context.

    Returns:
        Dictionary with generation status, audio path, byte size, and engine mode.
    """
    del tool_context  # reserved for ADK tool signature compatibility

    out_path = _resolve_audio_output_path(output_filename, output_dir)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    normalized_script = normalize_debrief_script(dialogue_script)
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    audio_bytes: bytes | None = None
    engine_mode = "synthetic_fallback"

    if api_key and not force_mock:
        try:
            from google import genai
            from google.genai import types

            # google-genai 3.x defaults to v1; SpeechConfig / TTS requires v1beta.
            client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
            prompt = (
                "TTS the following professional post-interview debrief between "
                "Interviewer and Bar Raiser:\n\n"
                f"{normalized_script}"
            )

            response = client.models.generate_content(
                model=TTS_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_modalities=["AUDIO"],
                    speech_config=types.SpeechConfig(
                        multi_speaker_voice_config=types.MultiSpeakerVoiceConfig(
                            speaker_voice_configs=[
                                types.SpeakerVoiceConfig(
                                    speaker="Interviewer",
                                    voice_config=types.VoiceConfig(
                                        prebuilt_voice_config=types.PrebuiltVoiceConfig(
                                            voice_name="Kore"
                                        )
                                    ),
                                ),
                                types.SpeakerVoiceConfig(
                                    speaker="Bar Raiser",
                                    voice_config=types.VoiceConfig(
                                        prebuilt_voice_config=types.PrebuiltVoiceConfig(
                                            voice_name="Puck"
                                        )
                                    ),
                                ),
                            ]
                        )
                    ),
                ),
            )

            if (
                response.candidates
                and response.candidates[0].content
                and response.candidates[0].content.parts
            ):
                for part in response.candidates[0].content.parts:
                    inline_data = getattr(part, "inline_data", None)
                    if inline_data is not None and inline_data.data:
                        audio_bytes = bytes(inline_data.data)
                        engine_mode = "live_gemini_tts"
                        break
        except Exception as err:  # pragma: no cover - live API fallback path
            logger.warning(
                "Live Gemini TTS call encountered an error (%s); falling back to synthetic audio.",
                err,
            )
            audio_bytes = None

    if not audio_bytes:
        audio_bytes = generate_synthetic_pcm(duration_seconds=2.5, sample_rate=24000)
        engine_mode = "synthetic_mock" if force_mock else "synthetic_fallback"

    if audio_bytes.startswith(b"RIFF"):
        # Unary Gemini 3.8 TTS responses already include a standard RIFF/WAV header.
        out_path.write_bytes(audio_bytes)
        saved_path = str(out_path)
    else:
        saved_path = write_wave_file(
            out_path, audio_bytes, channels=1, sample_rate=24000, sample_width=2
        )

    return {
        "status": "success",
        "audio_path": saved_path,
        "byte_size": len(audio_bytes),
        "engine_mode": engine_mode,
        "message": f"Successfully generated debrief audio ({engine_mode}) at {out_path.name}.",
    }
