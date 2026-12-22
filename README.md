# VoiceMock: Live Interactive Technical Interviewer & Coach

[![CI](https://github.com/arman1o1/voice-interview-coach/actions/workflows/ci.yml/badge.svg)](https://github.com/arman1o1/voice-interview-coach/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

VoiceMock is a technical System Design interviewer and coaching agent built with **Google ADK (Agent Development Kit)** and the **Gemini Live / TTS APIs**. It runs a structured 4-phase interview, silently scores answers against curated engineering rubrics via ADK lifecycle callbacks, and exports a full debrief package:

- `candidate_evaluation_report.md` – structured Markdown scorecard with rubric breakdown, strengths, and coaching areas
- `evaluation_scorecard.json` – typed Pydantic v2 JSON payload with full audit trail
- `interview_debrief.wav` – 24 kHz 16-bit mono dual-speaker debrief podcast (`Kore` as Lead Interviewer, `Puck` as Bar Raiser; deterministic offline fallback when running locally)

## Architecture

```mermaid
flowchart TD
    subgraph CandidateInteraction ["1. Interview Session"]
        LiveAudio["Candidate Input\n(ADK Web Mic / Interactive CLI / Mock)"]
        InterviewerAgent["VoiceMock Coordinator\n(gemini-live-1)"]
    end

    subgraph AssessmentPipeline ["2. Silent Evaluation & Guardrails"]
        BeforeCallback["before_tool_callback\n(Score clamping 1-5 & enum normalization)"]
        RubricTool["evaluate_candidate_response\n(Curated rubric scoring in tool_context.state)"]
        AfterCallback["after_tool_callback\n(Audit trail & telemetry logging)"]
        ReportTool["save_candidate_evaluation_report\n(Exports Markdown + JSON scorecard)"]
    end

    subgraph AudioDebriefPipeline ["3. Multi-Speaker Debrief Audio"]
        DebriefAgent["Debrief Producer Sub-Agent\n(AgentTool: gemini-3.5-flash-lite)"]
        TTS["synthesize_debrief_audio\n(gemini-3.8-flash-tts / offline PCM)"]
        AudioFile["interview_debrief.wav\n(Interviewer Kore + Bar Raiser Puck)"]
    end

    LiveAudio <--> InterviewerAgent
    InterviewerAgent --> BeforeCallback
    BeforeCallback --> RubricTool
    RubricTool --> AfterCallback
    InterviewerAgent --> ReportTool
    InterviewerAgent --> DebriefAgent
    DebriefAgent --> TTS
    TTS --> AudioFile
```

## Project Structure

```text
voice-interview-coach/
├── .github/workflows/ci.yml            # Ruff, mypy, pytest, and CLI smoke CI (Python 3.10-3.12)
├── src/voice_interview_coach/
│   ├── agents/
│   │   ├── interview_agent.py          # Lazy Google ADK root coordinator builder
│   │   └── debrief_agent.py            # Lazy Google ADK dual-speaker debrief sub-agent
│   ├── bank/
│   │   └── interview_questions.json    # Curated scenarios (rate-limiter, url-shortener, notification-service)
│   ├── tools/
│   │   ├── rubric_tools.py             # Scenario bank loader & silent rubric evaluator
│   │   ├── callbacks.py                # ADK before/after tool guardrails & audit trail
│   │   ├── report_tools.py             # Markdown (escaped tables) & JSON scorecard export
│   │   └── audio_tools.py              # Gemini multi-speaker TTS & synthetic 24 kHz WAV fallback
│   ├── schemas.py                      # Typed Pydantic v2 data contracts
│   └── cli.py                          # `voicemock` CLI (mock, interactive, live-eval)
├── tests/                              # Offline CPU-runnable pytest suite
├── agent.py                            # Root Google ADK Web UI entrypoint (`adk web`; requires `[adk]`)
├── pyproject.toml                      # PEP 621 packaging, CLI entrypoint, Ruff & mypy config
├── LICENSE                             # MIT License
└── README.md
```

## Installation

### Core Offline CLI & Development Tools
Runs deterministic mock simulations, interactive terminal interviews, report exports, synthetic WAV audio, and the full offline test suite with no API key required:

```bash
pip install -e ".[dev]"
```

### Full Live Voice & Gemini ADK Stack
Adds `google-adk` and `google-genai` for `adk web` live voice streaming and `--mode live-eval`:

```bash
pip install -e ".[all]"
```

Configure your API key in `.env` (see `.env.example`) when using live modes:

```bash
GEMINI_API_KEY="your-gemini-api-key"
```

## Usage

### List Available Scenarios
```bash
voicemock --list-scenarios
```

### 1. Deterministic Offline Mock Simulation
Runs all 4 interview phases offline (zero API calls) and writes deliverables into `outputs/`:
```bash
voicemock --mode mock --scenario rate-limiter --candidate "Jordan Smith" --output-dir outputs
```
Supported scenarios: `rate-limiter`, `url-shortener`, `notification-service`.

### 2. Interactive Terminal Interview
Conducts a turn-by-turn 4-phase terminal interview with transparent heuristic rubric scoring and exports the scorecard and debrief audio:
```bash
voicemock --mode interactive --scenario url-shortener --candidate "Alex Rivera" --output-dir outputs
```

### 3. Live Gemini API Evaluation & Multi-Speaker TTS
Requires `GEMINI_API_KEY` and `voice-interview-coach[adk]`:
```bash
voicemock --mode live-eval --scenario rate-limiter --candidate "Elena Rostova" --output-dir outputs
```

### 4. Live Spoken Audio via Google ADK Web UI
Requires `GEMINI_API_KEY` and `voice-interview-coach[adk]`:
```bash
adk web
```
Select `voice_interview_coordinator` from the UI dropdown to speak directly with VoiceMock.

## Development & Verification

```bash
ruff check src tests agent.py
ruff format --check src tests agent.py
mypy
pytest -v
```

## License

MIT – see [LICENSE](LICENSE).
