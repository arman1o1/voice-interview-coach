"""Command-Line Interface (CLI) for VoiceMock: Technical Interviewer & Coach.

Supports 3 operational modes:
  1. ``--mode mock``        : Fast, strictly offline deterministic simulation across all 4 phases.
  2. ``--mode interactive`` : Turn-by-turn interactive terminal interview with heuristic scoring.
  3. ``--mode live-eval``   : End-to-end evaluation & dual-speaker TTS using the real Gemini API.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import re
import sys
import time
from collections.abc import Callable
from typing import Any

from dotenv import find_dotenv, load_dotenv

from voice_interview_coach.agents.debrief_agent import DEBRIEF_AGENT_MODEL
from voice_interview_coach.schemas import CandidateEvaluation
from voice_interview_coach.tools.audio_tools import TTS_MODEL, synthesize_debrief_audio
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


class SessionContext:
    """Lightweight ADK ToolContext double to aggregate session state during CLI execution."""

    def __init__(self) -> None:
        self.state: dict[str, Any] = {
            "recorded_scores": [],
            "rubric_audit_trail": [],
        }


# Curated high-quality candidate answers for deterministic offline benchmarking across all scenarios
SAMPLE_CANDIDATE_ANSWERS: dict[str, list[dict[str, Any]]] = {
    "rate-limiter": [
        {
            "phase": "requirements",
            "category": "communication",
            "question": "What scale, throughput, and failure requirements should we plan for?",
            "answer": (
                "Let's assume our API gateway receives 100,000 peak requests per second across "
                "10 million daily active users. We need rate limiting based on client IP for "
                "unauthenticated routes and API key/user ID for authenticated endpoints. If the "
                "rate limiter fails, we should fail open gracefully to avoid blocking legitimate "
                "revenue-generating traffic, while alerting operations immediately."
            ),
            "expected_score": 5,
            "strengths": [
                "Quantified 100k peak QPS and 10M DAU",
                "Clear fail-open availability posture",
                "Distinguished authenticated vs unauthenticated keys",
            ],
            "growth_areas": ["Could estimate cross-region clock synchronization budgets"],
        },
        {
            "phase": "high_level_design",
            "category": "architecture",
            "question": "Where will you position the rate limiter and what algorithm will you use?",
            "answer": (
                "I would place the rate limiting middleware inside the API Gateway layer (e.g. "
                "Envoy proxy or Kong) rather than embedding it in individual microservices. For "
                "the algorithm, I select a Sliding Window Counter stored in an in-memory Redis "
                "cluster. Token Bucket is also viable, but Sliding Window Counter provides a "
                "smooth traffic curve without memory spikes from logging individual timestamps."
            ),
            "expected_score": 4,
            "strengths": [
                "Clear justification of API Gateway middleware placement",
                "Strong trade-off comparison between Token Bucket and Sliding Window Counter",
            ],
            "growth_areas": [
                "Detail memory calculation for storing 10M active client counter keys"
            ],
        },
        {
            "phase": "deep_dive",
            "category": "scalability",
            "question": "How do you handle distributed race conditions with concurrent requests?",
            "answer": (
                "To prevent read-modify-write race conditions when concurrent requests hit "
                "different gateway instances simultaneously, we execute atomic Redis operations "
                "using Lua scripts. The Lua script atomically inspects the current window count, "
                "increments if below quota, sets the TTL, and returns the decision in a single "
                "round trip. For even lower latency, we can use local in-memory token buffers "
                "with asynchronous Redis batching."
            ),
            "expected_score": 5,
            "strengths": [
                "Leveraged Redis Lua scripts for single-roundtrip atomic checks",
                "Introduced local in-memory buffering for microsecond latency",
            ],
            "growth_areas": [],
        },
        {
            "phase": "bottlenecks_tradeoffs",
            "category": "edge_cases",
            "question": "How do you synchronize state across multiple geographical regions?",
            "answer": (
                "Synchronizing rate counters synchronously across transatlantic regions adds "
                "unacceptable latency (>100ms). Therefore, I recommend local per-region Redis "
                "clusters with asynchronous eventual consistency, or apportioning a fixed "
                "percentage of a tenant's global quota to each region based on regional traffic "
                "weights. If a region experiences sudden failover, the global quota reconciles "
                "within seconds."
            ),
            "expected_score": 4,
            "strengths": [
                "Understood cross-region latency penalty of synchronous replication",
                "Offered static quota apportionment and eventual consistency",
            ],
            "growth_areas": [
                "Discuss circuit breaker parameters and retry jitter headers (Retry-After)"
            ],
        },
    ],
    "url-shortener": [
        {
            "phase": "requirements",
            "category": "communication",
            "question": "What read-to-write ratio, volume, and redirect latency should we target?",
            "answer": (
                "Assuming 100M new URLs per month (~40 writes/sec) and a 100:1 read-to-write "
                "ratio (~4,000 reads/sec, peaking at 20,000 QPS). Redirect latency must stay "
                "under 20ms at p99 with 99.99% availability, and links should persist for 5 years "
                "with optional custom aliases and TTL expiration."
            ),
            "expected_score": 5,
            "strengths": [
                "Quantified 100:1 read/write ratio and 5-year storage horizon",
                "Specified p99 redirect latency and 99.99% availability SLA",
            ],
            "growth_areas": ["Could clarify analytics vs redirect consistency requirements"],
        },
        {
            "phase": "high_level_design",
            "category": "architecture",
            "question": "How will you generate short aliases and serve redirects at scale?",
            "answer": (
                "We separate the write path (API Gateway -> URL Service -> Key Generation Service "
                "+ sharded NoSQL store) from the read path (CDN/Edge -> Redis read-through cache "
                "-> DB). I choose 7-character Base62 keys (~3.5 trillion combinations) pre-allocated "
                "by a Key Generation Service rather than MD5 hashing to avoid collision retries. "
                "For redirects, 302 enables click analytics whereas 301 reduces origin load."
            ),
            "expected_score": 4,
            "strengths": [
                "Cleanly separated read and write paths with edge caching",
                "Articulated HTTP 301 vs 302 analytics trade-off",
            ],
            "growth_areas": ["Specify cache eviction policy (LRU/LFU) for hot links"],
        },
        {
            "phase": "deep_dive",
            "category": "data_modeling",
            "question": "How do you prevent duplicate keys across distributed KGS worker nodes?",
            "answer": (
                "The KGS pre-generates Base62 keys in an unused-keys table and hands out disjoint "
                "blocks of 1,000 keys to each application server inside a single atomic DB "
                "transaction, marking the block as allocated. Each app server serves keys from "
                "memory with zero coordination overhead; if a server crashes, losing at most "
                "1,000 unused keys is negligible out of 3.5 trillion."
            ),
            "expected_score": 5,
            "strengths": [
                "Disjoint block allocation eliminates runtime lock contention",
                "Pragmatic crash-loss trade-off analysis for key space",
            ],
            "growth_areas": [],
        },
        {
            "phase": "bottlenecks_tradeoffs",
            "category": "edge_cases",
            "question": "How do you expire old URLs and defend against hot-key abuse?",
            "answer": (
                "Use lazy expiration on read (check expires_at and return 410 Gone) paired with "
                "an asynchronous background sweeper partitioned by expiration timestamp so we "
                "never lock hot tables. For viral links, CDN edge caching and local in-process "
                "caches absorb traffic spikes before Redis."
            ),
            "expected_score": 4,
            "strengths": [
                "Combined lazy expiration with low-impact background cleanup",
                "Mitigated hot-key storms via multi-tier caching",
            ],
            "growth_areas": ["Discuss malicious URL scanning and phishing abuse controls"],
        },
    ],
    "notification-service": [
        {
            "phase": "requirements",
            "category": "communication",
            "question": "How do latency and delivery guarantees differ across notification types?",
            "answer": (
                "Transactional alerts like OTPs require <2s p99 delivery and high-priority queues, "
                "while promotional campaigns tolerate minutes of delay and need per-user daily "
                "frequency caps. We target 10M daily notifications across Push, SMS, and Email "
                "with at-least-once delivery and user opt-out preferences."
            ),
            "expected_score": 5,
            "strengths": [
                "Separated transactional OTP SLAs from bulk marketing traffic",
                "Accounted for user preferences and frequency capping upfront",
            ],
            "growth_areas": ["Estimate peak burst fan-out during flash sales"],
        },
        {
            "phase": "high_level_design",
            "category": "architecture",
            "question": "How do you decouple ingestion from channel-specific delivery?",
            "answer": (
                "Clients call a Notification Ingestion API that validates payloads, checks user "
                "opt-in preferences, persists a delivery log, and publishes events to priority- "
                "and channel-partitioned Kafka topics (otp-sms, bulk-email, push). Independent "
                "channel workers consume topics, render templates, and call APNs, FCM, Twilio, "
                "or SES without blocking upstream services."
            ),
            "expected_score": 4,
            "strengths": [
                "Isolated channel and priority topics prevent head-of-line blocking",
                "Decoupled ingestion from flaky third-party providers",
            ],
            "growth_areas": ["Detail template versioning and localization storage"],
        },
        {
            "phase": "deep_dive",
            "category": "scalability",
            "question": "How do you guarantee idempotency so retries never send duplicate SMS?",
            "answer": (
                "Every ingestion request carries a client-generated idempotency_key. Before "
                "dispatching to Twilio, the worker atomically records the key in Redis/DB with a "
                "unique constraint and status state machine (PENDING -> SENT). Retries on network "
                "timeouts check the state store first and skip already-sent notifications."
            ),
            "expected_score": 5,
            "strengths": [
                "End-to-end idempotency key with atomic state transitions",
                "Clear protection against duplicate SMS billing on retries",
            ],
            "growth_areas": [],
        },
        {
            "phase": "bottlenecks_tradeoffs",
            "category": "edge_cases",
            "question": "How do you handle third-party provider throttling or outages?",
            "answer": (
                "Workers enforce per-provider token buckets, exponential backoff with jitter, "
                "and circuit breakers. Messages exceeding retry limits route to a Dead Letter "
                "Queue (DLQ) for alerting and replay, and critical SMS traffic can fail over to "
                "a secondary provider when error rates breach SLA thresholds."
            ),
            "expected_score": 4,
            "strengths": [
                "Layered backoff with jitter, circuit breakers, and DLQ replay",
                "Multi-provider failover for mission-critical OTP SMS",
            ],
            "growth_areas": ["Discuss DLQ poison-pill inspection and replay throttling"],
        },
    ],
}

_INTERACTIVE_PHASES: tuple[tuple[str, str], ...] = (
    ("requirements", "communication"),
    ("high_level_design", "architecture"),
    ("deep_dive", "scalability"),
    ("bottlenecks_tradeoffs", "edge_cases"),
)

_PHASE_SIGNAL_KEYWORDS: dict[str, tuple[str, ...]] = {
    "requirements": ("qps", "latency", "sla", "availability", "scale", "read", "write", "storage"),
    "high_level_design": ("gateway", "cache", "redis", "queue", "kafka", "database", "cdn", "load"),
    "deep_dive": ("atomic", "lock", "lua", "idempoten", "shard", "partition", "replica", "race"),
    "bottlenecks_tradeoffs": (
        "failover",
        "region",
        "circuit",
        "backoff",
        "dlq",
        "ttl",
        "trade",
        "spof",
    ),
}


def _lowercase_lead(phrase: str) -> str:
    """Lowercase the opening word while preserving leading acronyms like QPS, DAU, or DLQ."""
    if len(phrase) >= 2 and phrase[0].isupper() and phrase[1].islower():
        return phrase[0].lower() + phrase[1:]
    return phrase


def build_debrief_script(
    candidate_name: str,
    scenario_title: str,
    overall_score: float,
    hire_recommendation: str,
    key_strengths: list[str] | None = None,
    priority_improvements: list[str] | None = None,
) -> str:
    """Build a dynamic 2-speaker hiring calibration script grounded in evaluation results."""
    strengths = key_strengths or ["structured problem decomposition"]
    improvements = priority_improvements or ["deeper quantitative back-of-the-envelope estimates"]

    primary_strength = strengths[0]
    secondary_strength = strengths[1] if len(strengths) > 1 else "clear architectural trade-offs"
    primary_growth = improvements[0]

    return (
        f"Interviewer: {candidate_name} completed the {scenario_title} interview today. "
        f"A standout highlight was {_lowercase_lead(primary_strength)}.\n\n"
        f"Bar Raiser: Good signal. They also demonstrated {_lowercase_lead(secondary_strength)}, "
        f"though one coaching area to watch is {_lowercase_lead(primary_growth)}.\n\n"
        f"Interviewer: Factoring in all evaluated phases, {candidate_name} earned "
        f"{overall_score:.2f} out of 5.00, putting my calibration at {hire_recommendation}.\n\n"
        f"Bar Raiser: I align with {hire_recommendation}. Let's share the scorecard and "
        f"targeted coaching feedback with the hiring committee."
    )


def _keyword_matches(keyword: str, text: str) -> bool:
    """Match technical keywords on word boundaries (prefix-matching 'idempoten')."""
    suffix = "" if keyword == "idempoten" else r"\b"
    return re.search(rf"\b{re.escape(keyword)}{suffix}", text) is not None


def _heuristic_score_answer(phase: str, answer: str) -> tuple[int, list[str], list[str]]:
    """Compute a transparent offline heuristic rubric score (1-5) for interactive CLI mode."""
    cleaned = answer.strip()
    if not cleaned:
        return (
            1,
            ["No response provided for this phase"],
            [f"Provide concrete {phase.replace('_', ' ')} analysis and trade-offs"],
        )

    words = cleaned.split()
    lower = cleaned.lower()
    keywords = _PHASE_SIGNAL_KEYWORDS.get(phase, ())
    matched = [kw for kw in keywords if _keyword_matches(kw, lower)]

    if len(words) < 6:
        return (
            2,
            ["Attempted to address the prompt concisely"],
            [f"Expand on concrete {phase.replace('_', ' ')} details and trade-offs"],
        )

    score = 3
    if len(words) >= 20 and len(matched) >= 2:
        score = 4
    if len(words) >= 35 and len(matched) >= 3:
        score = 5

    strengths = (
        [f"Addressed key {phase.replace('_', ' ')} concepts ({', '.join(matched[:3])})"]
        if matched
        else [f"Provided a structured response for {phase.replace('_', ' ')}"]
    )
    missing = [kw for kw in keywords if kw not in matched][:2]
    growth_areas = (
        [f"Consider discussing {', '.join(missing)} explicitly"] if missing and score < 5 else []
    )
    return score, strengths, growth_areas


def run_mock_simulation(
    scenario_id: str = "rate-limiter",
    candidate_name: str = "Jordan Smith",
    output_dir: str | pathlib.Path | None = None,
) -> dict[str, Any]:
    """Run a strictly offline simulated candidate interview and produce all deliverables."""
    resolved_out = (
        pathlib.Path(output_dir).resolve()
        if output_dir is not None
        else (pathlib.Path.cwd() / "outputs").resolve()
    )
    scenario = load_scenario(scenario_id)
    canonical_id = str(scenario["scenario_id"])

    print("=" * 70)
    print(f" VoiceMock Interview Simulation: {canonical_id}")
    print(f" Candidate: {candidate_name} | Mode: Deterministic Offline Mock")
    print("=" * 70)
    print(f"\n[Scenario Loaded] {scenario['title']} ({scenario['domain']})")
    print(f"Prompt: {scenario['problem_statement']}\n")

    ctx = SessionContext()
    answers = SAMPLE_CANDIDATE_ANSWERS.get(canonical_id)
    if answers is None:
        raise ValueError(f"No mock answers registered for scenario '{canonical_id}'.")

    for idx, item in enumerate(answers, start=1):
        phase = str(item["phase"])
        cat = str(item["category"])
        print(f"--- [Phase {idx}/4: {phase.upper()}] ({cat.title()}) ---")
        print(f"Interviewer : {item['question']}")
        print(f"Candidate   : {str(item['answer'])[:120]}...")

        args: dict[str, Any] = {
            "phase": phase,
            "category": cat,
            "score": item["expected_score"],
            "criterion": f"Phase {idx} Technical Assessment",
            "justification": f"Demonstrated {cat} competency during {phase}.",
            "strengths": item["strengths"],
            "growth_areas": item["growth_areas"],
        }
        validate_rubric_score_callback(evaluate_candidate_response, args, ctx)

        eval_resp = evaluate_candidate_response(
            phase=args["phase"],
            category=args["category"],
            score=args["score"],
            criterion=args["criterion"],
            justification=args["justification"],
            strengths=args["strengths"],
            growth_areas=args["growth_areas"],
            tool_context=ctx,
        )
        inject_rubric_audit_callback(evaluate_candidate_response, args, ctx, eval_resp)
        print(
            f">> [Silent Rubric Evaluator] Awarded {eval_resp['score']}/5 | "
            f"Current Avg: {eval_resp['cumulative_average']}/5.0\n"
        )

    print(">> Generating Evaluation Scorecard and Reports...")
    rep_res = save_candidate_evaluation_report(
        candidate_name=candidate_name,
        scenario_id=canonical_id,
        scenario_title=scenario["title"],
        output_dir=str(resolved_out),
        evaluator_engine="Deterministic Offline Mock",
        tool_context=ctx,
    )
    print(f"   [Report MD] {rep_res['markdown_path']}")
    print(f"   [Report JSON] {rep_res['json_path']}")
    print(
        f"   [Overall Score] {rep_res['overall_score']:.2f} / 5.00 -> "
        f"{rep_res['hire_recommendation']}"
    )

    print("\n>> Synthesizing 2-Speaker Hiring Calibration Audio Debrief (Offline Mock)...")
    debrief_script = build_debrief_script(
        candidate_name=candidate_name,
        scenario_title=scenario["title"],
        overall_score=float(rep_res["overall_score"]),
        hire_recommendation=str(rep_res["hire_recommendation"]),
        key_strengths=rep_res.get("key_strengths"),
        priority_improvements=rep_res.get("priority_improvements"),
    )
    audio_res = synthesize_debrief_audio(
        dialogue_script=debrief_script,
        output_filename="interview_debrief.wav",
        output_dir=str(resolved_out),
        force_mock=True,
    )
    print(f"   [Audio Path] {audio_res['audio_path']}")
    print(f"   [Engine Mode] {audio_res['engine_mode']} ({audio_res['byte_size']} bytes)")

    print("\n" + "=" * 70)
    print(f" Simulation Complete! Artifacts saved to {resolved_out}")
    print("=" * 70)
    return {
        "evaluation": rep_res,
        "audio": audio_res,
        "debrief_script": debrief_script,
    }


def run_interactive_session(
    scenario_id: str = "rate-limiter",
    candidate_name: str = "Candidate",
    output_dir: str | pathlib.Path | None = None,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Run a turn-by-turn interactive terminal interview across all 4 phases."""
    resolved_out = (
        pathlib.Path(output_dir).resolve()
        if output_dir is not None
        else (pathlib.Path.cwd() / "outputs").resolve()
    )
    scenario = load_scenario(scenario_id)
    canonical_id = str(scenario["scenario_id"])
    ctx = SessionContext()

    print_fn("=" * 70)
    print_fn(f" VoiceMock Interactive Terminal Interview: {scenario['title']}")
    print_fn(f" Candidate: {candidate_name} | Tip: use `adk web` for live microphone audio")
    print_fn("=" * 70)
    print_fn(f"\nProblem Statement: {scenario['problem_statement']}\n")

    suggested: dict[str, list[str]] = scenario.get("suggested_questions", {})

    for idx, (phase, category) in enumerate(_INTERACTIVE_PHASES, start=1):
        phase_questions = suggested.get(phase) or [
            f"Walk me through your approach for {phase.replace('_', ' ')}."
        ]
        question = phase_questions[0]
        print_fn(f"--- [Phase {idx}/4: {phase.upper()}] ---")
        print_fn(f"Interviewer: {question}")
        try:
            answer = input_fn("Your answer> ").strip()
        except EOFError:
            print_fn("\n>> Input stream closed; ending interactive session early.")
            answer = ""

        score, strengths, growth_areas = _heuristic_score_answer(phase, answer)
        justification = answer[:180] if answer else "No response provided for this phase."
        args: dict[str, Any] = {
            "phase": phase,
            "category": category,
            "score": score,
            "criterion": f"Phase {idx}: {phase.replace('_', ' ').title()}",
            "justification": justification,
            "strengths": strengths,
            "growth_areas": growth_areas,
        }
        validate_rubric_score_callback(evaluate_candidate_response, args, ctx)
        eval_resp = evaluate_candidate_response(
            phase=args["phase"],
            category=args["category"],
            score=args["score"],
            criterion=args["criterion"],
            justification=args["justification"],
            strengths=args["strengths"],
            growth_areas=args["growth_areas"],
            tool_context=ctx,
        )
        inject_rubric_audit_callback(evaluate_candidate_response, args, ctx, eval_resp)
        print_fn(f">> Recorded phase {idx}/4 evaluation.\n")

    rep_res = save_candidate_evaluation_report(
        candidate_name=candidate_name,
        scenario_id=canonical_id,
        scenario_title=scenario["title"],
        output_dir=str(resolved_out),
        evaluator_engine="Interactive Terminal (Heuristic Rubric)",
        tool_context=ctx,
    )
    debrief_script = build_debrief_script(
        candidate_name=candidate_name,
        scenario_title=scenario["title"],
        overall_score=float(rep_res["overall_score"]),
        hire_recommendation=str(rep_res["hire_recommendation"]),
        key_strengths=rep_res.get("key_strengths"),
        priority_improvements=rep_res.get("priority_improvements"),
    )
    audio_res = synthesize_debrief_audio(
        dialogue_script=debrief_script,
        output_filename="interview_debrief.wav",
        output_dir=str(resolved_out),
        force_mock=True,
    )
    print_fn(
        f"Session complete! Rating: {rep_res['overall_score']:.2f}/5.00 "
        f"({rep_res['hire_recommendation']}). Artifacts saved to {resolved_out}"
    )
    return {
        "evaluation": rep_res,
        "audio": audio_res,
        "debrief_script": debrief_script,
    }


