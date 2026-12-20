"""Progression evaluation logic, goal trigger checks, and hybrid exam grading."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.engine.llm_helper import call_llm_batch

from .exam_toolbox import (
    _parse_json_object,
    parse_structured_submission,
    render_exam_markdown,
    score_objective_questions,
)
from .planner import format_plan_roadmap_markdown, get_active_step, get_active_subphase

logger = logging.getLogger(__name__)

_ACCEPT_RE = re.compile(
    r"\b(yes|yeah|yep|yup|sure|ok|okay|ready|let'?s\s+(do|go|start|begin)|start(\s+the)?\s+(exam|test)|"
    r"take(\s+the)?\s+(exam|test)|i'?m\s+ready|go\s+ahead|si|sí|vamos|listo|lista|dale|hacer\s+el\s+test|"
    r"tak|jasne|dawaj|zr[oó]bmy\s+test|chc[ęe]\s+(?:zrobi[ćc]\s+)?test|test\s+poziomuj[ąa]cy|test\s+umiejscowieniowy)\b",
    re.IGNORECASE,
)
_DECLINE_RE = re.compile(
    r"\b(no|nope|nah|not\s+yet|later|maybe\s+later|skip|postpone|wait|practice\s+more|"
    r"start\s+(?:directly\s+)?(?:at|from)\s+[a-z0-9]+|not\s+ready|"
    r"todav[ií]a\s+no|despu[eé]s|ahora\s+no|omitir|empezar\s+(?:directamente\s+)?en\s+[a-z0-9]+|"
    r"nie|p[oó][zź]niej|pomi[ńn]|zacznij(?:my)?\s+(?:od\s+razu\s+)?od\b|start\s+od\b)\b",
    re.IGNORECASE,
)
_ON_DEMAND_RE = re.compile(
    r"\b(take\s+(a|the)\s+(exam|test|quiz)|start\s+(a|the)\s+(exam|test)|test\s+my\s+level|"
    r"check\s+my\s+level|give\s+me\s+(an?|the)\s+(exam|test)|hacer\s+el\s+examen|quiero\s+hacer\s+un\s+examen)\b",
    re.IGNORECASE,
)
_CANCEL_EXAM_RE = re.compile(
    r"\b(cancel\s+(the\s+)?(exam|test|quiz)|stop\s+(the\s+)?(exam|test|quiz)|abort\s+(the\s+)?(exam|test|quiz)|"
    r"quit\s+(the\s+)?(exam|test|quiz)|cancelar\s+(el\s+)?examen)\b",
    re.IGNORECASE,
)
_CANCEL_EXAM_ID_RE = re.compile(
    r"\b(?:cancel\s+(?:the\s+)?(?:exam|test|quiz)|cancelar\s+(?:el\s+)?examen)\s+"
    r"((?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{3,})\b",
    re.IGNORECASE,
)
_PRACTICE_QUIZ_RE = re.compile(
    r"\b(?:quiz\s+me|give\s+me\s+(?:a\s+|another\s+|some\s+|the\s+)?(?:quick\s+|short\s+|practice\s+|extra\s+|more\s+)?(?:quiz|exercises?|drill)|"
    r"(?:another|more|extra|new|practice|quick|short)\s+(?:quiz|exercise|exercises|drill|drills)|"
    r"let'?s\s+(?:do\s+)?(?:a\s+)?(?:quick\s+|short\s+)?(?:quiz|drill)|"
    r"practice\s+(?:quiz|exercise|exercises|drill)|drill\s+me|"
    r"test\s+me\s+(?:on|with)\s+(?!this\s+step|the\s+current\s+step)|"
    r"sprawdz\s+mnie|daj\s+mi\s+(?:krotki\s+|szybki\s+|jeszcze\s+)?(?:quiz|test|[ćc]wiczeni)|"
    r"zr[oó]b\s+mi\s+quiz|(?:jeszcze|wi[eę]cej)\s+[ćc]wicze[nń]|"
    r"hazme\s+un\s+(?:quiz|test)|practiquemos|dame\s+un\s+(?:quiz|ejercicio)|m[aá]s\s+ejercicios)\b",
    re.IGNORECASE,
)


def detect_on_demand_test_request(user_text: str) -> bool:
    return bool(_ON_DEMAND_RE.search(user_text or ""))


def detect_exam_cancel_request(user_text: str) -> bool:
    return bool(_CANCEL_EXAM_RE.search(user_text or ""))


def extract_cancel_exam_id(user_text: str) -> Optional[str]:
    m = _CANCEL_EXAM_ID_RE.search(user_text or "")
    return m.group(1).strip() if m else None


def detect_practice_quiz_request(user_text: str) -> bool:
    """Detect explicit requests for an additional/standalone interactive practice quiz or exercises."""
    text = (user_text or "").strip()
    if not text or "[OPENPIPE_EXAM_SUBMISSION]" in text:
        return False
    return bool(_PRACTICE_QUIZ_RE.search(text))


def resolve_stage_advancement_mode(stage: Dict[str, Any], default_mode: str) -> str:
    mode = str(stage.get("advancement_mode") or "inherit").strip()
    if mode in ("ai_evaluation", "test_gated", "manual_only"):
        return mode
    return default_mode if default_mode in ("ai_evaluation", "test_gated") else "test_gated"


def _elapsed_minutes(since: Optional[datetime], now: Optional[datetime] = None) -> float:
    if since is None:
        return 0.0
    ref = now or datetime.now(timezone.utc)
    dt = since if since.tzinfo is not None else since.replace(tzinfo=timezone.utc)
    return max(0.0, (ref - dt).total_seconds() / 60.0)


def check_goal_satisfied(
    *,
    config: Dict[str, Any],
    stage: Dict[str, Any],
    readiness_score: int,
    completed_milestones: List[str],
    turns_in_stage: int,
    stage_entered_at: Optional[datetime],
    now: Optional[datetime] = None,
) -> Tuple[bool, str]:
    """Check whether the progression goal for the current stage is satisfied."""
    trigger_mode = str(config.get("goal_trigger_mode") or "ai_and_minimum_pacing").strip()
    threshold = max(1, min(100, int(config.get("advancement_threshold") or 85)))
    require_all = bool(config.get("require_all_milestones", True))

    stage_milestones = [m.strip() for m in (stage.get("milestones") or []) if m.strip()]
    completed_lower = {m.strip().lower() for m in (completed_milestones or [])}
    milestones_ok = (not require_all) or (not stage_milestones) or all(m.lower() in completed_lower for m in stage_milestones)
    ai_ok = readiness_score >= threshold and milestones_ok

    min_turns = max(int(stage.get("min_turns") or 0), int(config.get("goal_turns_in_stage") or 0) if trigger_mode == "fixed_turns" else int(stage.get("min_turns") or 0))
    min_minutes = max(int(stage.get("min_minutes") or 0), int(config.get("goal_minutes_in_stage") or 0) if trigger_mode == "fixed_time" else int(stage.get("min_minutes") or 0))
    elapsed_min = _elapsed_minutes(stage_entered_at, now=now)

    if trigger_mode == "fixed_turns":
        target_turns = max(1, int(config.get("goal_turns_in_stage") or stage.get("min_turns") or 5))
        return (turns_in_stage >= target_turns, f"turns={turns_in_stage}/{target_turns}")

    if trigger_mode == "fixed_time":
        target_min = max(1, int(config.get("goal_minutes_in_stage") or stage.get("min_minutes") or 15))
        return (elapsed_min >= target_min, f"elapsed={elapsed_min:.1f}/{target_min}m")

    if trigger_mode == "ai_readiness":
        return (ai_ok, f"readiness={readiness_score}/{threshold}, milestones_ok={milestones_ok}")

    # Default: ai_and_minimum_pacing
    pacing_ok = turns_in_stage >= min_turns and elapsed_min >= min_minutes
    return (ai_ok and pacing_ok, f"readiness={readiness_score}/{threshold}, milestones_ok={milestones_ok}, pacing_ok={pacing_ok}")


async def classify_test_proposal_reply(
    *,
    user_text: str,
    provider_id: str,
    failover_provider_id: Optional[str],
) -> str:
    """Classify reply to an exam proposal as 'accept', 'decline', or 'other'."""
    text = (user_text or "").strip()
    if not text:
        return "other"
    has_accept = bool(_ACCEPT_RE.search(text))
    has_decline = bool(_DECLINE_RE.search(text))
    if has_decline and not has_accept:
        return "decline"
    if has_accept and not has_decline:
        return "accept"

    if not provider_id:
        return "accept" if has_accept else "decline"

    try:
        raw = (
            await call_llm_batch(
                primary_provider_id=provider_id,
                failover_provider_id=failover_provider_id,
                system_prompt=(
                    "The assistant just asked if the user wants to take a level/milestone exam now. "
                    "Classify the user's reply as STRICT JSON: {\"intent\": \"accept\" | \"decline\" | \"other\"}."
                ),
                user_text=text[:500],
                temperature=0.0,
                max_tokens=40,
                response_format_mode="json_object",
            )
            or ""
        )
        intent = str(_parse_json_object(raw).get("intent") or "other").strip().lower()
        return intent if intent in ("accept", "decline", "other") else "other"
    except Exception as exc:
        logger.debug("Proposal reply classifier failed: %s", exc)
        return "other"


async def evaluate_intermediate_progress(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    stages: List[Dict[str, Any]],
    current_idx: int,
    readiness_score: int,
    completed_milestones: List[str],
    evaluation_rules: str,
    transcript: str,
    working_summary: str,
    active_step: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Compare recent chats against written stage rules, milestones, and active plan step."""
    if not provider_id:
        return None

    current_stage = stages[current_idx]
    next_stage = stages[current_idx + 1] if current_idx + 1 < len(stages) else None
    prev_stage = stages[current_idx - 1] if current_idx > 0 else None

    ladder_overview = "\n".join(
        f"- {s['id']} ({s['label']}): {s.get('criteria', '')}" for s in stages
    )
    step_block = ""
    if active_step:
        sp = get_active_subphase(active_step)
        achs_json = json.dumps(
            [
                {"id": a["id"], "title": a["title"], "target_items": a.get("target_items", []), "unlocked": a.get("unlocked", False)}
                for a in (active_step.get("achievements") or [])
            ],
            ensure_ascii=False,
        )
        step_block = (
            f"\nACTIVE PLAN STEP #{active_step['index']}: {active_step['title']}\n"
            f"STEP INTERNAL STAGE: {active_step.get('step_mode', 'checking')}\n"
            + (f"ACTIVE TEACHING SUB-PHASE #{sp['index']}: {sp['title']} ({sp.get('teaching_points', '')})\n" if sp else "")
            + f"STEP ACHIEVEMENTS: {achs_json}\n"
            f"STEP CRITERIA: {active_step.get('criteria', '')}\n"
            f"STEP MASTERY SO FAR: {active_step.get('mastery_score', 0)}/100\n"
        )
    sys_prompt = """\
You are an objective progression evaluator. Compare the user's recent conversation history against the written stage rules, milestones, active step, teaching sub-phase, and step achievements.
Return STRICT JSON ONLY (no markdown fences):
{
  "readiness_score": <integer 0-100 representing readiness to advance from current stage to next stage>,
  "completed_milestones": [<subset of the current stage's exact milestone strings that have been clearly demonstrated>],
  "active_step_mastery": <integer 0-100 for the current active plan step>,
  "active_step_completed": <boolean true if the user has demonstrated the active step's completion criteria during checking/practice>,
  "user_has_open_question": <boolean true if the user asked a clarifying question about the topic or expressed confusion this turn>,
  "subphase_ready_to_advance": <boolean true when in 'teaching' mode, the current sub-phase material has been explained, and the user understood/acknowledged without an open question>,
  "unlocked_achievement_ids": [<list of step achievement 'id' strings that the user clearly demonstrated using accurately>],
  "decision": "stay" | "ready_to_advance" | "demote",
  "demonstrated_stage_id": "<stage id best matching the user's demonstrated performance>",
  "confidence": <float 0.0-1.0>,
  "strengths": [<up to 3 short strings>],
  "weak_areas": [<up to 3 short strings>],
  "reasoning": "<1-2 concise sentences>"
}
Rules:
- Preserve previously completed milestones unless clear evidence contradicts them.
- While STEP INTERNAL STAGE is 'teaching', do NOT mark active_step_completed=true yet (teaching comes first, checking comes second!). Instead set subphase_ready_to_advance=true once the lesson part is presented and understood without open questions.
- Increase readiness_score gradually based on genuine evidence; do not jump to 100 on a single trivial greeting.
- Only return decision="demote" if performance is clearly and consistently below the current stage standard.
"""
    user_payload = (
        f"PROGRESSION LADDER:\n{ladder_overview}\n\n"
        f"CURRENT STAGE: {current_stage['id']} ({current_stage['label']})\n"
        f"CURRENT CRITERIA: {current_stage.get('criteria', '')}\n"
        f"CURRENT MILESTONES: {json.dumps(current_stage.get('milestones') or [], ensure_ascii=False)}\n"
        f"PREVIOUSLY COMPLETED MILESTONES: {json.dumps(completed_milestones or [], ensure_ascii=False)}\n"
        f"CURRENT READINESS SCORE: {readiness_score}/100\n"
        f"NEXT STAGE: {next_stage['id'] if next_stage else '(final stage)'}\n"
        f"PREVIOUS STAGE: {prev_stage['id'] if prev_stage else '(first stage)'}\n"
        f"{step_block}"
        f"GLOBAL EVALUATION RULES:\n{evaluation_rules}\n\n"
        f"EARLIER SUMMARY:\n{working_summary or '(none)'}\n\n"
        f"RECENT CONVERSATION:\n{transcript[-3500:]}"
    )

    try:
        raw = (
            await call_llm_batch(
                primary_provider_id=provider_id,
                failover_provider_id=failover_provider_id,
                system_prompt=sys_prompt,
                user_text=user_payload,
                temperature=0.1,
                max_tokens=1500,
                response_format_mode="json_object",
            )
            or ""
        )
        parsed = _parse_json_object(raw)
        if not parsed:
            return None
        score = max(0, min(100, int(parsed.get("readiness_score", readiness_score))))
        stage_ms = current_stage.get("milestones") or []
        valid_ms_map = {m.lower(): m for m in stage_ms}
        raw_ms = parsed.get("completed_milestones") or []
        merged_ms: List[str] = list(completed_milestones or [])
        if isinstance(raw_ms, list):
            for item in raw_ms:
                canon = valid_ms_map.get(str(item).strip().lower())
                if canon and canon not in merged_ms:
                    merged_ms.append(canon)
        decision = str(parsed.get("decision") or "stay").strip().lower()
        if decision not in ("stay", "ready_to_advance", "demote"):
            decision = "stay"
        return {
            "readiness_score": score,
            "completed_milestones": merged_ms,
            "active_step_mastery": max(0, min(100, int(parsed.get("active_step_mastery") or 0))),
            "active_step_completed": bool(parsed.get("active_step_completed", False)),
            "user_has_open_question": bool(parsed.get("user_has_open_question", False)),
            "subphase_ready_to_advance": bool(parsed.get("subphase_ready_to_advance", False)),
            "unlocked_achievement_ids": [
                str(x).strip() for x in (parsed.get("unlocked_achievement_ids") or []) if str(x).strip()
            ],
            "decision": decision,
            "demonstrated_stage_id": str(parsed.get("demonstrated_stage_id") or current_stage["id"]).strip(),
            "confidence": float(parsed.get("confidence") or 0.7),
            "strengths": [str(x) for x in (parsed.get("strengths") or [])[:4]],
            "weak_areas": [str(x) for x in (parsed.get("weak_areas") or [])[:4]],
            "reasoning": str(parsed.get("reasoning") or "").strip(),
        }
    except Exception as exc:
        logger.warning("Intermediate progression evaluation failed: %s", exc)
        return None


