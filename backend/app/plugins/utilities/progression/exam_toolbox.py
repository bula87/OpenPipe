"""Generic Interactive Exam & Test Toolbox.

Supports 7 industry-standard question formats (Duolingo / Coursera / Moodle style):
- single_choice   : Radio buttons (1 correct answer)
- multiple_choice : Checkboxes (multiple correct answers, partial credit)
- fill_blank      : Inline missing word(s) with optional tappable word bank
- matching        : Connect / pair left boxes with right boxes
- word_order      : Shuffled word/step tiles arranged in sequence
- true_false      : Binary true/false judgment
- short_answer    : Open free-text response graded by AI rubric

Server-side `answer_key` fields are stored ONLY in `ProgressionRecord.active_test_json`
and stripped via `sanitize_exam_for_client()` before returning to the frontend.
External OpenAI API clients receive clean Markdown via `render_exam_markdown()`.
"""
from __future__ import annotations

import copy
import json
import logging
import random
import re
import unicodedata
import uuid
from typing import Any, Dict, List, Optional, Tuple

from app.engine.llm_helper import call_llm_batch

logger = logging.getLogger(__name__)

SUBMISSION_PREFIX = "[OPENPIPE_EXAM_SUBMISSION]"

VALID_QUESTION_TYPES = frozenset(
    {
        "single_choice",
        "multiple_choice",
        "fill_blank",
        "matching",
        "word_order",
        "true_false",
        "short_answer",
    }
)


def _strip_accents_and_punct(text: str) -> str:
    s = unicodedata.normalize("NFKD", str(text or "").strip().lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^\w\s]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _parse_json_object(raw: str) -> Dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        return {}
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                parsed = json.loads(m.group(0))
                return parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                pass
    return {}