def run_live_gemini_test(
    scenario_id: str = "rate-limiter",
    candidate_name: str = "Elena Rostova",
    output_dir: str | pathlib.Path | None = None,
) -> dict[str, Any]:
    """Execute live verification using GEMINI_API_KEY for LLM grading and multi-speaker TTS."""
    load_dotenv(find_dotenv())
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("No GEMINI_API_KEY found in environment or .env file.")

    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:  # pragma: no cover - optional dependency guard
        raise RuntimeError(
            "google-genai is required for --mode live-eval. Install with: "
            'pip install "voice-interview-coach[adk]"'
        ) from exc

    resolved_out = (
        pathlib.Path(output_dir).resolve()
        if output_dir is not None
        else (pathlib.Path.cwd() / "outputs").resolve()
    )
    resolved_out.mkdir(parents=True, exist_ok=True)

    print("=" * 70)
    print(" LIVE GEMINI API VALIDATION: VoiceMock Pipeline")
    print(" Credentials : GEMINI_API_KEY detected")
    print(f" Target LLM  : {DEBRIEF_AGENT_MODEL}")
    print(f" Target TTS  : {TTS_MODEL}")
    print("=" * 70)

    client = genai.Client(api_key=api_key)
    scenario = load_scenario(scenario_id)
    canonical_id = str(scenario["scenario_id"])

    print(f"\n[Step 1/2] Invoking {DEBRIEF_AGENT_MODEL} for structured rubric assessment...")
    answers = SAMPLE_CANDIDATE_ANSWERS.get(canonical_id)
    if answers is None:
        raise ValueError(f"No sample answers registered for scenario '{canonical_id}'.")
    interview_transcript = "".join(
        f"Phase: {item['phase']}\nQuestion: {item['question']}\nCandidate: {item['answer']}\n\n"
        for item in answers
    )

    eval_prompt = (
        f"You are VoiceMock, an expert System Design interviewer evaluating {candidate_name} "
        f"for the scenario: {scenario['title']}.\n"
        "Review the candidate interview transcript below. Grade their performance across the "
        "4 phases and return a valid CandidateEvaluation schema adhering strictly to score "
        "guidelines.\n\n"
        f"--- CANDIDATE TRANSCRIPT ---\n{interview_transcript}"
    )

    t0 = time.time()
    response = client.models.generate_content(
        model=DEBRIEF_AGENT_MODEL,
        contents=eval_prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=CandidateEvaluation,
            temperature=0.2,
        ),
    )
    llm_latency = time.time() - t0
    print(f"   [OK] Gemini LLM responded in {llm_latency:.2f}s")

    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, CandidateEvaluation):
        evaluation = parsed
    else:
        raw_text = (response.text or "").strip()
        if not raw_text:
            raise RuntimeError("Gemini LLM returned an empty response body.")
        evaluation = CandidateEvaluation.model_validate_json(raw_text)
    print(f"   [OK] Extracted Candidate: {evaluation.candidate_name}")
    print(
        f"   [OK] Overall Score: {evaluation.overall_score:.2f} / 5.00 "
        f"({evaluation.hire_recommendation.value})"
    )

    md_path = resolved_out / "candidate_evaluation_report.md"
    json_path = resolved_out / "evaluation_scorecard.json"
    md_path.write_text(
        format_evaluation_markdown(
            evaluation, evaluator_engine=f"Gemini API ({DEBRIEF_AGENT_MODEL})"
        ),
        encoding="utf-8",
    )
    json_path.write_text(evaluation.model_dump_json(indent=2), encoding="utf-8")
    print(f"   [OK] Saved {md_path} and {json_path}")

    print(f"\n[Step 2/2] Invoking {TTS_MODEL} for 2-speaker audio synthesis...")
    debrief_dialogue = build_debrief_script(
        candidate_name=evaluation.candidate_name,
        scenario_title=scenario["title"],
        overall_score=evaluation.overall_score,
        hire_recommendation=evaluation.hire_recommendation.value,
        key_strengths=evaluation.key_strengths,
        priority_improvements=evaluation.priority_improvements,
    )

    t1 = time.time()
    tts_result = synthesize_debrief_audio(
        dialogue_script=debrief_dialogue,
        output_filename="interview_debrief.wav",
        output_dir=str(resolved_out),
        force_mock=False,
    )
    tts_latency = time.time() - t1
    print(f"   [OK] Gemini TTS synthesized in {tts_latency:.2f}s")
    print(f"   [OK] Engine Mode: {tts_result['engine_mode']}")
    print(f"   [OK] Audio File : {tts_result['audio_path']} ({tts_result['byte_size']:,} bytes)")

    print("\n" + "=" * 70)
    print(" Live Gemini API End-to-End Test PASSED!")
    print(
        f" Total roundtrip: {llm_latency + tts_latency:.2f}s | Engine: {tts_result['engine_mode']}"
    )
    print("=" * 70)

    return {
        "evaluation": evaluation.model_dump(),
        "tts_result": tts_result,
        "llm_latency": llm_latency,
        "tts_latency": tts_latency,
    }


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser for ``voicemock``."""
    parser = argparse.ArgumentParser(
        prog="voicemock",
        description="VoiceMock: Live Technical Interviewer & Coach CLI",
    )
    parser.add_argument(
        "--mode",
        choices=["mock", "live-eval", "interactive"],
        default="mock",
        help="Execution mode (default: mock)",
    )
    parser.add_argument(
        "--scenario",
        default="rate-limiter",
        help="System Design scenario ID (e.g. rate-limiter, url-shortener, notification-service)",
    )
    parser.add_argument(
        "--candidate",
        default="Jordan Smith",
        help="Name of candidate (default: Jordan Smith)",
    )
    parser.add_argument(
        "--output-dir",
        default="outputs",
        help="Directory for generated reports and debrief audio (default: outputs)",
    )
    parser.add_argument(
        "--list-scenarios",
        action="store_true",
        help="List all available system design scenarios and exit",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for ``voicemock``."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_scenarios:
        for item in list_available_scenarios():
            print(f"{item['scenario_id']:22s} | {item['title']} ({item['domain']})")
        return 0

    try:
        if args.mode == "mock":
            run_mock_simulation(
                scenario_id=args.scenario,
                candidate_name=args.candidate,
                output_dir=args.output_dir,
            )
        elif args.mode == "live-eval":
            run_live_gemini_test(
                scenario_id=args.scenario,
                candidate_name=args.candidate,
                output_dir=args.output_dir,
            )
        elif args.mode == "interactive":
            run_interactive_session(
                scenario_id=args.scenario,
                candidate_name=args.candidate,
                output_dir=args.output_dir,
            )
    except ValueError as err:
        print(f"[Error] {err}", file=sys.stderr)
        return 2
    except RuntimeError as err:
        print(f"[Error] {err}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n[Interrupted] Session cancelled.", file=sys.stderr)
        return 130

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
