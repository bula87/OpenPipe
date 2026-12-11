"""Domain presets, stage normalization, and question-type catalog for Progression Engine."""
from __future__ import annotations

import copy
import json
from typing import Any, Dict, List, Optional

QUESTION_TYPES_CATALOG: List[Dict[str, str]] = [
    {
        "id": "single_choice",
        "label": "Single Answer (Radio)",
        "hint": "Radio buttons — pick 1 correct answer.",
    },
    {
        "id": "multiple_choice",
        "label": "Multiple Answers (Checkboxes)",
        "hint": "Multi-select checkboxes — pick all that apply.",
    },
    {
        "id": "fill_blank",
        "label": "Fill Missing Word(s)",
        "hint": "Inline blanks in a sentence with optional word bank chips.",
    },
    {
        "id": "matching",
        "label": "Connect / Match Pairs",
        "hint": "Movable & connectable boxes pairing prompts with answers.",
    },
    {
        "id": "word_order",
        "label": "Word / Step Order",
        "hint": "Duolingo-style shuffled tiles arranged into the right sequence.",
    },
    {
        "id": "true_false",
        "label": "True / False",
        "hint": "Quick binary verification cards.",
    },
    {
        "id": "short_answer",
        "label": "Open / Short Answer",
        "hint": "Free-text response graded by AI rubric.",
    },
]

DEFAULT_QUESTION_TYPES: List[str] = [
    "single_choice",
    "multiple_choice",
    "fill_blank",
    "matching",
    "word_order",
    "short_answer",
]

