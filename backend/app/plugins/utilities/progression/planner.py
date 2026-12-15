"""Dynamic Step-by-Step Progression Plan Generator, Teaching -> Checking Sub-Phases,
Step Achievements, and Non-Linear Step Navigation Engine.
"""
from __future__ import annotations

import copy
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.engine.llm_helper import call_llm_batch

from .exam_toolbox import _parse_json_object

logger = logging.getLogger(__name__)

_STAGE_PREFIX_RE = re.compile(
    r"^(?:A[12]|B[12]|C[12])(?:\s*[—–-]\s*[^:]{1,48})?\s*:\s*",
    re.IGNORECASE,
)


def _clean_step_title(raw_title: str, fallback: str) -> str:
    cleaned = _STAGE_PREFIX_RE.sub("", str(raw_title or "").strip()).strip()
    return cleaned or fallback

# Navigation regex patterns
_GOTO_STEP_RE = re.compile(
    r"\b(?:go\s+back\s+to|jump\s+(?:back\s+)?to|redo|re-do|repeat|review|revisit|do|start)\s+step\s*#?\s*(\d+)\b"
    r"|\bstep\s*#?\s*(\d+)\s+again\b",
    re.IGNORECASE,
)
_SKIP_WITH_TEST_RE = re.compile(
    r"\b(?:skip\s+(?:this\s+|current\s+)?(?:step(?:\s*\d+)?\s+)?)?(?:with|via|by)\s+(?:a\s+)?(?:step\s+)?(?:test|exam|quiz)\b"
    r"|\btest\s+me\s+(?:on\s+)?(?:this\s+|current\s+)?step\b"
    r"|\btest\s+out\s+of\s+(?:this\s+)?step\b",
    re.IGNORECASE,
)
_SKIP_DIRECT_RE = re.compile(
    r"\b(?:just\s+)?skip\s+(?:this\s+|current\s+)?step(?:\s*\d+)?\b"
    r"|\bskip\s+to\s+(?:the\s+)?next\s+step\b",
    re.IGNORECASE,
)
_FINISH_REVISIT_RE = re.compile(
    r"\b(?:that'?s\s+enough|i'?m\s+done|done\s+(?:with\s+)?(?:reviewing|redoing|this\s+step|step\s*\d+)|"
    r"enough\s+for\s+(?:this\s+)?step(?:\s*\d+)?|finish\s+(?:review|revisit|step\s*\d+))\b",
    re.IGNORECASE,
)
_CHOOSE_UNFINISHED_RE = re.compile(
    r"\b(?:unfinished|where\s+i\s+left\s+off|resume|come\s+back\s+to\s+step|jump\s+back\s+to\s+step|"
    r"back\s+to\s+step\s*\d+|latest\s+step|new\s+step|skip\s+to\s+unfinished)\b",
    re.IGNORECASE,
)
_CHOOSE_SEQUENTIAL_RE = re.compile(
    r"\b(?:following\s+steps|next\s+steps\s+again|in\s+order|sequential|continue\s+(?:redoing|reviewing|from\s+here)|"
    r"do\s+(?:the\s+)?(?:rest|next|following)\s+again|step\s+by\s+step)\b",
    re.IGNORECASE,
)
_NEXT_SUBPHASE_RE = re.compile(
    r"\b(?:next\s+(?:lesson\s+)?part|next\s+sub-?phase|continue\s+(?:the\s+)?lesson|move\s+to\s+part\s+\d+)\b",
    re.IGNORECASE,
)
_START_CHECKING_RE = re.compile(
    r"\b(?:start\s+(?:the\s+|my\s+)?exercises|ready\s+(?:for|to)\s+(?:the\s+|my\s+)?(?:practice|exercises|check|questions|quiz)|"
    r"give\s+me\s+(?:the\s+|some\s+)?exercises|let'?s\s+do\s+(?:the\s+|some\s+)?exercises|check\s+my\s+understanding)\b",
    re.IGNORECASE,
)
_BACK_TO_TEACHING_RE = re.compile(
    r"\b(?:back\s+to\s+(?:teaching|lesson|explanation)|"
    r"explain\s+(?:(?:this|that|the)\s+)?(?:(?:rule|topic|part|concept|grammar|lesson)\s+)?again|"
    r"teach\s+(?:me\s+)?(?:this|that|again)|show\s+(?:me\s+)?the\s+lesson\s+again)\b",
    re.IGNORECASE,
)