def normalize_exam_payload(
    raw_exam: Dict[str, Any],
    *,
    title: str,
    target_stage_id: str,
    allowed_types: List[str],
    expected_count: int,
) -> Dict[str, Any]:
    """Validate and normalize LLM-generated exam JSON into strict toolbox schema."""
    raw_questions = raw_exam.get("questions") if isinstance(raw_exam, dict) else None
    if not isinstance(raw_questions, list):
        raw_questions = []

    questions: List[Dict[str, Any]] = []
    for idx, q in enumerate(raw_questions[: max(1, expected_count)]):
        if not isinstance(q, dict):
            continue
        qtype = str(q.get("type") or "short_answer").strip().lower()
        if qtype not in VALID_QUESTION_TYPES:
            qtype = "short_answer"
        qid = str(q.get("id") or f"q{idx + 1}").strip()
        prompt = str(q.get("prompt") or "").strip()
        if not prompt:
            continue
        points = max(1, int(q.get("points") or 10))
        explanation = str(q.get("explanation") or "").strip()

        base: Dict[str, Any] = {
            "id": qid,
            "type": qtype,
            "prompt": prompt,
            "points": points,
            "explanation": explanation,
        }

        if qtype == "single_choice":
            opts = _normalize_options(q.get("options"))
            if len(opts) < 2:
                base["type"] = "short_answer"
                base["rubric"] = str(q.get("rubric") or "Grade for accuracy and relevance.")
            else:
                ans = str(q.get("correct_option_id") or opts[0]["id"]).strip()
                if not any(o["id"] == ans for o in opts):
                    ans = opts[0]["id"]
                base["options"] = opts
                base["answer_key"] = ans

        elif qtype == "multiple_choice":
            opts = _normalize_options(q.get("options"))
            if len(opts) < 2:
                base["type"] = "short_answer"
                base["rubric"] = str(q.get("rubric") or "Grade for accuracy.")
            else:
                raw_ans = q.get("correct_option_ids") or []
                valid_ids = {o["id"] for o in opts}
                ans_list = [str(a).strip() for a in raw_ans if str(a).strip() in valid_ids]
                if not ans_list:
                    ans_list = [opts[0]["id"]]
                base["options"] = opts
                base["answer_key"] = ans_list

        elif qtype == "fill_blank":
            template = str(q.get("sentence_template") or prompt).strip()
            if "___" not in template:
                template = f"{template} ___"
            blanks_needed = template.count("___")
            raw_answers = q.get("correct_answers") or q.get("answer_key") or []
            if isinstance(raw_answers, str):
                raw_answers = [raw_answers]
            answers = [str(a).strip() for a in raw_answers if str(a).strip()]
            if len(answers) < blanks_needed:
                answers.extend([""] * (blanks_needed - len(answers)))
            answers = answers[:blanks_needed]
            raw_bank = q.get("word_bank") or []
            word_bank = [str(w).strip() for w in raw_bank if str(w).strip()] if isinstance(raw_bank, list) else []
            if word_bank:
                for a in answers:
                    if a and a not in word_bank:
                        word_bank.append(a)
                random.shuffle(word_bank)
            base["sentence_template"] = template
            base["blank_count"] = blanks_needed
            base["word_bank"] = word_bank
            base["answer_key"] = answers

        elif qtype == "matching":
            raw_pairs = q.get("pairs") or []
            left_items: List[Dict[str, str]] = []
            right_items: List[Dict[str, str]] = []
            pair_map: Dict[str, str] = {}
            if isinstance(raw_pairs, list):
                for pidx, p in enumerate(raw_pairs[:6]):
                    if not isinstance(p, dict):
                        continue
                    lt = str(p.get("left") or "").strip()
                    rt = str(p.get("right") or "").strip()
                    if not lt or not rt:
                        continue
                    lid = f"l{pidx + 1}"
                    rid = f"r{pidx + 1}"
                    left_items.append({"id": lid, "label": lt})
                    right_items.append({"id": rid, "label": rt})
                    pair_map[lid] = rid
            if len(left_items) < 2:
                base["type"] = "short_answer"
                base["rubric"] = str(q.get("rubric") or "Grade for accuracy.")
            else:
                shuffled_right = copy.deepcopy(right_items)
                if len(shuffled_right) > 1:
                    random.shuffle(shuffled_right)
                base["left_items"] = left_items
                base["right_items"] = shuffled_right
                base["answer_key"] = pair_map

        elif qtype == "word_order":
            raw_seq = q.get("correct_sequence") or q.get("tokens") or []
            if isinstance(raw_seq, str):
                raw_seq = [t for t in raw_seq.split() if t]
            seq = [str(t).strip() for t in raw_seq if str(t).strip()]
            if len(seq) < 2:
                base["type"] = "short_answer"
                base["rubric"] = str(q.get("rubric") or "Grade for accuracy.")
            else:
                tiles = list(seq)
                random.shuffle(tiles)
                if tiles == seq and len(tiles) >= 2:
                    tiles[0], tiles[-1] = tiles[-1], tiles[0]
                base["tiles"] = tiles
                base["answer_key"] = seq

        elif qtype == "true_false":
            raw_bool = q.get("correct_answer")
            if isinstance(raw_bool, str):
                ans_bool = raw_bool.strip().lower() in ("true", "yes", "1", "correct")
            else:
                ans_bool = bool(raw_bool)
            base["answer_key"] = ans_bool

        else:  # short_answer
            base["placeholder"] = str(q.get("placeholder") or "Write your answer here...").strip()
            base["rubric"] = str(q.get("rubric") or "Grade for accuracy, clarity, and mastery of the target criteria.").strip()
            base["sample_answer"] = str(q.get("sample_answer") or "").strip()

        questions.append(base)

    # Guarantee at least 1 question even if LLM returned empty
    if not questions:
        questions.append(
            {
                "id": "q1",
                "type": "short_answer",
                "prompt": f"Demonstrate your readiness for {target_stage_id} in 2–4 sentences.",
                "points": 100,
                "placeholder": "Write your response here...",
                "rubric": "Evaluate mastery against stage criteria.",
                "explanation": "",
            }
        )

    return {
        "exam_id": str(uuid.uuid4()),
        "title": str(raw_exam.get("title") or title).strip(),
        "instructions": str(
            raw_exam.get("instructions")
            or "Complete each item below and submit your answers to receive your score and level decision."
        ).strip(),
        "target_stage_id": target_stage_id,
        "questions": questions,
    }


def _normalize_options(raw_opts: Any) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    if not isinstance(raw_opts, list):
        return out
    letters = "abcdefgh"
    for idx, opt in enumerate(raw_opts[:8]):
        if isinstance(opt, dict):
            oid = str(opt.get("id") or letters[idx]).strip()
            label = str(opt.get("label") or opt.get("text") or "").strip()
        else:
            oid = letters[idx]
            label = str(opt).strip()
        if label:
            out.append({"id": oid, "label": label})
    return out