async def grade_exam_submission(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    exam: Dict[str, Any],
    user_text: str,
    stages: List[Dict[str, Any]],
    current_idx: int,
    config: Dict[str, Any],
    explanation_language: str = "English",
    ignore_accents: bool = False,
    client_mode: str = "openai_api",
) -> Dict[str, Any]:
    """Hybrid deterministic + AI grading returning authoritative score, verdict, and item breakdown."""
    current_stage = stages[current_idx]
    next_stage = stages[current_idx + 1] if current_idx + 1 < len(stages) else None
    prev_stage = stages[current_idx - 1] if current_idx > 0 else None

    pass_score = max(1, min(100, int(config.get("test_pass_score") or 75)))
    allow_demotion = bool(config.get("allow_demotion", True))
    demote_below = max(0, min(pass_score - 1, int(config.get("demote_below_score") or 35)))
    allow_jump = bool(config.get("allow_multi_stage_jump", False))

    structured = parse_structured_submission(user_text)
    breakdown: List[Dict[str, Any]] = []
    weak_areas: List[str] = []
    feedback_summary = ""
    recommended_stage_id = next_stage["id"] if next_stage else current_stage["id"]

    if structured is not None:
        # Hybrid path: deterministically score all objective questions first!
        obj_scored, subj_items = score_objective_questions(exam, structured)
        breakdown.extend(obj_scored)

        if subj_items and provider_id:
            llm_subj = await _grade_subjective_items_with_llm(
                provider_id=provider_id,
                failover_provider_id=failover_provider_id,
                current_stage=current_stage,
                next_stage=next_stage or current_stage,
                subj_items=subj_items,
                explanation_language=explanation_language,
                ignore_accents=ignore_accents,
            )
            breakdown.extend(llm_subj.get("items") or [])
            weak_areas.extend(llm_subj.get("weak_areas") or [])
            feedback_summary = llm_subj.get("feedback_summary") or ""
        elif subj_items:
            for item in subj_items:
                answered = bool(item.get("user_answer"))
                earned = item["max_points"] if answered else 0
                breakdown.append(
                    {
                        "id": item["id"],
                        "type": item["type"],
                        "prompt": item["prompt"],
                        "earned_points": earned,
                        "max_points": item["max_points"],
                        "correct": answered,
                        "user_answer": item.get("user_answer", ""),
                        "expected_answer": item.get("sample_answer", ""),
                        "note": "Recorded response." if answered else "No answer provided.",
                    }
                )

        total_max = sum(max(1, int(b.get("max_points") or 10)) for b in breakdown) or 1
        total_earned = sum(max(0, int(b.get("earned_points") or 0)) for b in breakdown)
        score = max(0, min(100, round((total_earned / total_max) * 100)))

        if not weak_areas:
            weak_areas = [b["prompt"][:80] for b in breakdown if not b.get("correct")][:3]
        if not feedback_summary:
            correct_cnt = sum(1 for b in breakdown if b.get("correct"))
            feedback_summary = f"Scored {score}/100 ({correct_cnt}/{len(breakdown)} items fully correct)."

    else:
        # Plain-text submission path (e.g. external OpenAI client like Open WebUI / curl)
        llm_res = await _grade_plaintext_exam_with_llm(
            provider_id=provider_id,
            failover_provider_id=failover_provider_id,
            exam=exam,
            user_text=user_text,
            current_stage=current_stage,
            next_stage=next_stage or current_stage,
            evaluation_rules=str(config.get("evaluation_rules") or ""),
            explanation_language=explanation_language,
            ignore_accents=ignore_accents,
        )
        score = max(0, min(100, int(llm_res.get("score") or 0)))
        breakdown = llm_res.get("question_breakdown") or []
        weak_areas = llm_res.get("weak_areas") or []
        feedback_summary = llm_res.get("feedback_summary") or f"Exam graded at {score}/100."
        if llm_res.get("recommended_stage_id"):
            recommended_stage_id = str(llm_res["recommended_stage_id"])

    # Authoritative level decision
    if score >= pass_score and next_stage is not None:
        verdict = "promote"
        target_stage = next_stage
        if allow_jump and recommended_stage_id:
            for cand_idx, cand in enumerate(stages):
                if cand["id"] == recommended_stage_id and cand_idx > current_idx:
                    target_stage = cand
                    break
        new_stage_id = target_stage["id"]
        new_stage_label = target_stage["label"]
    elif allow_demotion and score < demote_below and prev_stage is not None:
        verdict = "demote"
        new_stage_id = prev_stage["id"]
        new_stage_label = prev_stage["label"]
    else:
        verdict = "stay"
        new_stage_id = current_stage["id"]
        new_stage_label = current_stage["label"]

    return {
        "exam_id": exam.get("exam_id"),
        "exam_title": exam.get("title", "Assessment Exam"),
        "score": score,
        "pass_score": pass_score,
        "verdict": verdict,  # promote | stay | demote
        "previous_stage_id": current_stage["id"],
        "previous_stage_label": current_stage["label"],
        "new_stage_id": new_stage_id,
        "new_stage_label": new_stage_label,
        "feedback_summary": feedback_summary,
        "weak_areas": weak_areas[:4],
        "question_breakdown": breakdown,
        "graded_at": datetime.now(timezone.utc).isoformat(),
    }