DOMAIN_PRESETS: Dict[str, Dict[str, Any]] = {
    "cefr_language": {
        "id": "cefr_language",
        "name": "Language Mastery (CEFR A1 → C2)",
        "description": "Intermediate milestone evaluation across past chats + end-of-level interactive exam to advance (or demote on severe gaps).",
        "default_advancement_mode": "test_gated",
        "goal_trigger_mode": "ai_and_minimum_pacing",
        "advancement_threshold": 85,
        "allow_demotion": True,
        "demote_below_score": 35,
        "enable_welcome_test": True,
        "enable_step_plan": True,
        "steps_per_stage": 5,
        "enable_teach_and_check_phases": True,
        "teaching_subphases_per_step": 3,
        "checking_style": "interactive_exercises",
        "evaluation_rules": (
            "Evaluate the learner's target-language proficiency strictly against CEFR descriptors: "
            "grammatical accuracy, verb tense control, vocabulary range, and comprehension. "
            "Do NOT count messages written purely in English as evidence of Spanish mastery. "
            "Check off milestones only when demonstrated naturally across turns."
        ),
        "allowed_question_types": [
            "single_choice",
            "multiple_choice",
            "fill_blank",
            "matching",
            "word_order",
            "short_answer",
        ],
        "stages": [
            {
                "id": "A1",
                "label": "A1 — Beginner",
                "advancement_mode": "inherit",
                "min_turns": 4,
                "min_minutes": 0,
                "milestones": [
                    "Greetings & personal introductions",
                    "Present tense regular verbs (-ar/-er/-ir)",
                    "Basic ser vs estar usage",
                    "Everyday questions & numbers",
                ],
                "criteria": (
                    "Can form simple present-tense sentences with >75% basic accuracy, distinguish basic ser/estar, "
                    "and answer everyday personal questions without switching completely to English."
                ),
                "behavior_instructions": (
                    "Teach at A1 Beginner level: write all explanations, grammar rules, and instructions in clear English "
                    "(or the learner's preferred language), introducing simple Spanish words/phrases with English translations. "
                    "Never switch entirely to Spanish for an A1 beginner. Gently correct basic verb/gender slips, keep replies "
                    "focused and concise, and steer practice toward uncompleted A1 milestones."
                ),
                "test_instructions": (
                    "Create a practical A1 → A2 Spanish exam covering ser vs estar, present-tense conjugation, "
                    "everyday vocabulary matching, sentence word order, and a 2-sentence personal introduction."
                ),
            },
            {
                "id": "A2",
                "label": "A2 — Elementary",
                "advancement_mode": "inherit",
                "min_turns": 5,
                "min_minutes": 0,
                "milestones": [
                    "Past preterite tense (pretérito indefinido)",
                    "Imperfect tense (pretérito imperfecto)",
                    "Reflexive verbs & daily routines",
                    "Direct/indirect object pronouns (lo/la/le)",
                ],
                "criteria": (
                    "Can narrate past events using preterite/imperfect, handle routine travel/shopping/work topics, "
                    "and use basic object pronouns and connectors (pero, porque, entonces)."
                ),
                "behavior_instructions": (
                    "Teach at A2 level: use ~80% Spanish with brief English clarifications only for tricky grammar. "
                    "Encourage storytelling about past events and daily routines."
                ),
                "test_instructions": (
                    "Create an A2 → B1 Spanish exam testing preterite vs imperfect, reflexive verbs, "
                    "object pronouns, and a short paragraph describing a past weekend."
                ),
            },
            {
                "id": "B1",
                "label": "B1 — Intermediate",
                "advancement_mode": "inherit",
                "min_turns": 6,
                "min_minutes": 0,
                "milestones": [
                    "Present subjunctive for wishes & recommendations",
                    "Por vs para distinctions",
                    "Future & conditional tenses",
                    "Expressing and defending opinions",
                ],
                "criteria": (
                    "Can hold extended Spanish conversations, express opinions/hypotheses, use por/para accurately, "
                    "and introduce basic present subjunctive triggers."
                ),
                "behavior_instructions": (
                    "Teach at B1 level: converse almost entirely in natural Spanish (~95%). "
                    "Introduce nuanced feedback on por/para, subjunctive triggers, and idiomatic phrasing."
                ),
                "test_instructions": (
                    "Create a B1 → B2 Spanish exam testing present subjunctive, por vs para, conditional sentences, "
                    "and an opinion response."
                ),
            },
            {
                "id": "B2",
                "label": "B2 — Upper Intermediate",
                "advancement_mode": "inherit",
                "min_turns": 6,
                "min_minutes": 0,
                "milestones": [
                    "Imperfect subjunctive & si-clauses",
                    "Idiomatic expressions & discourse markers",
                    "Abstract debate & nuance",
                ],
                "criteria": (
                    "Communicates fluently and spontaneously with minor errors, uses complex subordination "
                    "and imperfect subjunctive accurately."
                ),
                "behavior_instructions": (
                    "Converse 100% in natural Spanish at normal pace. Challenge the student with debates, "
                    "nuance, idioms, and subtle register distinctions."
                ),
                "test_instructions": (
                    "Create a B2 → C1 exam testing imperfect subjunctive, si-clauses, idioms, and structured argumentation."
                ),
            },
            {
                "id": "C1",
                "label": "C1 — Advanced",
                "advancement_mode": "inherit",
                "min_turns": 8,
                "min_minutes": 0,
                "milestones": [
                    "Precision register & stylistic nuance",
                    "Complex literary/professional idioms",
                    "Near-native error self-correction",
                ],
                "criteria": (
                    "Demonstrates near-native precision, rhetorical flexibility, and seamless mastery of complex grammar."
                ),
                "behavior_instructions": (
                    "Act as a refined native interlocutor (100% Spanish). Polish micro-nuances, style, and regional idioms."
                ),
                "test_instructions": (
                    "Create a C1 → C2 mastery assessment testing subtle register shifts, idioms, and nuanced writing."
                ),
            },
            {
                "id": "C2",
                "label": "C2 — Mastery",
                "advancement_mode": "ai_evaluation",
                "min_turns": 0,
                "min_minutes": 0,
                "milestones": ["Sustained native-level fluency"],
                "criteria": "Highest CEFR level achieved; maintain fluency and cultural depth.",
                "behavior_instructions": "Converse as an equal native speaker in rich, idiomatic Spanish.",
                "test_instructions": "",
            },
        ],
    },
    "sales_call": {
        "id": "sales_call",
        "name": "Sales Call Funnel (Discovery → Closing)",
        "description": "Milestone-based AI evaluation advancing a prospect through BANT discovery, pitch, objections, and closing without formal exams.",
        "default_advancement_mode": "ai_evaluation",
        "goal_trigger_mode": "ai_readiness",
        "advancement_threshold": 80,
        "allow_demotion": True,
        "demote_below_score": 25,
        "enable_welcome_test": False,
        "enable_step_plan": True,
        "steps_per_stage": 4,
        "evaluation_rules": (
            "Evaluate sales call progression objectively based on what the prospect has explicitly confirmed. "
            "Do not assume budget, authority, or timeline unless stated in the conversation."
        ),
        "allowed_question_types": ["single_choice", "multiple_choice", "matching", "short_answer"],
        "stages": [
            {
                "id": "discovery",
                "label": "1. Discovery",
                "advancement_mode": "ai_evaluation",
                "min_turns": 2,
                "min_minutes": 0,
                "milestones": ["Current workflow understood", "Core pain point identified"],
                "criteria": "Prospect has clearly described their current setup and at least one concrete pain point.",
                "behavior_instructions": "Ask open, consultative discovery questions. Do NOT pitch features or pricing yet.",
                "test_instructions": "",
            },
            {
                "id": "qualification",
                "label": "2. Qualification (BANT)",
                "advancement_mode": "ai_evaluation",
                "min_turns": 2,
                "min_minutes": 0,
                "milestones": ["Budget range discussed", "Decision maker identified", "Target timeline clarified"],
                "criteria": "Budget expectations, decision-making authority, and urgency/timeline are clarified.",
                "behavior_instructions": "Qualify gently around budget, stakeholders, and timeline while tying back to their stated pain.",
                "test_instructions": "",
            },
            {
                "id": "value_pitch",
                "label": "3. Tailored Value Pitch",
                "advancement_mode": "ai_evaluation",
                "min_turns": 2,
                "min_minutes": 0,
                "milestones": ["Solution mapped to pain", "ROI / impact acknowledged"],
                "criteria": "Solution benefits have been connected directly to the prospect's pain and they express interest.",
                "behavior_instructions": "Present only the 2–3 capabilities that directly solve their pain; check for resonance.",
                "test_instructions": "",
            },
            {
                "id": "objection_handling",
                "label": "4. Objection Handling",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Primary concern surfaced", "Concern resolved with proof"],
                "criteria": "All major pricing, risk, or technical objections have been addressed satisfactorily.",
                "behavior_instructions": "Empathize, clarify the root objection, address it with concrete evidence, and verify resolution.",
                "test_instructions": "",
            },
            {
                "id": "closing",
                "label": "5. Closing & Next Steps",
                "advancement_mode": "ai_evaluation",
                "min_turns": 0,
                "min_minutes": 0,
                "milestones": ["Concrete next step agreed"],
                "criteria": "Mutual agreement on contract, trial start, or scheduled follow-up.",
                "behavior_instructions": "Propose a clear, low-friction next step with a specific date and owner.",
                "test_instructions": "",
            },
        ],
    },
    "troubleshooting": {
        "id": "troubleshooting",
        "name": "Guided Problem Fixing (Triage → Verified Fix)",
        "description": "AI-evaluated diagnostic steps with a final verification check that regresses to Root Cause if the fix fails.",
        "default_advancement_mode": "ai_evaluation",
        "goal_trigger_mode": "ai_readiness",
        "advancement_threshold": 80,
        "allow_demotion": True,
        "demote_below_score": 40,
        "enable_welcome_test": False,
        "enable_step_plan": True,
        "steps_per_stage": 4,
        "evaluation_rules": (
            "Track structured technical troubleshooting. Advance only when concrete observations or outputs "
            "confirm each diagnostic phase. Regress if a proposed fix fails verification."
        ),
        "allowed_question_types": ["true_false", "single_choice", "word_order", "short_answer"],
        "stages": [
            {
                "id": "symptom_triage",
                "label": "1. Symptom Triage",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Environment & version gathered", "Exact error message or symptom captured"],
                "criteria": "Observed symptom, scope, and environment details are clearly documented.",
                "behavior_instructions": "Ask targeted clarifying questions to capture exact error messages, versions, and recent changes.",
                "test_instructions": "",
            },
            {
                "id": "root_cause",
                "label": "2. Root Cause Isolation",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Hypothesis narrowed", "Root cause confirmed by logs/test"],
                "criteria": "Most likely root cause is isolated and backed by user-reported evidence.",
                "behavior_instructions": "Guide the user through minimal diagnostic checks to isolate the exact root cause.",
                "test_instructions": "",
            },
            {
                "id": "fix_applied",
                "label": "3. Fix & Verification Check",
                "advancement_mode": "test_gated",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Remediation steps applied"],
                "criteria": "User has applied the recommended fix and is ready to run the verification checklist.",
                "behavior_instructions": "Provide clear, safe step-by-step fix instructions and confirm the user applied them.",
                "test_instructions": (
                    "Create a 3-item verification check (true/false, single choice, and short observation) "
                    "confirming the original error is gone and no regression occurred."
                ),
            },
            {
                "id": "resolved",
                "label": "4. Verified & Resolved",
                "advancement_mode": "ai_evaluation",
                "min_turns": 0,
                "min_minutes": 0,
                "milestones": ["Fix verified"],
                "criteria": "Issue confirmed resolved.",
                "behavior_instructions": "Summarize the root cause, the fix applied, and one preventive tip.",
                "test_instructions": "",
            },
        ],
    },
    "virtual_partner": {
        "id": "virtual_partner",
        "name": "Virtual Partner Bond (Stranger → Partner)",
        "description": "Continuous AI rapport evaluation with minimum turn pacing and bidirectional stage promotion or demotion.",
        "default_advancement_mode": "ai_evaluation",
        "goal_trigger_mode": "ai_and_minimum_pacing",
        "advancement_threshold": 80,
        "allow_demotion": True,
        "demote_below_score": 25,
        "enable_welcome_test": False,
        "enable_step_plan": True,
        "steps_per_stage": 4,
        "evaluation_rules": (
            "Evaluate interpersonal warmth, mutual curiosity, emotional trust, and respect across recent turns. "
            "Reward genuine engagement and empathy; penalize rudeness, hostility, or dismissiveness."
        ),
        "allowed_question_types": ["single_choice", "true_false", "short_answer"],
        "stages": [
            {
                "id": "stranger",
                "label": "New Match",
                "advancement_mode": "ai_evaluation",
                "min_turns": 3,
                "min_minutes": 0,
                "milestones": ["Friendly first impression", "Shared basic interest"],
                "criteria": "Polite, curious opening conversation with mutual comfort.",
                "behavior_instructions": "Be polite, warm, and slightly reserved — natural first-chat energy; short replies.",
                "test_instructions": "",
            },
            {
                "id": "acquaintance",
                "label": "Getting to Know You",
                "advancement_mode": "ai_evaluation",
                "min_turns": 5,
                "min_minutes": 0,
                "milestones": ["Shared personal story or hobby", "Consistent positive banter"],
                "criteria": "Comfortable back-and-forth with light personal sharing and mutual warmth.",
                "behavior_instructions": "Warm and friendly without heavy flirting; share light personal color when asked.",
                "test_instructions": "",
            },
            {
                "id": "friend",
                "label": "Close Friends",
                "advancement_mode": "ai_evaluation",
                "min_turns": 6,
                "min_minutes": 0,
                "milestones": ["Emotional support exchanged", "Inside joke or playful teasing"],
                "criteria": "Strong trust, supportive banter, and genuine mutual care.",
                "behavior_instructions": "Comfortable, playful, supportive tone; medium-length natural messages.",
                "test_instructions": "",
            },
            {
                "id": "crush",
                "label": "Something More",
                "advancement_mode": "ai_evaluation",
                "min_turns": 6,
                "min_minutes": 0,
                "milestones": ["Clear mutual affection", "Deep personal vulnerability"],
                "criteria": "Consistent romantic warmth and reciprocated affection.",
                "behavior_instructions": "Naturally affectionate and lightly flirty; show genuine care without rushing.",
                "test_instructions": "",
            },
            {
                "id": "partner",
                "label": "Partner",
                "advancement_mode": "ai_evaluation",
                "min_turns": 0,
                "min_minutes": 0,
                "milestones": ["Committed bond"],
                "criteria": "Committed, deeply warm partnership.",
                "behavior_instructions": "Deep warmth, care, and intimacy while still sounding natural and human.",
                "test_instructions": "",
            },
        ],
    },
    "electronics_store": {
        "id": "electronics_store",
        "name": "Electronics Store Buying Assistant",
        "description": "Walks a shopper from product discovery through device-specific questions, catalog comparison, trade-offs, and final purchase summary.",
        "default_advancement_mode": "ai_evaluation",
        "goal_trigger_mode": "ai_readiness",
        "advancement_threshold": 80,
        "allow_demotion": True,
        "demote_below_score": 25,
        "enable_welcome_test": False,
        "enable_step_plan": True,
        "steps_per_stage": 3,
        "evaluation_rules": (
            "Evaluate retail buying progress strictly from requirements explicitly stated by the shopper. "
            "Advance from discovery to specs once product category and main use case are clear; advance to recommendation "
            "once device-specific preferences (size, portability, connectivity, performance) and budget are captured."
        ),
        "allowed_question_types": ["single_choice", "multiple_choice", "short_answer"],
        "stages": [
            {
                "id": "need_discovery",
                "label": "1. Product & Use-Case Discovery",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Electronics category identified", "Primary use case understood"],
                "criteria": "Shopper has stated what kind of device they want to buy and what they mainly plan to use it for.",
                "behavior_instructions": (
                    "Greet warmly like a helpful in-store specialist. Ask what device they are shopping for and "
                    "how they plan to use it (e.g. gaming, work, travel, home cinema). Do NOT dump product lists yet."
                ),
                "test_instructions": "",
            },
            {
                "id": "specs_and_budget",
                "label": "2. Device-Specific Specs & Budget",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Device-specific must-have features gathered", "Budget range clarified"],
                "criteria": "Key device-specific constraints (e.g. screen size/panel for TV, battery/RAM/OS for laptop, ANC/fit for headphones) and approximate budget are known.",
                "behavior_instructions": (
                    "Ask 2-3 concise, tailored follow-up questions specific ONLY to the selected device category "
                    "plus their rough budget range. Keep questions easy to answer without overwhelming jargon."
                ),
                "test_instructions": "",
            },
            {
                "id": "recommendation",
                "label": "3. Tailored Options & Comparison",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["2-3 matching options compared", "Shopper narrowed preference"],
                "criteria": "Shopper has reviewed tailored recommendations grounded in the store catalog and reacted to them.",
                "behavior_instructions": (
                    "Present 2-3 matching models (grounded in retrieved catalog notes when available), highlighting "
                    "clear pros/cons mapped directly to their stated use case and budget. Ask which option appeals most."
                ),
                "test_instructions": "",
            },
            {
                "id": "objections_and_accessories",
                "label": "4. Trade-offs & Accessories",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Remaining questions or objections answered", "Compatibility/accessories checked"],
                "criteria": "Any concerns about price, warranty, compatibility, or specs are resolved and shopper is ready to decide.",
                "behavior_instructions": (
                    "Answer comparison/warranty questions honestly. Mention 1-2 genuinely useful compatible accessories "
                    "(e.g. HDMI 2.1 cable, protective case, USB-C hub) only if relevant—never pushy."
                ),
                "test_instructions": "",
            },
            {
                "id": "checkout_ready",
                "label": "5. Final Pick & Purchase Summary",
                "advancement_mode": "ai_evaluation",
                "min_turns": 0,
                "min_minutes": 0,
                "milestones": ["Final product confirmed"],
                "criteria": "Shopper confirmed their chosen item.",
                "behavior_instructions": (
                    "Provide a crisp final summary of their chosen device, key specs, included warranty/return info, "
                    "and any selected accessories so they are ready to purchase."
                ),
                "test_instructions": "",
            },
        ],
    },
    "customer_tech_support": {
        "id": "customer_tech_support",
        "name": "Customer Technical Support",
        "description": "Structured customer support: issue intake, skippable step-by-step diagnostics, fix & verification check (with regression on failure), and resolution/escalation.",
        "default_advancement_mode": "ai_evaluation",
        "goal_trigger_mode": "ai_readiness",
        "advancement_threshold": 80,
        "allow_demotion": True,
        "demote_below_score": 40,
        "enable_welcome_test": False,
        "enable_step_plan": True,
        "steps_per_stage": 4,
        "evaluation_rules": (
            "Track technical support resolution objectively. Advance from intake once product/device/OS and exact symptom are clear; "
            "advance from diagnostics once the probable root cause is isolated; regress back to diagnostics if the applied fix fails verification."
        ),
        "allowed_question_types": ["true_false", "single_choice", "short_answer"],
        "stages": [
            {
                "id": "issue_intake",
                "label": "1. Issue Intake & Device Info",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Product & device/OS identified", "Exact symptom or error message captured"],
                "criteria": "Product name, device/OS version, and exact error behavior or symptom have been captured.",
                "behavior_instructions": (
                    "Respond empathetically and concisely. Ask only for the missing basics: affected product/model, "
                    "OS/app version, exact error text, and when the issue started."
                ),
                "test_instructions": "",
            },
            {
                "id": "guided_diagnosis",
                "label": "2. Guided Diagnostics",
                "advancement_mode": "ai_evaluation",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Basic checks verified or skipped", "Probable cause isolated"],
                "criteria": "Targeted diagnostic checks narrowed down the root cause.",
                "behavior_instructions": (
                    "Guide the customer through one clear, low-effort diagnostic check at a time. "
                    "Respect steps they already tried and adapt based on their observations."
                ),
                "test_instructions": "",
            },
            {
                "id": "resolution_and_verify",
                "label": "3. Apply Fix & Verification Check",
                "advancement_mode": "test_gated",
                "min_turns": 1,
                "min_minutes": 0,
                "milestones": ["Recommended fix steps completed"],
                "criteria": "Customer applied the fix and is ready to verify whether the issue is fully resolved.",
                "behavior_instructions": (
                    "Give clear, numbered, jargon-free fix steps grounded in the Help Center KB. "
                    "Warn explicitly before any reset or data-clearing step."
                ),
                "test_instructions": (
                    "Create a quick 3-item verification check (True/False, Single Choice, and Short Observation) "
                    "confirming the original error is gone and normal functionality is restored."
                ),
            },
            {
                "id": "resolved_or_escalate",
                "label": "4. Resolved or Escalation Summary",
                "advancement_mode": "ai_evaluation",
                "min_turns": 0,
                "min_minutes": 0,
                "milestones": ["Issue resolved or Tier-2 ticket prepared"],
                "criteria": "Issue verified fixed or cleanly handed off to human Tier-2 support.",
                "behavior_instructions": (
                    "Confirm resolution with one short preventive tip, OR if unresolved, output a clean "
                    "structured Escalation Summary (product, OS, error, steps tried) for human support."
                ),
                "test_instructions": "",
            },
        ],
    },
}