def sanitize_exam_for_client(exam: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Return a deep copy of the exam with all server-side answer keys/rubrics stripped."""
    if not isinstance(exam, dict) or not exam.get("questions"):
        return None
    clean = {
        "exam_id": exam.get("exam_id"),
        "exam_scope": exam.get("exam_scope", "stage"),
        "step_index": exam.get("step_index"),
        "title": exam.get("title", "Assessment"),
        "instructions": exam.get("instructions", ""),
        "target_stage_id": exam.get("target_stage_id", ""),
        "questions": [],
    }
    for q in exam.get("questions", []):
        if not isinstance(q, dict):
            continue
        item = {
            k: copy.deepcopy(v)
            for k, v in q.items()
            if k not in ("answer_key", "rubric", "sample_answer", "explanation")
        }
        clean["questions"].append(item)
    return clean


def render_exam_markdown(exam: Dict[str, Any]) -> str:
    """Render structured exam into clean Markdown for external OpenAI clients (Open WebUI, curl, etc.)."""
    lines: List[str] = [f"### {exam.get('title', 'Assessment Exam')}"]
    if exam.get("instructions"):
        lines.append(f"*{exam['instructions']}*\n")

    for idx, q in enumerate(exam.get("questions") or [], start=1):
        qtype = q.get("type", "short_answer")
        lines.append(f"**{idx}. {q.get('prompt', '')}**")
        if qtype == "single_choice":
            for opt in q.get("options") or []:
                lines.append(f"   - ({opt['id'].upper()}) {opt['label']}")
        elif qtype == "multiple_choice":
            lines.append("   *(Select all that apply)*")
            for opt in q.get("options") or []:
                lines.append(f"   - [ ] ({opt['id'].upper()}) {opt['label']}")
        elif qtype == "fill_blank":
            lines.append(f"   > {q.get('sentence_template', '')}")
            bank = q.get("word_bank") or []
            if bank:
                lines.append(f"   *Word bank:* {', '.join(bank)}")
        elif qtype == "matching":
            lines.append("   *Match each item on the left with the matching item on the right:*")
            left = q.get("left_items") or []
            right = q.get("right_items") or []
            for li, litem in enumerate(left, start=1):
                lines.append(f"   - {li}. {litem['label']}")
            lines.append("   *Options:* " + " | ".join(f"{chr(65 + ri)}) {ritem['label']}" for ri, ritem in enumerate(right)))
        elif qtype == "word_order":
            tiles = q.get("tiles") or []
            lines.append("   *Arrange in order:* " + " / ".join(f"`{t}`" for t in tiles))
        elif qtype == "true_false":
            lines.append("   - (True) / (False)")
        else:
            lines.append("   *(Open answer)*")
        lines.append("")

    lines.append("Reply with your answers (or use the interactive exam card in OpenPipe Playground) to get your score!")
    return "\n".join(lines).strip()


def parse_structured_submission(user_text: str) -> Optional[Dict[str, Any]]:
    """Extract structured answers JSON if submitted by OpenPipe Playground's ExamRunner."""
    text = (user_text or "").strip()
    if SUBMISSION_PREFIX not in text:
        return None
    idx = text.find(SUBMISSION_PREFIX)
    tail = text[idx + len(SUBMISSION_PREFIX) :].strip()
    parsed = _parse_json_object(tail)
    answers = parsed.get("answers") if isinstance(parsed.get("answers"), dict) else parsed
    return answers if isinstance(answers, dict) and answers else None


def extract_submitted_exam_id(user_text: str) -> Optional[str]:
    """Return the exam_id included in a structured ExamRunner submission, if any."""
    text = (user_text or "").strip()
    if SUBMISSION_PREFIX not in text:
        return None
    idx = text.find(SUBMISSION_PREFIX)
    tail = text[idx + len(SUBMISSION_PREFIX) :].strip()
    parsed = _parse_json_object(tail)
    exam_id = str(parsed.get("exam_id") or "").strip()
    return exam_id or None


def score_objective_questions(
    exam: Dict[str, Any],
    structured_answers: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Deterministically score objective questions; return (scored_items, subjective_items_for_llm)."""
    scored: List[Dict[str, Any]] = []
    needs_llm: List[Dict[str, Any]] = []

    for q in exam.get("questions") or []:
        qid = q["id"]
        qtype = q["type"]
        points = max(1, int(q.get("points") or 10))
        user_ans = structured_answers.get(qid)
        expected = q.get("answer_key")
        explanation = q.get("explanation") or ""

        if qtype == "single_choice":
            ua = str(user_ans or "").strip().lower()
            ex = str(expected or "").strip().lower()
            correct = bool(ua and ua == ex)
            scored.append(
                {
                    "id": qid,
                    "type": qtype,
                    "prompt": q["prompt"],
                    "earned_points": points if correct else 0,
                    "max_points": points,
                    "correct": correct,
                    "user_answer": user_ans,
                    "expected_answer": expected,
                    "note": explanation or ("Correct!" if correct else f"Expected option '{expected}'."),
                }
            )

        elif qtype == "multiple_choice":
            user_set = {str(x).strip().lower() for x in (user_ans or []) if str(x).strip()} if isinstance(user_ans, list) else set()
            exp_set = {str(x).strip().lower() for x in (expected or []) if str(x).strip()} if isinstance(expected, list) else set()
            if not exp_set:
                ratio = 1.0 if not user_set else 0.0
            else:
                tp = len(user_set & exp_set)
                fp = len(user_set - exp_set)
                ratio = max(0.0, (tp - 0.5 * fp) / len(exp_set))
            earned = round(points * ratio)
            correct = user_set == exp_set
            scored.append(
                {
                    "id": qid,
                    "type": qtype,
                    "prompt": q["prompt"],
                    "earned_points": earned,
                    "max_points": points,
                    "correct": correct,
                    "user_answer": sorted(user_set),
                    "expected_answer": sorted(exp_set),
                    "note": explanation or ("All correct options selected!" if correct else f"Expected: {', '.join(sorted(exp_set))}."),
                }
            )

        elif qtype == "true_false":
            if isinstance(user_ans, str):
                ub = user_ans.strip().lower() in ("true", "yes", "1")
            elif isinstance(user_ans, bool):
                ub = user_ans
            else:
                ub = None
            correct = ub is not None and ub == bool(expected)
            scored.append(
                {
                    "id": qid,
                    "type": qtype,
                    "prompt": q["prompt"],
                    "earned_points": points if correct else 0,
                    "max_points": points,
                    "correct": correct,
                    "user_answer": ub,
                    "expected_answer": bool(expected),
                    "note": explanation or ("Correct!" if correct else f"Correct answer is {bool(expected)}."),
                }
            )

        elif qtype == "matching":
            exp_map = expected if isinstance(expected, dict) else {}
            usr_map = user_ans if isinstance(user_ans, dict) else {}
            total_pairs = max(1, len(exp_map))
            matched = sum(1 for lid, rid in exp_map.items() if str(usr_map.get(lid) or "") == str(rid))
            earned = round(points * (matched / total_pairs))
            correct = matched == len(exp_map) and len(exp_map) > 0
            scored.append(
                {
                    "id": qid,
                    "type": qtype,
                    "prompt": q["prompt"],
                    "earned_points": earned,
                    "max_points": points,
                    "correct": correct,
                    "user_answer": usr_map,
                    "expected_answer": exp_map,
                    "note": explanation or f"Matched {matched}/{len(exp_map)} pairs correctly.",
                }
            )

        elif qtype == "word_order":
            exp_seq = [str(x).strip() for x in (expected or [])] if isinstance(expected, list) else []
            usr_seq = [str(x).strip() for x in (user_ans or [])] if isinstance(user_ans, list) else []
            correct = [_strip_accents_and_punct(x) for x in usr_seq] == [_strip_accents_and_punct(x) for x in exp_seq]
            scored.append(
                {
                    "id": qid,
                    "type": qtype,
                    "prompt": q["prompt"],
                    "earned_points": points if correct else 0,
                    "max_points": points,
                    "correct": correct,
                    "user_answer": " ".join(usr_seq),
                    "expected_answer": " ".join(exp_seq),
                    "note": explanation or ("Exact sequence!" if correct else f"Expected: {' '.join(exp_seq)}"),
                }
            )

        elif qtype == "fill_blank":
            exp_list = expected if isinstance(expected, list) else [str(expected or "")]
            usr_list = user_ans if isinstance(user_ans, list) else [str(user_ans or "")]
            total_b = max(1, len(exp_list))
            matched = 0
            for idx_b, exp_word in enumerate(exp_list):
                got_word = usr_list[idx_b] if idx_b < len(usr_list) else ""
                if _strip_accents_and_punct(got_word) == _strip_accents_and_punct(exp_word) and exp_word:
                    matched += 1
            earned = round(points * (matched / total_b))
            correct = matched == len(exp_list)
            scored.append(
                {
                    "id": qid,
                    "type": qtype,
                    "prompt": q.get("sentence_template") or q["prompt"],
                    "earned_points": earned,
                    "max_points": points,
                    "correct": correct,
                    "user_answer": usr_list,
                    "expected_answer": exp_list,
                    "note": explanation or (f"Filled {matched}/{len(exp_list)} blank(s) accurately."),
                }
            )

        else:  # short_answer
            needs_llm.append(
                {
                    "id": qid,
                    "type": qtype,
                    "prompt": q["prompt"],
                    "max_points": points,
                    "rubric": q.get("rubric", ""),
                    "sample_answer": q.get("sample_answer", ""),
                    "user_answer": str(user_ans or "").strip(),
                }
            )

    return scored, needs_llm


async def generate_structured_exam(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    current_stage: Dict[str, Any],
    next_stage: Dict[str, Any],
    evaluation_rules: str,
    allowed_question_types: List[str],
    question_count: int,
    weak_areas: List[str],
    recent_transcript: str,
    explanation_language: str = "English",
    exam_design_instructions: str = "",
) -> Dict[str, Any]:
    """Generate a validated structured exam using the configured toolbox question types."""
    qcount = max(1, min(12, int(question_count or 6)))
    types_str = ", ".join(allowed_question_types)
    stage_test_hint = current_stage.get("test_instructions") or (
        f"Test readiness to advance from '{current_stage['label']}' to '{next_stage['label']}' "
        f"based on criteria: {current_stage.get('criteria', '')}"
    )
    design_block = (
        f"\nDOMAIN EXAM DESIGN INSTRUCTIONS:\n{exam_design_instructions.strip()}\n"
        if (exam_design_instructions or "").strip()
        else ""
    )

    system_prompt = f"""\
You are an expert assessment designer. Generate a structured interactive exam in STRICT JSON only (no markdown fences).
Allowed question types (use a varied mix from this list ONLY): [{types_str}]
Generate exactly {qcount} authentic, high-quality questions totaling ~100 points.

Quality Rules:
- Test genuine applied competence in context (realistic scenarios, comprehension, problem-solving, applied gap-fills with plausible distractors, ordering, matching, or brief free-response) — never trivial surface lookups.
- Calibrate difficulty strictly to the {current_stage['id']} → {next_stage['id']} transition criteria.
- Ensure every question has ONE unambiguous correct answer key and a clear, helpful explanation.{design_block}

JSON schema:
{{
  "title": "Short exam title",
  "instructions": "1-sentence instructions for the test taker",
  "questions": [
    {{
      "id": "q1",
      "type": "single_choice",
      "prompt": "...",
      "points": 20,
      "options": [{{"id": "a", "label": "..."}}, {{"id": "b", "label": "..."}}, {{"id": "c", "label": "..."}}],
      "correct_option_id": "a",
      "explanation": "Why 'a' is correct"
    }},
    {{
      "id": "q2",
      "type": "multiple_choice",
      "prompt": "...",
      "points": 20,
      "options": [{{"id": "a", "label": "..."}}, {{"id": "b", "label": "..."}}, {{"id": "c", "label": "..."}}],
      "correct_option_ids": ["a", "c"],
      "explanation": "..."
    }},
    {{
      "id": "q3",
      "type": "fill_blank",
      "prompt": "Fill in the missing word(s)",
      "sentence_template": "Ayer yo ___ al mercado y ___ fruta.",
      "word_bank": ["fui", "compré", "voy", "compro"],
      "correct_answers": ["fui", "compré"],
      "points": 20,
      "explanation": "..."
    }},
    {{
      "id": "q4",
      "type": "matching",
      "prompt": "Match each item on the left with its correct partner",
      "pairs": [{{"left": "...", "right": "..."}}, {{"left": "...", "right": "..."}}, {{"left": "...", "right": "..."}}],
      "points": 20,
      "explanation": "..."
    }},
    {{
      "id": "q5",
      "type": "word_order",
      "prompt": "Arrange the tiles into the correct order",
      "correct_sequence": ["Ayer", "fui", "al", "cine"],
      "points": 20,
      "explanation": "..."
    }},
    {{
      "id": "q6",
      "type": "true_false",
      "prompt": "Statement to evaluate as True or False",
      "correct_answer": true,
      "points": 15,
      "explanation": "..."
    }},
    {{
      "id": "q7",
      "type": "short_answer",
      "prompt": "Open-ended question...",
      "placeholder": "Type your response...",
      "rubric": "What a strong answer includes",
      "sample_answer": "Example strong answer",
      "points": 25,
      "explanation": "..."
    }}
  ]
}}
"""
    user_payload = (
        f"CURRENT STAGE: {current_stage['label']} ({current_stage['id']})\n"
        f"NEXT TARGET STAGE: {next_stage['label']} ({next_stage['id']})\n"
        f"LEARNER EXPLANATION LANGUAGE: {explanation_language} (Write exam title, instructions, question prompts, and explanations in {explanation_language}; keep target-language test sentences/words in the target language.)\n"
        f"STAGE CRITERIA: {current_stage.get('criteria', '')}\n"
        f"MILESTONES: {', '.join(current_stage.get('milestones') or [])}\n"
        f"GLOBAL EVALUATION RULES: {evaluation_rules}\n"
        f"EXAM INSTRUCTIONS: {stage_test_hint}\n"
        f"OBSERVED WEAK AREAS: {', '.join(weak_areas) if weak_areas else 'None noted'}\n"
        f"RECENT CHAT CONTEXT:\n{recent_transcript[:1500] if recent_transcript else '(none)'}"
    )

    raw_text = ""
    if provider_id:
        try:
            raw_text = (
                await call_llm_batch(
                    primary_provider_id=provider_id,
                    failover_provider_id=failover_provider_id,
                    system_prompt=system_prompt,
                    user_text=user_payload,
                    temperature=0.3,
                    max_tokens=4096,
                    response_format_mode="json_object",
                )
                or ""
            )
        except Exception as exc:
            logger.warning("Exam generator LLM failed: %s", exc)

    parsed = _parse_json_object(raw_text)
    exam = normalize_exam_payload(
        parsed,
        title=f"{current_stage['label']} → {next_stage['label']} Exam",
        target_stage_id=next_stage["id"],
        allowed_types=allowed_question_types,
        expected_count=qcount,
    )
    exam["exam_scope"] = "stage"
    return exam


async def generate_welcome_placement_exam(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    stages: List[Dict[str, Any]],
    evaluation_rules: str,
    allowed_question_types: List[str],
    question_count: int,
    explanation_language: str = "English",
    exam_design_instructions: str = "",
) -> Dict[str, Any]:
    """Generate a multi-stage diagnostic Welcome Placement Exam across the stage ladder."""
    qcount = max(2, min(12, int(question_count or 6)))
    types_str = ", ".join(allowed_question_types)
    ladder_desc = "\n".join(
        f"- {s['id']} ({s['label']}): {s.get('criteria', '')}" for s in stages
    )
    design_block = (
        f"\nDOMAIN EXAM DESIGN INSTRUCTIONS:\n{exam_design_instructions.strip()}"
        if (exam_design_instructions or "").strip()
        else ""
    )

    system_prompt = f"""\
You are an expert diagnostic placement exam designer.
Create a {qcount}-question progressive Welcome Placement Exam spanning evenly from the lowest stage ({stages[0]['id'] if stages else 'stage_1'}) up through intermediate and advanced stages so we accurately pinpoint the user's starting level.
Each question must test authentic applied understanding typical of its `stage_id` (not trivial surface lookups) with plausible distractors.{design_block}
Allowed question types (use a varied interactive mix ONLY from this list): [{types_str}]
Return STRICT JSON ONLY (no markdown fences) following the exact schema:
{{
  "title": "Welcome Placement Test",
  "instructions": "Answer these progressive questions so we can place you at the right starting level and build your personalized plan.",
  "questions": [
    {{
      "id": "q1",
      "stage_id": "<stage id this question tests, progressing from easy to advanced>",
      "type": "single_choice" | "multiple_choice" | "fill_blank" | "matching" | "word_order" | "true_false" | "short_answer",
      "prompt": "...",
      "points": 20,
      "options": [{{"id": "a", "label": "..."}}, {{"id": "b", "label": "..."}}],
      "correct_option_id": "a",
      "explanation": "..."
    }}
  ]
}}
Use the appropriate fields per question type (`options`+`correct_option_id`, `options`+`correct_option_ids`, `sentence_template`+`word_bank`+`correct_answers`, `pairs`, `correct_sequence`, `correct_answer`, or `placeholder`+`rubric`).
"""
    user_payload = (
        f"PROGRESSION STAGES (ordered lowest -> highest):\n{ladder_desc}\n\n"
        f"LEARNER EXPLANATION LANGUAGE: {explanation_language} (Write the exam title, instructions, question prompts, and explanations in {explanation_language}; keep target-language test sentences/words in the target language.)\n\n"
        f"GLOBAL EVALUATION RULES:\n{evaluation_rules}"
    )

    raw_text = ""
    if provider_id:
        try:
            raw_text = (
                await call_llm_batch(
                    primary_provider_id=provider_id,
                    failover_provider_id=failover_provider_id,
                    system_prompt=system_prompt,
                    user_text=user_payload,
                    temperature=0.3,
                    max_tokens=4096,
                    response_format_mode="json_object",
                )
                or ""
            )
        except Exception as exc:
            logger.warning("Welcome placement exam generator failed: %s", exc)

    parsed = _parse_json_object(raw_text)
    exam = normalize_exam_payload(
        parsed,
        title="Welcome Placement Test",
        target_stage_id=stages[0]["id"] if stages else "stage_1",
        allowed_types=allowed_question_types,
        expected_count=qcount,
    )
    # Preserve per-question stage_id tags if provided by LLM
    raw_qs = parsed.get("questions") if isinstance(parsed.get("questions"), list) else []
    for idx, q in enumerate(exam["questions"]):
        raw_sid = raw_qs[idx].get("stage_id") if idx < len(raw_qs) and isinstance(raw_qs[idx], dict) else None
        if raw_sid:
            q["stage_id"] = str(raw_sid).strip()
        elif stages:
            # Spread across stages proportionally
            s_idx = min(len(stages) - 1, int((idx / max(1, len(exam["questions"]))) * len(stages)))
            q["stage_id"] = stages[s_idx]["id"]
    exam["exam_scope"] = "welcome"
    return exam


async def generate_step_skip_exam(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    current_stage: Dict[str, Any],
    step: Dict[str, Any],
    evaluation_rules: str,
    allowed_question_types: List[str],
    question_count: int,
    explanation_language: str = "English",
    exam_design_instructions: str = "",
) -> Dict[str, Any]:
    """Generate a focused mini-test covering ONLY the knowledge/criteria of a single plan step."""
    qcount = max(1, min(8, int(question_count or 4)))
    types_str = ", ".join(allowed_question_types)
    design_block = (
        f"\nDOMAIN EXAM DESIGN INSTRUCTIONS:\n{exam_design_instructions.strip()}"
        if (exam_design_instructions or "").strip()
        else ""
    )

    system_prompt = f"""\
You are an expert assessment designer creating a focused Step Test-Out Mini-Exam.
Create EXACTLY {qcount} realistic, contextual questions testing ONLY the specific unit below — do NOT test unrelated topics or higher stages.
Use realistic scenarios, applied gap-fills with plausible distractors, ordering, matching, or short applied production rather than trivial surface lookups.{design_block}
Allowed question types (use ONLY from this list): [{types_str}]
Return STRICT JSON ONLY (no markdown fences):
{{
  "title": "Step {step['index']} Test-Out: {step['title']}",
  "instructions": "Pass this focused check on Step {step['index']} to advance directly to the next step.",
  "questions": [ ... ]
}}
Use the exact toolbox fields per question type (`single_choice`, `multiple_choice`, `fill_blank`, `matching`, `word_order`, `true_false`, `short_answer`).
"""
    user_payload = (
        f"CURRENT STAGE: {current_stage['label']} ({current_stage['id']})\n"
        f"LEARNER EXPLANATION LANGUAGE: {explanation_language} (Write exam title, instructions, prompts, and explanations in {explanation_language}.)\n"
        f"TARGET STEP #{step['index']}: {step['title']}\n"
        f"STEP GUIDANCE: {step.get('guidance', '')}\n"
        f"STEP COMPLETION CRITERIA: {step.get('criteria', '')}\n"
        f"GLOBAL RULES: {evaluation_rules}"
    )

    raw_text = ""
    if provider_id:
        try:
            raw_text = (
                await call_llm_batch(
                    primary_provider_id=provider_id,
                    failover_provider_id=failover_provider_id,
                    system_prompt=system_prompt,
                    user_text=user_payload,
                    temperature=0.3,
                    max_tokens=3200,
                    response_format_mode="json_object",
                )
                or ""
            )
        except Exception as exc:
            logger.warning("Step skip exam generator failed: %s", exc)

    parsed = _parse_json_object(raw_text)
    exam = normalize_exam_payload(
        parsed,
        title=f"Step {step['index']} Test-Out: {step['title']}",
        target_stage_id=current_stage["id"],
        allowed_types=allowed_question_types,
        expected_count=qcount,
    )
    exam["exam_scope"] = "step"
    exam["step_index"] = int(step["index"])
    exam["step_title"] = step["title"]
    return exam


async def generate_step_checking_exercises(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    current_stage: Dict[str, Any],
    step: Dict[str, Any],
    evaluation_rules: str,
    allowed_question_types: List[str],
    question_count: int = 4,
    explanation_language: str = "English",
    exam_design_instructions: str = "",
) -> Dict[str, Any]:
    """Generate interactive practice & checking exercises covering ONLY the material taught in this step."""
    qcount = max(1, min(8, int(question_count or 4)))
    types_str = ", ".join(allowed_question_types)
    design_block = (
        f"\nDOMAIN EXERCISE DESIGN INSTRUCTIONS:\n{exam_design_instructions.strip()}"
        if (exam_design_instructions or "").strip()
        else ""
    )

    subphase_notes = "\n".join(
        f"- Part {sp['index']} ({sp['title']}): {sp.get('teaching_points', '')}"
        for sp in (step.get("sub_phases") or [])
    )
    ach_notes = "\n".join(
        f"- {ach['title']} ({ach.get('category', 'skill')}): {', '.join(ach.get('target_items') or [])}"
        for ach in (step.get("achievements") or [])
    )

    system_prompt = f"""\
You are an interactive learning exercise designer creating applied practice checks.
The assistant has just finished presenting Step {step['index']} ('{step['title']}'). Now create {qcount} engaging, contextual interactive CHECKING exercises practicing ONLY the presented material and target achievements below.
Include realistic scenarios, applied gap-fills with plausible distractors, ordering, matching, or applied production — not overly trivial surface lookups.{design_block}
Allowed widget formats (mix varied formats ONLY from this list): [{types_str}]
Return STRICT JSON ONLY (no markdown fences):
{{
  "title": "Practice & Check — Step {step['index']}: {step['title']}",
  "instructions": "Let's practice what we just covered! Complete these interactive exercises to unlock your step achievements.",
  "questions": [ ... ]
}}
Required fields per question type:
- single_choice: id, type, prompt, points, options:[{{id,label}}], correct_option_id
- multiple_choice: id, type, prompt, points, options:[{{id,label}}], correct_option_ids:[...]
- fill_blank: id, type, prompt, points, sentence_template (use ___ for blanks; never repeat the missing word right before/after ___), word_bank:[...], correct_answers:[...]
- matching: id, type, prompt, points, pairs:[{{left,right}}]
- word_order: id, type, prompt, points, correct_sequence:["word1","word2",...]
- true_false: id, type, prompt, points, correct_answer:true|false
- short_answer: id, type, prompt, points, placeholder, rubric
"""
    user_payload = (
        f"CURRENT STAGE: {current_stage['label']} ({current_stage['id']})\n"
        f"LEARNER EXPLANATION LANGUAGE: {explanation_language} (Write exercise title, instructions, prompts, and explanations in {explanation_language}; keep target-language sentences/words in the target language.)\n"
        f"STEP #{step['index']}: {step['title']}\n"
        f"TAUGHT LESSON SUB-PHASES:\n{subphase_notes or step.get('guidance', '')}\n\n"
        f"TARGET ACHIEVEMENTS & VOCABULARY/SKILLS TO PRACTICE:\n{ach_notes or step.get('criteria', '')}\n\n"
        f"GLOBAL RULES: {evaluation_rules}"
    )

    raw_text = ""
    if provider_id:
        try:
            raw_text = (
                await call_llm_batch(
                    primary_provider_id=provider_id,
                    failover_provider_id=failover_provider_id,
                    system_prompt=system_prompt,
                    user_text=user_payload,
                    temperature=0.35,
                    max_tokens=3200,
                    response_format_mode="json_object",
                )
                or ""
            )
        except Exception as exc:
            logger.warning("Step checking exercise generator failed: %s", exc)

    parsed = _parse_json_object(raw_text)
    exam = normalize_exam_payload(
        parsed,
        title=f"Practice & Check — Step {step['index']}: {step['title']}",
        target_stage_id=current_stage["id"],
        allowed_types=allowed_question_types,
        expected_count=qcount,
    )
    exam["exam_scope"] = "step_check"
    exam["step_index"] = int(step["index"])
    exam["step_title"] = step["title"]
    return exam


async def generate_practice_quiz(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    current_stage: Dict[str, Any],
    active_step: Optional[Dict[str, Any]] = None,
    topic: str = "",
    evaluation_rules: str,
    allowed_question_types: List[str],
    question_count: int = 4,
    explanation_language: str = "English",
    exam_design_instructions: str = "",
    scope: str = "practice",
) -> Dict[str, Any]:
    """Generate a standalone interactive practice quiz/exercise set that can coexist with graded exams."""
    qcount = max(1, min(10, int(question_count or 4)))
    types_str = ", ".join(allowed_question_types)
    design_block = (
        f"\nDOMAIN EXERCISE DESIGN INSTRUCTIONS:\n{exam_design_instructions.strip()}"
        if (exam_design_instructions or "").strip()
        else ""
    )
    topic_line = str(topic or "").strip()
    step_line = ""
    if active_step:
        step_line = (
            f"ACTIVE STEP #{active_step.get('index')}: {active_step.get('title', '')}\n"
            f"STEP GUIDANCE: {active_step.get('guidance', '')}\n"
            f"STEP CRITERIA: {active_step.get('criteria', '')}\n"
        )
    topic_block = f"USER REQUESTED TOPIC: {topic_line}\n" if topic_line else ""

    system_prompt = f"""\
You are an interactive learning exercise designer creating a self-contained practice quiz.
Create EXACTLY {qcount} engaging, contextual interactive practice items covering the current material.
Use varied widget formats ONLY from this list: [{types_str}]
Return STRICT JSON ONLY (no markdown fences):
{{
  "title": "Practice Quiz",
  "instructions": "Complete these interactive practice exercises and submit to check your answers.",
  "questions": [ ... ]
}}
Required fields per question type:
- single_choice: id, type, prompt, points, options:[{{id,label}}], correct_option_id
- multiple_choice: id, type, prompt, points, options:[{{id,label}}], correct_option_ids:[...]
- fill_blank: id, type, prompt, points, sentence_template (use ___ for blanks), word_bank:[...], correct_answers:[...]
- matching: id, type, prompt, points, pairs:[{{left,right}}]
- word_order: id, type, prompt, points, correct_sequence:["word1","word2",...]
- true_false: id, type, prompt, points, correct_answer:true|false
- short_answer: id, type, prompt, points, placeholder, rubric
{design_block}
"""
    user_payload = (
        f"CURRENT STAGE: {current_stage['label']} ({current_stage['id']})\n"
        f"LEARNER EXPLANATION LANGUAGE: {explanation_language} (Write quiz titles, instructions, prompts and explanations in {explanation_language}; keep target terms natural.)\n"
        f"{step_line}"
        f"{topic_block}"
        f"GLOBAL RULES: {evaluation_rules}"
    )

    raw_text = ""
    if provider_id:
        try:
            raw_text = (
                await call_llm_batch(
                    primary_provider_id=provider_id,
                    failover_provider_id=failover_provider_id,
                    system_prompt=system_prompt,
                    user_text=user_payload,
                    temperature=0.4,
                    max_tokens=3200,
                    response_format_mode="json_object",
                )
                or ""
            )
        except Exception as exc:
            logger.warning("Practice quiz generator failed: %s", exc)

    parsed = _parse_json_object(raw_text)
    default_title = "Practice Quiz"
    if topic_line:
        default_title = f"Practice Quiz — {topic_line[:48]}"
    elif active_step:
        default_title = f"Practice Quiz — Step {active_step.get('index')}: {active_step.get('title', '')}"
    exam = normalize_exam_payload(
        parsed,
        title=default_title,
        target_stage_id=current_stage["id"],
        allowed_types=allowed_question_types,
        expected_count=qcount,
    )
    exam["exam_scope"] = scope or "practice"
    if active_step:
        exam["step_index"] = int(active_step["index"])
        exam["step_title"] = active_step.get("title", "")
    return exam