def detect_step_navigation_intent(
    user_text: str,
    *,
    is_revisiting: bool = False,
    awaiting_post_revisit_choice: bool = False,
    frontier_step_index: Optional[int] = None,
    enable_teach_and_check: bool = False,
    active_step_mode: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Detect explicit conversational step & sub-phase navigation commands."""
    text = (user_text or "").strip()
    if not text:
        return None

    # 1. Post-revisit choice (redo following steps vs return to unfinished frontier)
    if awaiting_post_revisit_choice:
        m_goto = _GOTO_STEP_RE.search(text)
        if m_goto:
            num = int(m_goto.group(1) or m_goto.group(2))
            if frontier_step_index and num == frontier_step_index:
                return {"action": "choose_unfinished"}
            return {"action": "goto_step", "step_index": num}
        if _CHOOSE_SEQUENTIAL_RE.search(text):
            return {"action": "choose_sequential"}
        if _CHOOSE_UNFINISHED_RE.search(text):
            return {"action": "choose_unfinished"}
        return None

    # 2. Skip with test (before direct skip)
    if _SKIP_WITH_TEST_RE.search(text):
        return {"action": "skip_with_test"}

    # 3. Direct skip
    if _SKIP_DIRECT_RE.search(text):
        return {"action": "skip_direct"}

    # 4. Jump back / redo specific step N
    m = _GOTO_STEP_RE.search(text)
    if m:
        num = int(m.group(1) or m.group(2))
        if num >= 1:
            return {"action": "goto_step", "step_index": num}

    # 5. Finish revisit early
    if is_revisiting and _FINISH_REVISIT_RE.search(text):
        return {"action": "finish_revisit"}

    # 6. Teaching <-> Checking internal sub-phase transitions
    if enable_teach_and_check:
        if _BACK_TO_TEACHING_RE.search(text):
            return {"action": "back_to_teaching"}
        if active_step_mode == "teaching" and _START_CHECKING_RE.search(text):
            return {"action": "start_checking"}
        if active_step_mode == "teaching" and _NEXT_SUBPHASE_RE.search(text):
            return {"action": "next_subphase"}

    return None


def first_unfinished_step_index(plan: Optional[Dict[str, Any]]) -> Optional[int]:
    if not isinstance(plan, dict):
        return None
    for st in plan.get("steps") or []:
        if not st.get("ever_completed"):
            return int(st["index"])
    return None


def are_all_steps_completed(plan: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(plan, dict):
        return False
    steps = plan.get("steps") or []
    return bool(steps) and all(bool(st.get("ever_completed")) for st in steps)


def compute_plan_progress_pct(plan: Optional[Dict[str, Any]]) -> int:
    if not isinstance(plan, dict):
        return 0
    steps = plan.get("steps") or []
    if not steps:
        return 0
    done = sum(1 for st in steps if st.get("ever_completed"))
    return round((done / len(steps)) * 100)


def get_step_by_index(plan: Optional[Dict[str, Any]], step_index: int) -> Optional[Dict[str, Any]]:
    if not isinstance(plan, dict):
        return None
    for st in plan.get("steps") or []:
        if int(st.get("index", 0)) == int(step_index):
            return st
    return None


def get_active_step(plan: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(plan, dict):
        return None
    idx = int(plan.get("active_step_index") or 1)
    return get_step_by_index(plan, idx)


def get_active_subphase(step: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(step, dict):
        return None
    subs = step.get("sub_phases") or []
    if not subs:
        return None
    idx = int(step.get("active_subphase_index") or 1)
    for sp in subs:
        if int(sp.get("index", 0)) == idx:
            return sp
    return subs[0]


def _reset_step_to_teaching_start(step: Dict[str, Any], enable_teach_and_check: bool) -> None:
    if enable_teach_and_check and step.get("sub_phases"):
        step["step_mode"] = "teaching"
        step["active_subphase_index"] = 1
        for sp in step["sub_phases"]:
            sp["completed"] = False


def advance_teaching_subphase(plan: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    """Complete the active teaching sub-phase; move to next sub-phase or switch to 'checking'."""
    p = copy.deepcopy(plan)
    cur = get_active_step(p)
    if cur is None:
        return p, "noop"
    subs = cur.get("sub_phases") or []
    if not subs:
        cur["step_mode"] = "checking"
        return p, "entered_checking"

    cur_sp_idx = int(cur.get("active_subphase_index") or 1)
    for sp in subs:
        if int(sp.get("index", 0)) == cur_sp_idx:
            sp["completed"] = True

    if cur_sp_idx < len(subs):
        cur["active_subphase_index"] = cur_sp_idx + 1
        cur["step_mode"] = "teaching"
        return p, "advanced_subphase"

    cur["step_mode"] = "checking"
    return p, "entered_checking"


def switch_step_mode(plan: Dict[str, Any], target_mode: str) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Switch the active step between 'teaching' and 'checking'."""
    p = copy.deepcopy(plan)
    cur = get_active_step(p)
    if cur is None:
        return p, None
    if target_mode == "checking":
        for sp in cur.get("sub_phases") or []:
            sp["completed"] = True
        cur["step_mode"] = "checking"
    else:
        cur["step_mode"] = "teaching"
        subs = cur.get("sub_phases") or []
        inc = next((int(sp["index"]) for sp in subs if not sp.get("completed")), len(subs) or 1)
        cur["active_subphase_index"] = inc
        for sp in subs:
            if int(sp.get("index", 0)) == inc:
                sp["completed"] = False
    return p, cur


def unlock_step_achievements(
    plan: Dict[str, Any],
    *,
    step_index: Optional[int] = None,
    achievement_ids: Optional[List[str]] = None,
    unlock_all_for_step: bool = False,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Unlock matching achievements on a step and return newly unlocked achievement dicts."""
    p = copy.deepcopy(plan)
    idx = int(step_index or p.get("active_step_index") or 1)
    step = get_step_by_index(p, idx)
    if step is None:
        return p, []

    target_ids = {str(x).strip().lower() for x in (achievement_ids or []) if str(x).strip()}
    newly_unlocked: List[Dict[str, Any]] = []
    now_iso = datetime.now(timezone.utc).isoformat()

    for ach in step.get("achievements") or []:
        aid = str(ach.get("id") or "").strip().lower()
        title_low = str(ach.get("title") or "").strip().lower()
        should_unlock = unlock_all_for_step or (aid in target_ids) or (title_low in target_ids)
        if should_unlock and not ach.get("unlocked"):
            ach["unlocked"] = True
            ach["unlocked_at"] = now_iso
            newly_unlocked.append(
                {
                    "id": ach["id"],
                    "title": ach["title"],
                    "category": ach.get("category", "skill"),
                    "stage_id": p.get("from_stage_id", ""),
                    "step_index": idx,
                    "target_items": list(ach.get("target_items") or []),
                    "unlocked_at": now_iso,
                }
            )
        elif should_unlock and ach.get("unlocked"):
            # Ensure already-unlocked items can still sync to cumulative shelf if needed
            newly_unlocked.append(
                {
                    "id": ach["id"],
                    "title": ach["title"],
                    "category": ach.get("category", "skill"),
                    "stage_id": p.get("from_stage_id", ""),
                    "step_index": idx,
                    "target_items": list(ach.get("target_items") or []),
                    "unlocked_at": ach.get("unlocked_at") or now_iso,
                }
            )
    return p, newly_unlocked


def merge_unlocked_achievements(existing: List[Dict[str, Any]], new_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = list(existing or [])
    seen = {(str(x.get("stage_id", "")), str(x.get("id", "")), str(x.get("title", ""))) for x in out if isinstance(x, dict)}
    for item in new_items:
        key = (str(item.get("stage_id", "")), str(item.get("id", "")), str(item.get("title", "")))
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def jump_to_step(plan: Dict[str, Any], target_index: int) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Jump to any step 1..K without losing saved completion state on any step."""
    p = copy.deepcopy(plan)
    steps = p.get("steps") or []
    if not steps:
        return p, None
    clamped = max(1, min(len(steps), int(target_index)))
    target = get_step_by_index(p, clamped)
    if target is None:
        return p, None

    frontier = first_unfinished_step_index(p)
    p["active_step_index"] = clamped
    p["awaiting_post_revisit_choice"] = False
    p["sequential_redo_mode"] = False
    teach_enabled = bool(p.get("enable_teach_and_check", False))

    if target.get("ever_completed"):
        p["is_revisiting"] = True
        p["resume_frontier_step_index"] = frontier
        target["revisit_progress"] = 0
        target["revisit_count"] = int(target.get("revisit_count") or 0) + 1
        _reset_step_to_teaching_start(target, teach_enabled)
    else:
        p["is_revisiting"] = False
        p["resume_frontier_step_index"] = None
        if target.get("status") == "pending":
            target["status"] = "in_progress"
            _reset_step_to_teaching_start(target, teach_enabled)

    return p, target


def _handle_revisit_completion(p: Dict[str, Any], finished_idx: int) -> Tuple[Dict[str, Any], str]:
    steps = p.get("steps") or []
    frontier = first_unfinished_step_index(p)
    next_seq = finished_idx + 1
    teach_enabled = bool(p.get("enable_teach_and_check", False))

    if p.get("sequential_redo_mode"):
        if next_seq <= len(steps):
            nxt = get_step_by_index(p, next_seq)
            p["active_step_index"] = next_seq
            if nxt and not nxt.get("ever_completed"):
                p["is_revisiting"] = False
                p["sequential_redo_mode"] = False
                p["resume_frontier_step_index"] = None
                nxt["status"] = "in_progress"
                _reset_step_to_teaching_start(nxt, teach_enabled)
                return p, "resumed_frontier"
            if nxt:
                nxt["revisit_progress"] = 0
                nxt["revisit_count"] = int(nxt.get("revisit_count") or 0) + 1
                _reset_step_to_teaching_start(nxt, teach_enabled)
            return p, "continued_sequential"
        p["is_revisiting"] = False
        p["sequential_redo_mode"] = False
        return p, "all_done"

    if frontier is not None and frontier != next_seq and next_seq <= len(steps):
        p["awaiting_post_revisit_choice"] = True
        p["last_revisited_step_index"] = finished_idx
        p["resume_frontier_step_index"] = frontier
        return p, "ask_post_revisit_choice"

    if frontier is None and next_seq <= len(steps):
        p["awaiting_post_revisit_choice"] = True
        p["last_revisited_step_index"] = finished_idx
        p["resume_frontier_step_index"] = None
        return p, "ask_post_revisit_choice"

    p["is_revisiting"] = False
    p["awaiting_post_revisit_choice"] = False
    p["resume_frontier_step_index"] = None
    if frontier is not None:
        p["active_step_index"] = frontier
        nxt = get_step_by_index(p, frontier)
        if nxt and nxt.get("status") == "pending":
            nxt["status"] = "in_progress"
            _reset_step_to_teaching_start(nxt, teach_enabled)
        return p, "resumed_frontier"
    return p, "all_done"


def complete_active_step(
    plan: Dict[str, Any],
    *,
    mastery_score: int = 85,
    status: str = "completed",
) -> Tuple[Dict[str, Any], str]:
    """Mark the active step complete (or finish revisit) and compute next navigation event."""
    p = copy.deepcopy(plan)
    cur_idx = int(p.get("active_step_index") or 1)
    cur = get_step_by_index(p, cur_idx)
    if cur is None:
        return p, "noop"

    teach_enabled = bool(p.get("enable_teach_and_check", False))
    now_iso = datetime.now(timezone.utc).isoformat()

    # Mark sub-phases and achievements completed when mastered/passed
    if status in ("completed", "passed_by_test"):
        for sp in cur.get("sub_phases") or []:
            sp["completed"] = True
        for ach in cur.get("achievements") or []:
            if not ach.get("unlocked"):
                ach["unlocked"] = True
                ach["unlocked_at"] = now_iso

    if p.get("is_revisiting"):
        cur["revisit_progress"] = 100
        cur["mastery_score"] = max(int(cur.get("mastery_score") or 0), int(mastery_score))
        return _handle_revisit_completion(p, cur_idx)

    cur["status"] = status
    cur["ever_completed"] = True
    cur["mastery_score"] = max(int(cur.get("mastery_score") or 0), int(mastery_score))
    cur["completed_at"] = cur.get("completed_at") or now_iso

    nxt_idx = first_unfinished_step_index(p)
    if nxt_idx is not None:
        p["active_step_index"] = nxt_idx
        nxt = get_step_by_index(p, nxt_idx)
        if nxt and nxt.get("status") == "pending":
            nxt["status"] = "in_progress"
            _reset_step_to_teaching_start(nxt, teach_enabled)
        return p, "advanced_next_step"

    return p, "all_steps_completed"


def finish_revisit_early(plan: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    p = copy.deepcopy(plan)
    cur_idx = int(p.get("active_step_index") or 1)
    return _handle_revisit_completion(p, cur_idx)


def resolve_post_revisit_choice(plan: Dict[str, Any], choice: str) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    p = copy.deepcopy(plan)
    p["awaiting_post_revisit_choice"] = False
    frontier = first_unfinished_step_index(p)
    last_rev = int(p.get("last_revisited_step_index") or p.get("active_step_index") or 1)
    steps = p.get("steps") or []
    teach_enabled = bool(p.get("enable_teach_and_check", False))

    if choice == "sequential" and last_rev + 1 <= len(steps):
        nxt_idx = last_rev + 1
        p["active_step_index"] = nxt_idx
        nxt = get_step_by_index(p, nxt_idx)
        if nxt and nxt.get("ever_completed"):
            p["is_revisiting"] = True
            p["sequential_redo_mode"] = True
            nxt["revisit_progress"] = 0
            nxt["revisit_count"] = int(nxt.get("revisit_count") or 0) + 1
            _reset_step_to_teaching_start(nxt, teach_enabled)
        else:
            p["is_revisiting"] = False
            p["sequential_redo_mode"] = False
            if nxt:
                nxt["status"] = "in_progress"
                _reset_step_to_teaching_start(nxt, teach_enabled)
        return p, nxt

    p["is_revisiting"] = False
    p["sequential_redo_mode"] = False
    p["resume_frontier_step_index"] = None
    if frontier is not None:
        p["active_step_index"] = frontier
        nxt = get_step_by_index(p, frontier)
        if nxt and nxt.get("status") == "pending":
            nxt["status"] = "in_progress"
            _reset_step_to_teaching_start(nxt, teach_enabled)
        return p, nxt
    return p, get_active_step(p)


def skip_active_step_direct(plan: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    p = copy.deepcopy(plan)
    if p.get("is_revisiting"):
        return finish_revisit_early(p)
    return complete_active_step(p, mastery_score=0, status="skipped")


def _build_default_subphases(title: str, subphases_count: int) -> List[Dict[str, Any]]:
    cnt = max(1, min(5, int(subphases_count or 3)))
    templates = [
        (
            "Core Vocabulary, Pronunciation & Grammar Foundation",
            f"Present a structured vocabulary table (with articles/gender, pronunciation tips, and translations) plus the core grammar rules and full conjugation/agreement table for '{title}'.",
            f"Include a Markdown vocabulary table (6–10 high-frequency items), full grammar/conjugation table, and 3–4 illustrative example sentences for '{title}'.",
        ),
        (
            "Grammar in Action & Authentic Mini-Dialogue",
            f"Show '{title}' inside a realistic 4–6 line everyday dialogue or short text with translations, explain how the target patterns work in context, and add a brief cultural/pragmatic note.",
            f"Provide a natural 4–6 line situational dialogue illustrating '{title}' with line-by-line translations and highlighted target phrases.",
        ),
        (
            "Common Traps, Contrasts & Guided Warm-Up",
            f"Contrast tricky pairs and highlight 2–3 frequent learner mistakes/false friends in '{title}', recap the unit cheat-sheet, and give 2–3 gentle guided warm-up sentences before interactive exercises.",
            f"Show 2–3 'Common mistake vs Correct form' pairs plus 2–3 short guided warm-up prompts for '{title}'.",
        ),
        (
            "Extended Variations & Nuances",
            f"Explore useful exceptions, register shifts, and regional variations related to '{title}'.",
            f"Show 3–4 contrasting examples highlighting register or structural variations of '{title}'.",
        ),
        (
            "Unit Synthesis Before Practice",
            f"Recap all target achievements for '{title}' in a compact cheat-sheet and invite any last questions before interactive exercises.",
            f"Summarize the key patterns and vocabulary of '{title}' in a quick reference table.",
        ),
    ]
    out: List[Dict[str, Any]] = []
    for i in range(cnt):
        sp_title, sp_points, sp_hint = templates[min(i, len(templates) - 1)]
        out.append(
            {
                "index": i + 1,
                "title": f"{sp_title} — {title}",
                "teaching_points": sp_points,
                "examples_hint": sp_hint,
                "completed": False,
            }
        )
    return out


def _build_default_achievements(step_idx: int, title: str) -> List[Dict[str, Any]]:
    return [
        {
            "id": f"ach_{step_idx}_1",
            "title": f"{title} — Key Terms & Concepts",
            "category": "knowledge",
            "target_items": [f"Core terminology of {title}", f"Usage examples of {title}"],
            "unlocked": False,
            "unlocked_at": None,
        },
        {
            "id": f"ach_{step_idx}_2",
            "title": f"{title} — Practical Application",
            "category": "skill",
            "target_items": [f"Apply {title} accurately in context"],
            "unlocked": False,
            "unlocked_at": None,
        },
    ]


def build_deterministic_fallback_plan(
    *,
    current_stage: Dict[str, Any],
    next_stage: Optional[Dict[str, Any]],
    steps_count: int,
    enable_teach_and_check: bool = False,
    subphases_count: int = 3,
) -> Dict[str, Any]:
    """Build a clean step plan deterministically from the stage's milestones & criteria."""
    count = max(2, min(12, int(steps_count or 10)))
    milestones = list(current_stage.get("milestones") or [])
    to_label = next_stage["label"] if next_stage else f"{current_stage['label']} Mastery"
    to_id = next_stage["id"] if next_stage else current_stage["id"]

    steps: List[Dict[str, Any]] = []
    for idx in range(count):
        if idx < len(milestones):
            title = milestones[idx]
            guidance = f"Guide the learner systematically through '{title}' with structured vocabulary/grammar tables, authentic dialogue examples, common-mistake notes, and communicative practice."
            criteria = f"Learner demonstrates accurate, contextual competence in '{title}'."
        elif idx == count - 1:
            title = f"Integrated {current_stage['id']} Review & Exam Preparation"
            guidance = f"Synthesize all {current_stage['id']} skills in realistic communicative tasks to prepare for advancing to {to_label}."
            criteria = current_stage.get("criteria") or f"Learner consistently meets {current_stage['label']} criteria."
        else:
            title = f"{current_stage['id']} Core Practice & Consolidation ({idx + 1})"
            guidance = f"Consolidate fluency and address gaps in {current_stage['label']} skills."
            criteria = current_stage.get("criteria") or "Demonstrates steady progress."

        steps.append(
            {
                "index": idx + 1,
                "id": f"step_{idx + 1}",
                "title": title,
                "guidance": guidance,
                "criteria": criteria,
                "step_mode": "teaching" if enable_teach_and_check else "checking",
                "active_subphase_index": 1,
                "sub_phases": _build_default_subphases(title, subphases_count) if enable_teach_and_check else [],
                "achievements": _build_default_achievements(idx + 1, title),
                "checking_attempts": 0,
                "status": "in_progress" if idx == 0 else "pending",
                "ever_completed": False,
                "mastery_score": 0,
                "revisit_progress": 0,
                "revisit_count": 0,
                "completed_at": None,
            }
        )

    return {
        "plan_id": str(uuid.uuid4()),
        "from_stage_id": current_stage["id"],
        "from_stage_label": current_stage["label"],
        "to_stage_id": to_id,
        "to_stage_label": to_label,
        "overview": f"{len(steps)}-step progression path from {current_stage['label']} to {to_label}.",
        "enable_teach_and_check": enable_teach_and_check,
        "active_step_index": 1,
        "is_revisiting": False,
        "sequential_redo_mode": False,
        "awaiting_post_revisit_choice": False,
        "last_revisited_step_index": None,
        "resume_frontier_step_index": None,
        "steps": steps,
    }


async def generate_stage_plan(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    current_stage: Dict[str, Any],
    next_stage: Optional[Dict[str, Any]],
    evaluation_rules: str,
    steps_count: int,
    weak_areas: Optional[List[str]] = None,
    enable_teach_and_check: bool = False,
    subphases_count: int = 3,
    explanation_language: str = "English",
) -> Dict[str, Any]:
    """Generate a tailored K-step progression plan (with teaching sub-phases & achievements)."""
    fallback = build_deterministic_fallback_plan(
        current_stage=current_stage,
        next_stage=next_stage,
        steps_count=steps_count,
        enable_teach_and_check=enable_teach_and_check,
        subphases_count=subphases_count,
    )
    if not provider_id:
        return fallback

    count = max(2, min(12, int(steps_count or 10)))
    sp_cnt = max(1, min(5, int(subphases_count or 3)))
    to_label = next_stage["label"] if next_stage else f"{current_stage['label']} Mastery"
    to_id = next_stage["id"] if next_stage else current_stage["id"]

    subphase_schema_hint = (
        f""",
      "sub_phases": [
        {{
          "title": "Lesson part title (generate {sp_cnt} progressive textbook-grade teaching parts: e.g. Part 1 Core Vocabulary, Pronunciation & Grammar Table; Part 2 Authentic Mini-Dialogue & Context; Part 3 Common Traps, Contrasts & Guided Warm-Up)",
          "teaching_points": "Specific grammar rules, conjugation/agreement patterns, lexical sets, and pragmatic nuances to teach thoroughly in this part",
          "examples_hint": "Exact textbook elements to include (e.g., 8-word vocabulary table with articles/gender, full conjugation table, 4-6 line situational dialogue, or mistake-vs-correct contrast)"
        }}
      ]"""
        if enable_teach_and_check
        else ""
    )

    sys_prompt = f"""\
You are an expert curriculum and progression planner modeled on accredited university/institute courses (e.g., Instituto Cervantes PCIC, DELE, Aula Internacional Plus).
Create a thorough, textbook-grade, ordered {count}-step syllabus for mastering the CURRENT STAGE ({current_stage['id']} — {current_stage['label']}) so the learner is genuinely ready to advance to {to_id}.
For every step, define 2–3 concrete `achievements` with specific target vocabulary, verb paradigms, grammar structures, or communicative skills to master.
Return STRICT JSON ONLY (no markdown fences):
{{
  "overview": "1-sentence summary of this {current_stage['id']} syllabus",
  "steps": [
    {{
      "title": "Clean thematic & grammatical unit title (NO stage prefix!)",
      "guidance": "What the instructor should teach, contrast, and practice in this unit (1-2 specific sentences)",
      "criteria": "Concrete communicative & grammatical performance required to complete this unit (1 sentence)",
      "achievements": [
        {{
          "title": "Specific badge name (e.g. 'Greetings, Introductions & Pronunciation' or 'Regular -ar/-er/-ir Conjugation')",
          "category": "vocabulary" | "grammar" | "skill" | "milestone",
          "target_items": ["concrete word/verb/pattern 1", "concrete word/verb/pattern 2", "..."]
        }}
      ]{subphase_schema_hint}
    }}
  ]
}}
Rules:
- Generate EXACTLY {count} progressive units ordered from foundational to integrated synthesis, covering ALL provided stage milestones thoroughly (do not skip milestones or collapse distinct grammar units together).
- CRITICAL LABELING RULE: Every step belongs to the CURRENT STAGE ({current_stage['id']}) syllabus. NEVER prefix step titles with stage IDs or labels (do NOT write '{current_stage['id']}:', '{to_id}:', or '{to_label}:' in any step title!).
- Make target_items rich and concrete (6–10 specific target-language words, endings, connectors, or patterns per achievement), not vague placeholders.
- Address any diagnosed weak areas early in the sequence.
"""
    user_payload = (
        f"CURRENT STAGE TO MASTER: {current_stage['label']} ({current_stage['id']})\n"
        f"NEXT TARGET STAGE (AFTER COMPLETING THIS SYLLABUS): {to_label} ({to_id})\n"
        f"LEARNER MAIN EXPLANATION LANGUAGE: {explanation_language} (Write overview, step titles, guidance, sub-phase titles, and achievement titles strictly in {explanation_language}; keep target-language vocabulary/patterns in the target language.)\n"
        f"STAGE CRITERIA: {current_stage.get('criteria', '')}\n"
        f"OFFICIAL STAGE MILESTONES TO COVER: {json.dumps(current_stage.get('milestones') or [], ensure_ascii=False)}\n"
        f"GLOBAL RULES: {evaluation_rules}\n"
        f"DIAGNOSED WEAK AREAS TO PRIORITIZE: {', '.join(weak_areas or []) or 'None yet'}"
    )

    try:
        raw = (
            await call_llm_batch(
                primary_provider_id=provider_id,
                failover_provider_id=failover_provider_id,
                system_prompt=sys_prompt,
                user_text=user_payload,
                temperature=0.3,
                max_tokens=6000,
                response_format_mode="json_object",
            )
            or ""
        )
        parsed = _parse_json_object(raw)
        raw_steps = parsed.get("steps")
        if isinstance(raw_steps, list) and len(raw_steps) >= 2:
            steps: List[Dict[str, Any]] = []
            for idx, item in enumerate(raw_steps[:count]):
                if not isinstance(item, dict):
                    continue
                title = _clean_step_title(item.get("title"), f"Step {idx + 1}")

                # Parse achievements
                raw_achs = item.get("achievements") if isinstance(item.get("achievements"), list) else []
                achs: List[Dict[str, Any]] = []
                for a_idx, ach in enumerate(raw_achs[:4]):
                    if not isinstance(ach, dict):
                        continue
                    atitle = str(ach.get("title") or "").strip()
                    if not atitle:
                        continue
                    t_items = [str(t).strip() for t in (ach.get("target_items") or []) if str(t).strip()]
                    achs.append(
                        {
                            "id": f"ach_{idx + 1}_{a_idx + 1}",
                            "title": atitle,
                            "category": str(ach.get("category") or "skill").strip(),
                            "target_items": t_items[:12],
                            "unlocked": False,
                            "unlocked_at": None,
                        }
                    )
                if not achs:
                    achs = _build_default_achievements(idx + 1, title)

                # Parse teaching sub-phases
                subs: List[Dict[str, Any]] = []
                if enable_teach_and_check:
                    raw_subs = item.get("sub_phases") if isinstance(item.get("sub_phases"), list) else []
                    for s_idx, sp in enumerate(raw_subs[:sp_cnt]):
                        if not isinstance(sp, dict):
                            continue
                        sptitle = str(sp.get("title") or f"Part {s_idx + 1}").strip()
                        subs.append(
                            {
                                "index": s_idx + 1,
                                "title": sptitle,
                                "teaching_points": str(sp.get("teaching_points") or "").strip(),
                                "examples_hint": str(sp.get("examples_hint") or "").strip(),
                                "completed": False,
                            }
                        )
                    if not subs:
                        subs = _build_default_subphases(title, sp_cnt)

                steps.append(
                    {
                        "index": idx + 1,
                        "id": f"step_{idx + 1}",
                        "title": title,
                        "guidance": str(item.get("guidance") or "").strip(),
                        "criteria": str(item.get("criteria") or "").strip(),
                        "step_mode": "teaching" if enable_teach_and_check else "checking",
                        "active_subphase_index": 1,
                        "sub_phases": subs,
                        "achievements": achs,
                        "checking_attempts": 0,
                        "status": "in_progress" if idx == 0 else "pending",
                        "ever_completed": False,
                        "mastery_score": 0,
                        "revisit_progress": 0,
                        "revisit_count": 0,
                        "completed_at": None,
                    }
                )
            if len(steps) >= 2:
                return {
                    **fallback,
                    "overview": str(parsed.get("overview") or fallback["overview"]).strip(),
                    "steps": steps,
                }
    except Exception as exc:
        logger.warning("Dynamic stage plan generation failed (using deterministic fallback): %s", exc)

    return fallback


def format_plan_roadmap_markdown(plan: Optional[Dict[str, Any]]) -> str:
    """Format the step-by-step plan, active teaching sub-phase/checking mode, and target achievements."""
    if not isinstance(plan, dict) or not plan.get("steps"):
        return ""
    active_idx = int(plan.get("active_step_index") or 1)
    is_rev = bool(plan.get("is_revisiting"))
    teach_enabled = bool(plan.get("enable_teach_and_check"))

    lines = [
        f"## PROGRESSION PLAN ({plan.get('from_stage_id')} → {plan.get('to_stage_id')})",
        f"{plan.get('overview', '')}",
    ]
    for st in plan["steps"]:
        idx = int(st["index"])
        status = st.get("status", "pending")
        if idx == active_idx:
            mode_tag = f" · {str(st.get('step_mode', 'teaching')).upper()}" if teach_enabled else ""
            marker = f"▶ [REVISITING{mode_tag}]" if is_rev else f"▶ [ACTIVE{mode_tag}]"
        elif status == "passed_by_test":
            marker = "⚡ [PASSED BY TEST]"
        elif status == "skipped":
            marker = "⏭ [SKIPPED]"
        elif st.get("ever_completed"):
            marker = "✓ [COMPLETED]"
        else:
            marker = "○ [PENDING]"
        lines.append(f"- Step {idx} {marker}: {st['title']}")

    active = get_active_step(plan)
    if active:
        lines.append("")
        lines.append(f"### CURRENT FOCUS — Step {active['index']}: {active['title']}")
        if active.get("guidance"):
            lines.append(f"- Step Goal: {active['guidance']}")

        achs = active.get("achievements") or []
        if achs:
            lines.append("- Target Achievements & Items for This Step:")
            for ach in achs:
                badge = "🏆 [UNLOCKED]" if ach.get("unlocked") else "🎯 [TARGET]"
                items_str = f" → {', '.join(ach['target_items'])}" if ach.get("target_items") else ""
                lines.append(f"  * {badge} {ach['title']}{items_str}")

        if teach_enabled:
            step_mode = str(active.get("step_mode") or "teaching")
            subs = active.get("sub_phases") or []
            if step_mode == "teaching" and subs:
                sp = get_active_subphase(active)
                if sp:
                    lines.append("")
                    lines.append(
                        f"### INTERNAL STEP STAGE: 1. TEACHING (Lesson Part {sp['index']} of {len(subs)} — {sp['title']})"
                    )
                    lines.append(f"- Material to Present & Explain Now: {sp.get('teaching_points', '')}")
                    if sp.get("examples_hint"):
                        lines.append(f"- Examples Guidance: {sp['examples_hint']}")
                    lines.append(
                        "- Teaching Rule (TEXTBOOK QUALITY): Teach this lesson part thoroughly like a real accredited course textbook "
                        "(e.g., Instituto Cervantes / Aula Internacional Plus). Never give a bare 3-bullet overview! Include as appropriate for this part: "
                        "(1) a clean Markdown vocabulary table with definite articles/gender, pronunciation tips, and translations; "
                        "(2) explicit grammar rules with full conjugation/agreement tables; "
                        "(3) a realistic 4–6 line situational mini-dialogue with translations; "
                        "(4) 1–2 common learner mistakes / false friends & a brief cultural/register tip; and "
                        "(5) 2–3 low-pressure guided warm-up prompts plus an invitation to ask questions or say when ready for the next part. "
                        "Do NOT launch a formal graded quiz while in TEACHING mode."
                    )
            else:
                lines.append("")
                lines.append("### INTERNAL STEP STAGE: 2. CHECKING & INTERACTIVE EXERCISES")
                lines.append(
                    "- Checking Rule: The lesson material for this step has been presented. Mix interactive questions, "
                    "drills, and exercises covering the Target Achievements above, give encouraging corrections, and verify mastery."
                )
        else:
            if active.get("criteria"):
                lines.append(f"- Completion Criteria: {active['criteria']}")

        if is_rev:
            frontier = first_unfinished_step_index(plan)
            lines.append(
                f"- Note: The user is REVISITING this completed step. Their earlier progress is saved "
                f"(next unfinished step: {f'Step {frontier}' if frontier else 'none — all steps done'})."
            )
    return "\n".join(lines)