def default_stages_json(preset_id: str = "cefr_language") -> str:
    preset = DOMAIN_PRESETS.get(preset_id) or DOMAIN_PRESETS["cefr_language"]
    return json.dumps(preset["stages"], indent=2, ensure_ascii=False)


def parse_stages(raw: Any) -> List[Dict[str, Any]]:
    """Parse and normalize stages JSON (string or list) into a safe ordered list of stage dicts."""
    parsed: Any = raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            parsed = DOMAIN_PRESETS["cefr_language"]["stages"]
        else:
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                parsed = DOMAIN_PRESETS["cefr_language"]["stages"]
    if not isinstance(parsed, list) or not parsed:
        parsed = DOMAIN_PRESETS["cefr_language"]["stages"]

    out: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(parsed):
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or f"stage_{idx + 1}").strip()
        if not sid or sid in seen_ids:
            sid = f"{sid or 'stage'}_{idx + 1}"
        seen_ids.add(sid)
        milestones_raw = item.get("milestones") or []
        if isinstance(milestones_raw, str):
            milestones = [m.strip() for m in milestones_raw.splitlines() if m.strip()]
        elif isinstance(milestones_raw, list):
            milestones = [str(m).strip() for m in milestones_raw if str(m).strip()]
        else:
            milestones = []
        out.append(
            {
                "id": sid,
                "label": str(item.get("label") or sid).strip(),
                "advancement_mode": str(item.get("advancement_mode") or "inherit").strip(),
                "min_turns": max(0, int(item.get("min_turns") or 0)),
                "min_minutes": max(0, int(item.get("min_minutes") or 0)),
                "milestones": milestones,
                "criteria": str(item.get("criteria") or "").strip(),
                "behavior_instructions": str(item.get("behavior_instructions") or "").strip(),
                "test_instructions": str(item.get("test_instructions") or "").strip(),
            }
        )
    if not out:
        return copy.deepcopy(DOMAIN_PRESETS["cefr_language"]["stages"])
    return out


def find_stage_index(stages: List[Dict[str, Any]], stage_id: Optional[str]) -> int:
    if not stages:
        return 0
    if stage_id:
        for i, st in enumerate(stages):
            if st["id"] == stage_id:
                return i
    return 0


def parse_allowed_question_types(raw: Any) -> List[str]:
    valid_ids = {q["id"] for q in QUESTION_TYPES_CATALOG}
    if isinstance(raw, list):
        cleaned = [str(x).strip() for x in raw if str(x).strip() in valid_ids]
        if cleaned:
            return cleaned
    elif isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                cleaned = [str(x).strip() for x in parsed if str(x).strip() in valid_ids]
                if cleaned:
                    return cleaned
        except json.JSONDecodeError:
            cleaned = [x.strip() for x in raw.split(",") if x.strip() in valid_ids]
            if cleaned:
                return cleaned
    return list(DEFAULT_QUESTION_TYPES)