async def _grade_subjective_items_with_llm(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    current_stage: Dict[str, Any],
    next_stage: Dict[str, Any],
    subj_items: List[Dict[str, Any]],
    explanation_language: str = "English",
    ignore_accents: bool = False,
    client_mode: str = "openai_api",
) -> Dict[str, Any]:
    exp_lang = (explanation_language or "English").strip() or "English"
    accent_rule = (
        "\n- Ignore minor missing accents (á, é, í, ó, ú, ñ) and inverted ¿/¡ punctuation."
        if ignore_accents
        else ""
    )
    sys_prompt = f"""\
You are an authoritative exam grader for open-ended questions.
IMPORTANT: Write ALL item "note" explanations, "weak_areas", and "feedback_summary" STRICTLY in {exp_lang}!{accent_rule}
Return STRICT JSON ONLY:
{{
  "items": [
    {{"id": "q1", "earned_points": 18, "max_points": 20, "correct": true, "note": "Concise feedback in {exp_lang}"}}
  ],
  "weak_areas": ["..."],
  "feedback_summary": "1-2 concise sentences in {exp_lang}"
}}
"""
    payload = json.dumps(
        {
            "current_stage": current_stage["label"],
            "target_stage": next_stage["label"],
            "criteria": current_stage.get("criteria", ""),
            "questions": subj_items,
        },
        ensure_ascii=False,
    )
    try:
        raw = (
            await call_llm_batch(
                primary_provider_id=provider_id,
                failover_provider_id=failover_provider_id,
                system_prompt=sys_prompt,
                user_text=payload,
                temperature=0.0,
                max_tokens=1800,
                response_format_mode="json_object",
            )
            or ""
        )
        parsed = _parse_json_object(raw)
        by_id = {str(it.get("id")): it for it in (parsed.get("items") or []) if isinstance(it, dict)}
        out_items = []
        for s in subj_items:
            g = by_id.get(s["id"], {})
            mp = s["max_points"]
            ep = max(0, min(mp, int(g.get("earned_points", mp // 2 if s["user_answer"] else 0))))
            out_items.append(
                {
                    "id": s["id"],
                    "type": s["type"],
                    "prompt": s["prompt"],
                    "earned_points": ep,
                    "max_points": mp,
                    "correct": bool(g.get("correct", ep >= round(mp * 0.7))),
                    "user_answer": s["user_answer"],
                    "expected_answer": s.get("sample_answer", ""),
                    "note": str(g.get("note") or "").strip(),
                }
            )
        return {
            "items": out_items,
            "weak_areas": [str(x) for x in (parsed.get("weak_areas") or [])[:3]],
            "feedback_summary": str(parsed.get("feedback_summary") or "").strip(),
        }
    except Exception as exc:
        logger.warning("Subjective exam grading failed: %s", exc)
        return {"items": [], "weak_areas": [], "feedback_summary": ""}


async def _grade_plaintext_exam_with_llm(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    exam: Dict[str, Any],
    user_text: str,
    current_stage: Dict[str, Any],
    next_stage: Dict[str, Any],
    evaluation_rules: str,
    explanation_language: str = "English",
    ignore_accents: bool = False,
    client_mode: str = "openai_api",
) -> Dict[str, Any]:
    if not provider_id:
        return {"score": 50, "feedback_summary": "No evaluator LLM configured.", "question_breakdown": [], "weak_areas": []}

    exp_lang = (explanation_language or "English").strip() or "English"
    accent_rule = (
        "\nIgnore minor missing accents (á, é, í, ó, ú, ñ) and inverted ¿/¡ punctuation."
        if ignore_accents
        else ""
    )
    sys_prompt = f"""\
You are an authoritative exam grader. Grade the user's plain-text answers against the exam questions and answer keys.
IMPORTANT: Write ALL "feedback_summary", "weak_areas", and item "note" explanations STRICTLY in {exp_lang}!{accent_rule}
Return STRICT JSON ONLY:
{{
  "score": <int 0-100>,
  "recommended_stage_id": "<stage id>",
  "feedback_summary": "<1-2 concise sentences in {exp_lang}>",
  "weak_areas": ["..."],
  "question_breakdown": [
    {{"id": "q1", "prompt": "...", "correct": true, "earned_points": 25, "max_points": 25, "note": "Feedback in {exp_lang}"}}
  ]
}}
"""
    payload = (
        f"CURRENT STAGE: {current_stage['label']}\n"
        f"TARGET STAGE: {next_stage['label']}\n"
        f"GLOBAL RULES: {evaluation_rules}\n"
        f"EXAM WITH ANSWER KEYS:\n{json.dumps(exam, ensure_ascii=False)}\n\n"
        f"USER ANSWERS:\n{user_text}"
    )
    try:
        raw = (
            await call_llm_batch(
                primary_provider_id=provider_id,
                failover_provider_id=failover_provider_id,
                system_prompt=sys_prompt,
                user_text=payload,
                temperature=0.0,
                max_tokens=2200,
                response_format_mode="json_object",
            )
            or ""
        )
        return _parse_json_object(raw) or {"score": 50, "feedback_summary": "Graded.", "question_breakdown": []}
    except Exception as exc:
        logger.warning("Plaintext exam grading failed: %s", exc)
        return {"score": 50, "feedback_summary": f"Grading error: {exc}", "question_breakdown": []}


async def grade_welcome_placement_exam(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    exam: Dict[str, Any],
    user_text: str,
    stages: List[Dict[str, Any]],
    config: Dict[str, Any],
    explanation_language: str = "English",
    ignore_accents: bool = False,
    client_mode: str = "openai_api",
) -> Dict[str, Any]:
    """Grade a multi-stage Welcome Placement Test and determine the user's starting stage."""
    structured = parse_structured_submission(user_text)
    breakdown: List[Dict[str, Any]] = []
    weak_areas: List[str] = []
    strengths: List[str] = []
    feedback_summary = ""
    recommended_stage_id: Optional[str] = None

    if structured is not None:
        obj_scored, subj_items = score_objective_questions(exam, structured)
        breakdown.extend(obj_scored)
        if subj_items and provider_id:
            llm_subj = await _grade_subjective_items_with_llm(
                provider_id=provider_id,
                failover_provider_id=failover_provider_id,
                current_stage=stages[0],
                next_stage=stages[-1],
                subj_items=subj_items,
                explanation_language=explanation_language,
                ignore_accents=ignore_accents,
            )
            breakdown.extend(llm_subj.get("items") or [])
            weak_areas.extend(llm_subj.get("weak_areas") or [])
        total_max = sum(max(1, int(b.get("max_points") or 10)) for b in breakdown) or 1
        total_earned = sum(max(0, int(b.get("earned_points") or 0)) for b in breakdown)
        score = max(0, min(100, round((total_earned / total_max) * 100)))
        if not weak_areas:
            weak_areas = [b["prompt"][:80] for b in breakdown if not b.get("correct")][:3]
        if not strengths:
            strengths = [b["prompt"][:80] for b in breakdown if b.get("correct")][:3]
    else:
        llm_res = await _grade_plaintext_exam_with_llm(
            provider_id=provider_id,
            failover_provider_id=failover_provider_id,
            exam=exam,
            user_text=user_text,
            current_stage=stages[0],
            next_stage=stages[-1],
            evaluation_rules=str(config.get("evaluation_rules") or ""),
            explanation_language=explanation_language,
            ignore_accents=ignore_accents,
        )
        score = max(0, min(100, int(llm_res.get("score") or 0)))
        breakdown = llm_res.get("question_breakdown") or []
        weak_areas = llm_res.get("weak_areas") or []
        feedback_summary = llm_res.get("feedback_summary") or f"Placement test scored {score}/100."
        if llm_res.get("recommended_stage_id"):
            recommended_stage_id = str(llm_res["recommended_stage_id"]).strip()

    # Determine placed stage: honor valid LLM recommendation or map score cleanly onto stages[0..N-1]
    placed_stage = stages[0]
    if recommended_stage_id and any(s["id"] == recommended_stage_id for s in stages):
        placed_stage = next(s for s in stages if s["id"] == recommended_stage_id)
    elif len(stages) > 1:
        # Scores below 35% always place at the foundational first stage (e.g. A1).
        # Scores 35..100 distribute proportionally across stages[1..N-1].
        if score < 35:
            bucket = 0
        else:
            bucket = min(len(stages) - 1, 1 + int(((score - 35) / 65.0) * (len(stages) - 1)))
        placed_stage = stages[bucket]

    if not feedback_summary:
        correct_cnt = sum(1 for b in breakdown if b.get("correct"))
        total_cnt = len(breakdown)
        ratio = f" ({correct_cnt}/{total_cnt})" if total_cnt > 0 else ""
        if (explanation_language or "").strip().lower() == "polish":
            feedback_summary = f"Wynik testu poziomującego: {score}/100{ratio} — przydzielony poziom: {placed_stage['label']}."
        else:
            feedback_summary = f"Welcome Placement Test scored {score}/100{ratio} — starting level assessed as {placed_stage['label']}."

    return {
        "type": "welcome_placement",
        "exam_id": exam.get("exam_id"),
        "exam_title": exam.get("title", "Welcome Placement Test"),
        "score": score,
        "pass_score": 0,
        "verdict": "placed",
        "previous_stage_id": "unplaced",
        "previous_stage_label": "Unplaced",
        "new_stage_id": placed_stage["id"],
        "new_stage_label": placed_stage["label"],
        "placed_stage_id": placed_stage["id"],
        "placed_stage_label": placed_stage["label"],
        "strengths": strengths[:3],
        "weak_areas": weak_areas[:4],
        "feedback_summary": feedback_summary,
        "question_breakdown": breakdown,
        "graded_at": datetime.now(timezone.utc).isoformat(),
    }


async def grade_step_skip_exam(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    exam: Dict[str, Any],
    user_text: str,
    current_stage: Dict[str, Any],
    step: Dict[str, Any],
    config: Dict[str, Any],
    explanation_language: str = "English",
    ignore_accents: bool = False,
    client_mode: str = "openai_api",
) -> Dict[str, Any]:
    """Grade a step-scoped mini-test ('skip step with test')."""
    pass_score = max(1, min(100, int(config.get("step_test_pass_score") or 75)))
    structured = parse_structured_submission(user_text)
    breakdown: List[Dict[str, Any]] = []
    weak_areas: List[str] = []
    feedback_summary = ""

    if structured is not None:
        obj_scored, subj_items = score_objective_questions(exam, structured)
        breakdown.extend(obj_scored)
        if subj_items and provider_id:
            llm_subj = await _grade_subjective_items_with_llm(
                provider_id=provider_id,
                failover_provider_id=failover_provider_id,
                current_stage=current_stage,
                next_stage=current_stage,
                subj_items=subj_items,
                explanation_language=explanation_language,
                ignore_accents=ignore_accents,
            )
            breakdown.extend(llm_subj.get("items") or [])
            weak_areas.extend(llm_subj.get("weak_areas") or [])
            feedback_summary = llm_subj.get("feedback_summary") or ""
        total_max = sum(max(1, int(b.get("max_points") or 10)) for b in breakdown) or 1
        total_earned = sum(max(0, int(b.get("earned_points") or 0)) for b in breakdown)
        score = max(0, min(100, round((total_earned / total_max) * 100)))
        if not weak_areas:
            weak_areas = [b["prompt"][:80] for b in breakdown if not b.get("correct")][:3]
    else:
        llm_res = await _grade_plaintext_exam_with_llm(
            provider_id=provider_id,
            failover_provider_id=failover_provider_id,
            exam=exam,
            user_text=user_text,
            current_stage=current_stage,
            next_stage=current_stage,
            evaluation_rules=f"Step {step['index']} ({step['title']}): {step.get('criteria', '')}",
            explanation_language=explanation_language,
            ignore_accents=ignore_accents,
        )
        score = max(0, min(100, int(llm_res.get("score") or 0)))
        breakdown = llm_res.get("question_breakdown") or []
        weak_areas = llm_res.get("weak_areas") or []
        feedback_summary = llm_res.get("feedback_summary") or ""

    passed = score >= pass_score
    if not feedback_summary:
        feedback_summary = (
            f"Passed Step {step['index']} ({step['title']}) with {score}/100!"
            if passed
            else f"Scored {score}/100 on Step {step['index']} (need {pass_score}% to test out)."
        )

    return {
        "type": "step_test",
        "exam_id": exam.get("exam_id"),
        "exam_title": exam.get("title", f"Step {step['index']} Test-Out"),
        "score": score,
        "pass_score": pass_score,
        "passed": passed,
        "verdict": "step_passed" if passed else "step_failed",
        "step_index": int(step["index"]),
        "step_title": step["title"],
        "previous_stage_id": current_stage["id"],
        "previous_stage_label": current_stage["label"],
        "new_stage_id": current_stage["id"],
        "new_stage_label": current_stage["label"],
        "feedback_summary": feedback_summary,
        "weak_areas": weak_areas[:3],
        "question_breakdown": breakdown,
        "graded_at": datetime.now(timezone.utc).isoformat(),
    }


async def grade_practice_quiz(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    exam: Dict[str, Any],
    user_text: str,
    current_stage: Dict[str, Any],
    next_stage: Optional[Dict[str, Any]] = None,
    config: Optional[Dict[str, Any]] = None,
    explanation_language: str = "English",
    ignore_accents: bool = False,
    client_mode: str = "openai_api",
) -> Dict[str, Any]:
    """Grade a standalone interactive practice quiz without altering stage progression."""
    cfg = config or {}
    pass_score = max(1, min(100, int(cfg.get("practice_pass_score") or cfg.get("step_test_pass_score") or 70)))
    structured = parse_structured_submission(user_text)
    breakdown: List[Dict[str, Any]] = []
    weak_areas: List[str] = []
    feedback_summary = ""

    if structured is not None:
        obj_scored, subj_items = score_objective_questions(exam, structured)
        breakdown.extend(obj_scored)
        if subj_items and provider_id:
            llm_subj = await _grade_subjective_items_with_llm(
                provider_id=provider_id,
                failover_provider_id=failover_provider_id,
                current_stage=current_stage,
                next_stage=next_stage or current_stage,
                subj_items=subj_items,
                explanation_language=explanation_language,
                ignore_accents=ignore_accents,
            )
            breakdown.extend(llm_subj.get("items") or [])
            weak_areas.extend(llm_subj.get("weak_areas") or [])
            feedback_summary = llm_subj.get("feedback_summary") or ""
        elif subj_items:
            for item in subj_items:
                answered = bool(item.get("user_answer"))
                earned = item["max_points"] if answered else 0
                breakdown.append(
                    {
                        "id": item["id"],
                        "type": item["type"],
                        "prompt": item["prompt"],
                        "earned_points": earned,
                        "max_points": item["max_points"],
                        "correct": answered,
                        "user_answer": item.get("user_answer", ""),
                        "expected_answer": item.get("sample_answer", ""),
                        "note": "Recorded response." if answered else "No answer provided.",
                    }
                )
        total_max = sum(max(1, int(b.get("max_points") or 10)) for b in breakdown) or 1
        total_earned = sum(max(0, int(b.get("earned_points") or 0)) for b in breakdown)
        score = max(0, min(100, round((total_earned / total_max) * 100)))
        if not weak_areas:
            weak_areas = [b["prompt"][:80] for b in breakdown if not b.get("correct")][:3]
        if not feedback_summary:
            correct_cnt = sum(1 for b in breakdown if b.get("correct"))
            feedback_summary = f"Practice quiz scored {score}/100 ({correct_cnt}/{len(breakdown)} items fully correct)."
    else:
        llm_res = await _grade_plaintext_exam_with_llm(
            provider_id=provider_id,
            failover_provider_id=failover_provider_id,
            exam=exam,
            user_text=user_text,
            current_stage=current_stage,
            next_stage=next_stage or current_stage,
            evaluation_rules=str(cfg.get("evaluation_rules") or ""),
            explanation_language=explanation_language,
            ignore_accents=ignore_accents,
        )
        score = max(0, min(100, int(llm_res.get("score") or 0)))
        breakdown = llm_res.get("question_breakdown") or []
        weak_areas = llm_res.get("weak_areas") or []
        feedback_summary = llm_res.get("feedback_summary") or f"Practice quiz scored {score}/100."

    passed = score >= pass_score
    return {
        "type": "practice_quiz",
        "exam_id": exam.get("exam_id"),
        "exam_title": exam.get("title", "Practice Quiz"),
        "score": score,
        "pass_score": pass_score,
        "passed": passed,
        "verdict": "practice_passed" if passed else "practice_failed",
        "step_index": exam.get("step_index"),
        "step_title": exam.get("step_title"),
        "previous_stage_id": current_stage["id"],
        "previous_stage_label": current_stage["label"],
        "new_stage_id": current_stage["id"],
        "new_stage_label": current_stage["label"],
        "feedback_summary": feedback_summary,
        "weak_areas": weak_areas[:4],
        "question_breakdown": breakdown,
        "graded_at": datetime.now(timezone.utc).isoformat(),
    }


def build_progression_context(
    *,
    stages: List[Dict[str, Any]],
    current_idx: int,
    readiness_score: int,
    completed_milestones: List[str],
    phase: str,
    turns_in_stage: int,
    turn_directive: str = "",
    last_exam_result: Optional[Dict[str, Any]] = None,
    generated_exam: Optional[Dict[str, Any]] = None,
    plan: Optional[Dict[str, Any]] = None,
    unlocked_achievements: Optional[List[Dict[str, Any]]] = None,
    explanation_language: str = "English",
    ignore_accents: bool = False,
    client_mode: str = "openai_api",
    is_language_learning: Optional[bool] = None,
    planner_instructions: str = "",
) -> Dict[str, Any]:
    """Build the llm_context.progression dict and drop-in summary_block."""
    current = stages[current_idx]
    next_stage = stages[current_idx + 1] if current_idx + 1 < len(stages) else None
    all_ms = list(current.get("milestones") or [])
    comp_lower = {m.lower() for m in (completed_milestones or [])}
    pending_ms = [m for m in all_ms if m.lower() not in comp_lower]

    if is_language_learning is None:
        stage_ids_upper = {str(s.get("id", "")).strip().upper() for s in stages}
        lang_mode = bool(stage_ids_upper & {"A1", "A2"})
    else:
        lang_mode = bool(is_language_learning)

    lines: List[str] = [
        "# PROGRESSION & LEVEL CONTEXT",
        f"- Current Stage: {current['label']} (`{current['id']}`, level {current_idx + 1}/{len(stages)})",
    ]
    if next_stage:
        lines.append(f"- Next Target Stage: {next_stage['label']} (`{next_stage['id']}`)")
        lines.append(f"- Intermediate Readiness: {readiness_score}% (turns in stage: {turns_in_stage})")
    else:
        lines.append("- Final stage reached.")
    if completed_milestones:
        lines.append(f"- Completed Milestones: {', '.join(completed_milestones)}")
    if pending_ms:
        lines.append(f"- Remaining Milestones to Practice: {', '.join(pending_ms)}")
    exp_lang = (explanation_language or "English").strip() or "English"
    if current.get("behavior_instructions"):
        lines.append(f"- Stage Behavior Guide: {current['behavior_instructions']}")
    if lang_mode:
        if current_idx == 0 or str(current.get("id", "")).upper() == "A1":
            lines.append(
                f"- Language Support Rule (STRICT): Keep ALL explanations, grammar rules, step transitions, and feedback "
                f"in {exp_lang}, using target-language words/phrases with clear {exp_lang} translations. "
                f"Never revert to 100% target language across step transitions."
            )
        elif str(current.get("id", "")).upper() == "A2":
            lines.append(
                f"- Language Support Rule (A2 Balance): Use ~55% natural target language and ~45% {exp_lang} for "
                f"clear grammar explanations, tense contrasts, and corrective feedback."
            )
        if ignore_accents:
            lines.append(
                "- Accent/Keyboard Tolerance: Ignore minor missing target-language accents/diacritics and inverted punctuation."
            )

    roadmap_md = format_plan_roadmap_markdown(plan, planner_instructions=planner_instructions)
    if roadmap_md:
        lines.append("")
        lines.append(roadmap_md)

    if turn_directive:
        lines.append("")
        lines.append("# HIGH-PRIORITY PROGRESSION / EXAM DIRECTIVE (FOLLOW STRICTLY)")
        lines.append(turn_directive)
        if lang_mode and (current_idx == 0 or str(current.get("id", "")).upper() == "A1"):
            lines.append(
                f"CRITICAL LANGUAGE RULE FOR THIS TURN: Write all explanations, congratulations, grammar notes, "
                f"and instructions in clear {exp_lang} (only target-language vocabulary/examples with {exp_lang} translations)."
            )

    external_exam_markdown = ""
    if generated_exam is not None:
        rendered_md = render_exam_markdown(generated_exam)
        if client_mode != "web_ui":
            external_exam_markdown = rendered_md
        lines.append("")
        lines.append("# INTERACTIVE EXAM ACTIVE (DO NOT REVEAL ANSWERS OR EXAMPLES)")
        lines.append(
            "IMPORTANT: The exam questions are automatically rendered right below your reply. "
            "NEVER reveal answers, answer keys, hints, or 'example answers' (such as '1. A, 2. comí') anywhere in your reply! "
            "Keep your message brief (2-3 friendly sentences) introducing the quiz and inviting the user to complete it."
        )
        lines.append(rendered_md)

    active_step = get_active_step(plan)
    active_sp = get_active_subphase(active_step)
    return {
        "stage_id": current["id"],
        "stage_label": current["label"],
        "stage_index": current_idx,
        "total_stages": len(stages),
        "next_stage_id": next_stage["id"] if next_stage else None,
        "next_stage_label": next_stage["label"] if next_stage else None,
        "readiness_score": readiness_score,
        "completed_milestones": list(completed_milestones or []),
        "pending_milestones": pending_ms,
        "behavior_instructions": current.get("behavior_instructions", ""),
        "phase": phase,
        "turns_in_stage": turns_in_stage,
        "active_step_index": int(active_step["index"]) if active_step else None,
        "active_step_title": active_step["title"] if active_step else "",
        "active_step_mode": active_step.get("step_mode", "checking") if active_step else None,
        "active_subphase_index": int(active_sp["index"]) if active_sp else None,
        "active_subphase_title": active_sp["title"] if active_sp else "",
        "step_achievements": list(active_step.get("achievements") or []) if active_step else [],
        "unlocked_achievements": list(unlocked_achievements or []),
        "plan_overview": (plan or {}).get("overview", ""),
        "is_revisiting": bool((plan or {}).get("is_revisiting", False)),
        "turn_directive": turn_directive,
        "last_exam_result": last_exam_result,
        "external_exam_markdown": external_exam_markdown,
        "summary_block": "\n".join(lines),
    }
