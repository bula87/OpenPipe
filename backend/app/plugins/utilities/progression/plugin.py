"""Progression & Exam Tracker Utility Plugin — dual-port generic progression engine
with one-time Welcome Placement Test, Dynamic Step-by-Step Plans, Non-Linear Step
Navigation/Revisiting, and Dual Step-Skip Modes (Direct Skip & Step-Scoped Mini-Test).
"""
from __future__ import annotations

import logging
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select

from app.core.events import stream_event_bus
from app.core.llm_context import merge_llm_context, read_llm_context
from app.core.protocol import PipelineMessage, StreamType, extract_text_data, is_pipeline_error_text
from app.core.schema_checks import ensure_columns
from app.database import AsyncSessionLocal, engine
from app.plugins.base import BasePlugin, PluginStartupContext
from app.schemas.plugin import PluginManifest

from .evaluator import (
    build_progression_context,
    check_goal_satisfied,
    classify_test_proposal_reply,
    detect_exam_cancel_request,
    detect_on_demand_test_request,
    detect_practice_quiz_request,
    evaluate_intermediate_progress,
    extract_cancel_exam_id,
    grade_exam_submission,
    grade_practice_quiz,
    grade_step_skip_exam,
    grade_welcome_placement_exam,
    resolve_stage_advancement_mode,
)
from .exam_toolbox import (
    SUBMISSION_PREFIX,
    extract_submitted_exam_id,
    generate_practice_quiz,
    generate_step_checking_exercises,
    generate_step_skip_exam,
    generate_structured_exam,
    generate_welcome_placement_exam,
)
from .models import ProgressionRecord
from .planner import (
    advance_teaching_subphase,
    are_all_steps_completed,
    complete_active_step,
    compute_plan_progress_pct,
    detect_step_navigation_intent,
    finish_revisit_early,
    first_unfinished_step_index,
    generate_stage_plan,
    get_active_step,
    get_active_subphase,
    get_step_by_index,
    jump_to_step,
    merge_unlocked_achievements,
    resolve_post_revisit_choice,
    skip_active_step_direct,
    switch_step_mode,
    unlock_step_achievements,
)
from .presets import (
    find_stage_index,
    parse_allowed_question_types,
    parse_stages,
)

logger = logging.getLogger(__name__)

_MAX_PENDING_KEYS = 1024
_pending_user_turn: "OrderedDict[str, str]" = OrderedDict()
_pending_transcript: "OrderedDict[str, Tuple[str, str]]" = OrderedDict()
_skip_post_eval_keys: "OrderedDict[str, None]" = OrderedDict()


def _remember(store: "OrderedDict[str, Any]", key: str, value: Any, max_size: int = _MAX_PENDING_KEYS) -> None:
    store[key] = value
    store.move_to_end(key)
    while len(store) > max_size:
        store.popitem(last=False)

_GATED_PHASES = {
    "welcome_test_in_progress",
    "step_test_in_progress",
    "step_check_in_progress",
    "test_in_progress",
}
_PHASE_EXAM_SCOPES: Dict[str, set[str]] = {
    "welcome_test_in_progress": {"welcome"},
    "step_test_in_progress": {"step"},
    "step_check_in_progress": {"step_check"},
    "test_in_progress": {"stage"},
}
_SCOPE_PHASES: Dict[str, str] = {
    "welcome": "welcome_test_in_progress",
    "step": "step_test_in_progress",
    "step_check": "step_check_in_progress",
    "stage": "test_in_progress",
}


def _row_active_tests(row: ProgressionRecord) -> List[Dict[str, Any]]:
    """Return all active interactive exams (legacy single slot + multi-quiz list)."""
    tests: List[Dict[str, Any]] = []
    raw = row.active_tests_json
    if isinstance(raw, list):
        tests = [t for t in raw if isinstance(t, dict) and t.get("questions")]
    if not tests and isinstance(row.active_test_json, dict) and row.active_test_json.get("questions"):
        # Backward compatibility: adopt legacy single-slot exams only while they are still
        # valid for the current phase (or are standalone practice quizzes). This prevents
        # stale post-grading legacy rows from resurrecting in the UI.
        scope = str(row.active_test_json.get("exam_scope") or "stage")
        if row.phase in _GATED_PHASES or scope == "practice":
            tests = [row.active_test_json]
    return tests


def _sync_active_tests(row: ProgressionRecord, tests: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    cleaned: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    for test in tests:
        if not isinstance(test, dict) or not test.get("questions"):
            continue
        exam_id = str(test.get("exam_id") or "").strip()
        if exam_id:
            if exam_id in seen_ids:
                continue
            seen_ids.add(exam_id)
        cleaned.append(test)
    row.active_tests_json = cleaned if cleaned else None
    row.active_test_json = cleaned[0] if cleaned else None
    return cleaned


def _attach_active_test(
    row: ProgressionRecord,
    exam: Dict[str, Any],
    *,
    replace_scopes: Optional[set[str]] = None,
) -> List[Dict[str, Any]]:
    """Add an interactive exam; only same-scope gated exams are replaced, practice quizzes stack."""
    if not isinstance(exam, dict) or not exam.get("questions"):
        return _row_active_tests(row)
    tests = _row_active_tests(row)
    if replace_scopes:
        tests = [t for t in tests if str(t.get("exam_scope") or "stage") not in replace_scopes]
    exam_id = str(exam.get("exam_id") or "").strip()
    if exam_id:
        tests = [t for t in tests if str(t.get("exam_id") or "").strip() != exam_id]
    tests.append(exam)
    return _sync_active_tests(row, tests)


def _upsert_active_test(row: ProgressionRecord, exam: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Replace an existing exam with the same id (used for multi-turn exam progress), or append it."""
    tests = _row_active_tests(row)
    exam_id = str(exam.get("exam_id") or "").strip()
    if exam_id:
        tests = [t for t in tests if str(t.get("exam_id") or "").strip() != exam_id]
    tests.append(exam)
    return _sync_active_tests(row, tests)


def _remove_active_test(
    row: ProgressionRecord,
    *,
    exam_id: Optional[str] = None,
    scopes: Optional[set[str]] = None,
    remove_all: bool = False,
) -> List[Dict[str, Any]]:
    tests = _row_active_tests(row)
    if remove_all:
        tests = []
    else:
        def _keep(test: Dict[str, Any]) -> bool:
            if exam_id and str(test.get("exam_id") or "").strip() == exam_id:
                return False
            if scopes and str(test.get("exam_scope") or "stage") in scopes:
                return False
            return True

        tests = [t for t in tests if _keep(t)]
    return _sync_active_tests(row, tests)


def _find_test_by_id(tests: List[Dict[str, Any]], exam_id: Optional[str]) -> Optional[Dict[str, Any]]:
    if not exam_id:
        return None
    for test in tests:
        if str(test.get("exam_id") or "").strip() == str(exam_id).strip():
            return test
    return None


def _find_test_by_scope(tests: List[Dict[str, Any]], scopes: set[str]) -> Optional[Dict[str, Any]]:
    for test in tests:
        if str(test.get("exam_scope") or "stage") in scopes:
            return test
    return None


def _select_phase_exam(
    row: ProgressionRecord,
    *,
    expected_scopes: set[str],
    submitted_exam_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    tests = _row_active_tests(row)
    legacy = row.active_test_json
    legacy_matches = (
        isinstance(legacy, dict)
        and bool(legacy.get("questions"))
        and str(legacy.get("exam_scope") or "stage") in expected_scopes
    )
    if submitted_exam_id:
        by_id = _find_test_by_id(tests, submitted_exam_id)
        if by_id and str(by_id.get("exam_scope") or "stage") in expected_scopes:
            return by_id
        if legacy_matches and str(legacy.get("exam_id") or "").strip() == str(submitted_exam_id).strip():
            return legacy
        # Never grade a different active exam when the submission targets a specific id.
        return None
    by_scope = _find_test_by_scope(tests, expected_scopes)
    if by_scope:
        return by_scope
    if legacy_matches:
        return legacy
    return None


async def _grade_practice_quiz_and_cleanup(
    *,
    db,
    row: ProgressionRecord,
    exam: Dict[str, Any],
    user_text: str,
    current_stage: Dict[str, Any],
    next_stage: Optional[Dict[str, Any]],
    config: dict,
    eval_pid: str,
    failover_pid: Optional[str],
    explanation_lang: str,
    ignore_accents: bool,
) -> Dict[str, Any]:
    result = await grade_practice_quiz(
        provider_id=eval_pid,
        failover_provider_id=failover_pid,
        exam=exam,
        user_text=user_text,
        current_stage=current_stage,
        next_stage=next_stage,
        config=config,
        explanation_language=explanation_lang,
        ignore_accents=ignore_accents,
    )
    _remove_active_test(row, exam_id=str(exam.get("exam_id") or ""))
    row.last_evaluation_json = result
    hist = list(row.assessment_history_json or [])
    hist.append(
        {
            "type": "practice_quiz",
            "score": result["score"],
            "verdict": result["verdict"],
            "exam_title": result.get("exam_title"),
            "feedback_summary": result["feedback_summary"],
            "timestamp": result["graded_at"],
        }
    )
    row.assessment_history_json = hist[-30:]
    row.last_evaluated_at = datetime.now(timezone.utc)
    await db.commit()
    return result


def _format_recent_transcript(msg: PipelineMessage, latest_user: str, latest_assistant: str, max_pairs: int) -> Tuple[str, str]:
    ns = read_llm_context(msg)
    mem = ns.get("memory") or {}
    summary = str(mem.get("working_summary") or "").strip()
    history = mem.get("working_history") or []
    if not history:
        client_hist = (msg.context or {}).get("client_messages") or []
        history = [m for m in client_hist if isinstance(m, dict) and m.get("role") in ("user", "assistant")]

    lines: List[str] = []
    for item in history[-(max_pairs * 2) :]:
        role = str(item.get("role", "user")).upper()
        content = str(item.get("content") or "").strip()
        if content:
            lines.append(f"{role}: {content[:600]}")
    if latest_user:
        lines.append(f"USER: {latest_user[:800]}")
    if latest_assistant:
        lines.append(f"ASSISTANT: {latest_assistant[:800]}")
    return "\n".join(lines), summary


async def _get_or_create_record(
    db,
    pipeline_id: str,
    session_key: str,
    stages: List[Dict[str, Any]],
    initial_stage_id: Optional[str],
) -> ProgressionRecord:
    row = (
        await db.execute(
            select(ProgressionRecord).where(
                ProgressionRecord.pipeline_id == pipeline_id,
                ProgressionRecord.session_key == session_key,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        start_idx = find_stage_index(stages, initial_stage_id)
        row = ProgressionRecord(
            pipeline_id=pipeline_id,
            session_key=session_key,
            current_stage_id=stages[start_idx]["id"],
            readiness_score=0,
            completed_milestones=[],
            phase="active",
            welcome_handled=False,
            turns_in_stage=0,
            total_turns=0,
            cooldown_remaining=0,
            stage_entered_at=datetime.now(timezone.utc),
            plan_json=None,
            unlocked_achievements_json=[],
            active_test_json=None,
            active_tests_json=None,
            last_evaluation_json=None,
            assessment_history_json=[],
        )
        db.add(row)
        await db.commit()
        await db.refresh(row)
    return row


def _post_revisit_prompt_directive(plan: Dict[str, Any]) -> str:
    last_rev = int(plan.get("last_revisited_step_index") or plan.get("active_step_index") or 1)
    frontier = first_unfinished_step_index(plan)
    next_seq = last_rev + 1
    next_seq_step = get_step_by_index(plan, next_seq)
    frontier_step = get_step_by_index(plan, frontier) if frontier else None
    if frontier_step:
        return (
            f"POST-REVISIT CHOICE REQUIRED: The user finished reviewing Step {last_rev}. "
            f"Ask them clearly whether they want to: "
            f"(1) continue sequentially and redo Step {next_seq} ({next_seq_step['title'] if next_seq_step else ''}) and the following steps again, OR "
            f"(2) jump back to their next unfinished step — Step {frontier} ({frontier_step['title']})."
        )
    return (
        f"POST-REVISIT CHOICE REQUIRED: The user finished reviewing Step {last_rev} (all steps in this stage are already completed). "
        f"Ask if they want to continue redoing Step {next_seq} or proceed to the stage advancement exam."
    )


class ProgressionPlugin(BasePlugin):
    @classmethod
    async def on_app_startup(cls, ctx: PluginStartupContext) -> None:
        """Idempotently add new progression_states columns on existing SQLite/Postgres databases."""
        ensure_columns(
            engine,
            "progression_states",
            [
                ("welcome_handled", "BOOLEAN NOT NULL DEFAULT 0"),
                ("plan_json", "JSON"),
                ("unlocked_achievements_json", "JSON"),
                ("active_tests_json", "JSON"),
            ],
            log_prefix="progression",
        )

    @classmethod
    def validate_node_config(
        cls,
        node_type_id: str,
        config: dict,
        context: dict,
    ) -> list:
        if node_type_id == "progression_tracker" and not str((config or {}).get("evaluator_provider_id") or "").strip():
            return [{
                "code": "MISSING_AUX_PROVIDER",
                "severity": "warning",
                "message": "Select an Evaluator & Exam LLM Provider on Progression Tracker.",
            }]
        return []

    @classmethod
    def get_manifest(cls) -> PluginManifest:
        from .manifest import build_progression_manifest

        return build_progression_manifest()

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "progression_tracker":
            return input_data
        msg = (
            input_data
            if isinstance(input_data, PipelineMessage)
            else PipelineMessage(session_id="default", source_node_id="progression_tracker", data=str(input_data))
        )
        if input_port_id == "update_input":
            await self._execute_update(config, msg)
            return {}
        return await self._execute_read(config, msg)

    @staticmethod
    async def _push_stage(request_id: str, stage: str) -> None:
        if not request_id or not stage:
            return
        await stream_event_bus.emit_stage(request_id, stage)

    async def _ensure_stage_plan(
        self,
        *,
        db,
        row: ProgressionRecord,
        config: dict,
        stages: List[Dict[str, Any]],
        current_idx: int,
        eval_pid: str,
        failover_pid: Optional[str],
        weak_areas: Optional[List[str]] = None,
        force_regenerate: bool = False,
        explanation_language: str = "English",
        request_id: str = "",
    ) -> Optional[Dict[str, Any]]:
        if not bool(config.get("enable_step_plan", True)):
            return None
        current_stage = stages[current_idx]
        next_stage = stages[current_idx + 1] if current_idx + 1 < len(stages) else None
        if (
            not force_regenerate
            and isinstance(row.plan_json, dict)
            and row.plan_json.get("from_stage_id") == current_stage["id"]
            and row.plan_json.get("steps")
        ):
            return row.plan_json

        await self._push_stage(request_id, "planning")
        plan = await generate_stage_plan(
            provider_id=eval_pid,
            failover_provider_id=failover_pid,
            current_stage=current_stage,
            next_stage=next_stage,
            evaluation_rules=str(config.get("evaluation_rules") or ""),
            steps_count=int(config.get("steps_per_stage") or 10),
            weak_areas=weak_areas,
            enable_teach_and_check=bool(config.get("enable_teach_and_check_phases", False)),
            subphases_count=int(config.get("teaching_subphases_per_step") or 3),
            explanation_language=explanation_language,
            planner_instructions=str(config.get("planner_instructions") or ""),
        )
        row.plan_json = plan
        await db.commit()
        return plan

    @staticmethod
    def _record_pending_turn(
        pid: str,
        sid: str,
        user_text: str,
        msg: PipelineMessage,
        config: dict,
    ) -> Tuple[str, str]:
        key = f"{pid}:{sid}"
        if user_text:
            _remember(_pending_user_turn, key, user_text)
        transcript, summary = _format_recent_transcript(
            msg, user_text, "", int(config.get("history_turns_window") or 8)
        )
        _remember(_pending_transcript, key, (transcript, summary))
        return transcript, summary

    @staticmethod
    def _build_read_output(
        config: dict,
        msg: PipelineMessage,
        ctx: dict,
        prog_ctx: Dict[str, Any],
        last_exam_result: Optional[Dict[str, Any]],
    ) -> dict:
        new_ctx = merge_llm_context(msg, progression=prog_ctx)
        new_ctx["progression_user_text"] = extract_text_data(msg).strip()
        new_ctx["progression_stage"] = prog_ctx["stage_id"]
        new_ctx["progression_phase"] = prog_ctx["phase"]
        new_ctx["progression_step_mode"] = prog_ctx.get("active_step_mode") or "checking"
        step_tag = f" step={prog_ctx['active_step_index']}" if prog_ctx.get("active_step_index") else ""
        new_ctx["trace_summary"] = (
            f"stage={prog_ctx['stage_id']} ({prog_ctx['readiness_score']}%){step_tag} phase={prog_ctx['phase']}"
        )
        new_ctx["trace_details"] = {
            "stage_id": prog_ctx["stage_id"],
            "readiness_score": prog_ctx["readiness_score"],
            "phase": prog_ctx["phase"],
            "active_step_index": prog_ctx.get("active_step_index"),
            "completed_milestones": prog_ctx["completed_milestones"],
            "exam_verdict": last_exam_result["verdict"] if last_exam_result else None,
        }
        out = PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "progression_tracker"),
            format=msg.format,
            stream_type=StreamType.NONE,
            data=msg.data,
            context=new_ctx,
        )
        return {"read_output": out}

    async def _execute_read(self, config: dict, msg: PipelineMessage) -> dict:
        ctx = dict(msg.context or {})
        req_id = str(ctx.get("request_id") or "")
        pid = str(ctx.get("pipeline_id") or config.get("pipeline_id") or "default")
        sid = str(ctx.get("session_id") or msg.session_id or "default")
        key = f"{pid}:{sid}"
        # Clear any stale skip marker from a previous aborted/read-only turn;
        # _skip_post_eval_keys is only meant to skip _execute_update, never _execute_read.
        _skip_post_eval_keys.pop(key, None)

        stages = parse_stages(config.get("stages_json"))
        user_text = extract_text_data(msg).strip()
        transcript, summary = self._record_pending_turn(pid, sid, user_text, msg, config)

        eval_pid = str(config.get("evaluator_provider_id") or "").strip()
        classifier_pid = str(config.get("classifier_provider_id") or "").strip() or eval_pid
        failover_pid = str(config.get("failover_provider_id") or "").strip() or None
        classifier_failover_pid = failover_pid or (eval_pid if eval_pid and classifier_pid != eval_pid else None)
        default_adv_mode = str(config.get("default_advancement_mode") or "test_gated")
        allowed_qtypes = parse_allowed_question_types(config.get("allowed_question_types"))
        qcount = max(1, min(12, int(config.get("test_question_count") or 6)))
        cooldown_turns = max(0, int(config.get("propose_cooldown_turns") or 3))
        allow_on_demand = bool(config.get("allow_on_demand_test", True))
        enable_welcome = bool(config.get("enable_welcome_test", False))
        enable_step_plan = bool(config.get("enable_step_plan", True))
        enable_teach_check = bool(config.get("enable_teach_and_check_phases", False))
        checking_style = str(config.get("checking_style") or "interactive_exercises")
        allow_direct_skip = bool(config.get("allow_direct_step_skip", True))
        allow_test_skip = bool(config.get("allow_test_step_skip", True))
        planner_instructions = str(config.get("planner_instructions") or "")
        exam_design_instructions = str(config.get("exam_design_instructions") or "")
        raw_lang_flag = config.get("is_language_learning")
        is_lang_mode: Optional[bool] = None if raw_lang_flag is None else bool(raw_lang_flag)

        user_settings_ctx = read_llm_context(msg).get("user_settings") or {}
        explanation_lang = (
            str(
                user_settings_ctx.get("native_language")
                or user_settings_ctx.get("explanation_language")
                or "English"
            ).strip()
            or "English"
        )
        ignore_accents = bool(user_settings_ctx.get("ignore_accents", False))
        onboarding_pending = bool(user_settings_ctx.get("onboarding_pending", False))

        turn_directive = ""
        generated_exam: Optional[Dict[str, Any]] = None
        last_exam_result: Optional[Dict[str, Any]] = None

        async with AsyncSessionLocal() as db:
            row = await _get_or_create_record(db, pid, sid, stages, config.get("initial_stage_id"))
            current_idx = find_stage_index(stages, row.current_stage_id)
            current_stage = stages[current_idx]
            next_stage = stages[current_idx + 1] if current_idx + 1 < len(stages) else None
            stage_mode = resolve_stage_advancement_mode(current_stage, default_adv_mode)

            early_turn_handled = False
            submitted_exam_id = extract_submitted_exam_id(user_text)
            cancel_exam_id = extract_cancel_exam_id(user_text)

            # If a gating exam was submitted after a phase drift, route it back to its lifecycle phase.
            practice_submission_exam: Optional[Dict[str, Any]] = None
            if submitted_exam_id:
                submitted_candidate = _find_test_by_id(_row_active_tests(row), submitted_exam_id)
                if submitted_candidate is not None:
                    sub_scope = str(submitted_candidate.get("exam_scope") or "stage")
                    if sub_scope == "practice":
                        practice_submission_exam = submitted_candidate
                    elif sub_scope in _SCOPE_PHASES and row.phase != _SCOPE_PHASES[sub_scope]:
                        row.phase = _SCOPE_PHASES[sub_scope]
            elif SUBMISSION_PREFIX in user_text and row.phase == "active":
                # Legacy submissions without exam_id (external clients / older UI clients)
                practice_submission_exam = _find_test_by_scope(_row_active_tests(row), {"practice"})

            if practice_submission_exam is not None:
                await self._push_stage(req_id, "grading")
                result = await _grade_practice_quiz_and_cleanup(
                    db=db,
                    row=row,
                    exam=practice_submission_exam,
                    user_text=user_text,
                    current_stage=current_stage,
                    next_stage=next_stage,
                    config=config,
                    eval_pid=eval_pid,
                    failover_pid=failover_pid,
                    explanation_lang=explanation_lang,
                    ignore_accents=ignore_accents,
                )
                last_exam_result = result
                weak_txt = ", ".join(result.get("weak_areas") or []) or "None"
                turn_directive = (
                    f"PRACTICE QUIZ RESULT (AUTHORITATIVE — DO NOT CONTRADICT): "
                    f"'{result.get('exam_title', 'Practice Quiz')}' scored {result['score']}/100 "
                    f"(practice target: {result['pass_score']}%). Summary: {result['feedback_summary']}. "
                    f"Weak areas: {weak_txt}. Give concise, encouraging feedback and offer another "
                    "interactive practice quiz if helpful. This does not change the learner's stage or plan."
                )
                early_turn_handled = True

            if not early_turn_handled and cancel_exam_id:
                cancel_candidate = _find_test_by_id(_row_active_tests(row), cancel_exam_id)
                if cancel_candidate is not None:
                    cancel_scope = str(cancel_candidate.get("exam_scope") or "stage")
                    if cancel_scope == "practice" or (
                        cancel_scope in _SCOPE_PHASES and row.phase != _SCOPE_PHASES[cancel_scope]
                    ):
                        _remove_active_test(row, exam_id=cancel_exam_id)
                        if row.phase in _GATED_PHASES and not _row_active_tests(row):
                            row.phase = "active"
                        await db.commit()
                        turn_directive = (
                            f"QUIZ CANCELLED: The user cancelled '{cancel_candidate.get('title', 'Quiz')}'. "
                            "Acknowledge briefly and continue the current lesson or practice."
                        )
                        early_turn_handled = True

            practice_quiz_allowed = (
                bool(config.get("allow_practice_quizzes", True))
                and detect_practice_quiz_request(user_text)
                and not detect_on_demand_test_request(user_text)
                and not submitted_exam_id
                and not detect_exam_cancel_request(user_text)
            )

            async def _attach_new_practice_quiz() -> Dict[str, Any]:
                await self._push_stage(req_id, "generating_exam")
                exam = await generate_practice_quiz(
                    provider_id=eval_pid,
                    failover_provider_id=failover_pid,
                    current_stage=current_stage,
                    active_step=get_active_step(row.plan_json),
                    topic=user_text[:180],
                    evaluation_rules=str(config.get("evaluation_rules") or ""),
                    allowed_question_types=allowed_qtypes,
                    question_count=int(
                        config.get("practice_quiz_question_count")
                        or config.get("step_test_question_count")
                        or 4
                    ),
                    explanation_language=explanation_lang,
                    exam_design_instructions=exam_design_instructions,
                    scope="practice",
                )
                _attach_active_test(row, exam)
                await db.commit()
                return exam

            # Practice quizzes can be requested at any time (even while a graded exam is
            # active) without disturbing the gated exam or advancing progression.
            if not early_turn_handled and practice_quiz_allowed and row.phase in (
                _GATED_PHASES | {"test_ready", "test_proposed"}
            ):
                generated_exam = await _attach_new_practice_quiz()
                turn_directive = (
                    "INTERACTIVE PRACTICE QUIZ READY: A self-contained practice quiz is rendered below the reply. "
                    "Write a brief 2-3 sentence intro inviting the user to complete it at their own pace. "
                    "There may be several active quizzes at once — do not cancel or replace other quizzes. "
                    "CRITICAL: NEVER reveal answers, hints, or example solutions."
                )
                early_turn_handled = True

            # ---------------------------------------------------------------
            # 0. Defer progression, Welcome Placement Test, and step-plan creation while
            #    User Settings onboarding is still collecting required user preferences.
            # ---------------------------------------------------------------
            if early_turn_handled:
                pass
            elif onboarding_pending and row.phase == "active" and not row.welcome_handled and row.plan_json is None:
                _remember(_skip_post_eval_keys, f"{pid}:{sid}", None)

            # ---------------------------------------------------------------
            # A. Brand-new session (or first turn right after onboarding finishes):
            #    Offer one-time Welcome Placement Test
            # ---------------------------------------------------------------
            elif (
                enable_welcome
                and not onboarding_pending
                and not row.welcome_handled
                and row.phase == "active"
                and row.plan_json is None
            ):
                row.welcome_handled = True
                row.phase = "welcome_proposed"
                await db.commit()
                wq = max(2, min(12, int(config.get("welcome_test_question_count") or 6)))
                turn_directive = (
                    f"WELCOME PLACEMENT OFFER (ASK ONLY ONCE): Welcome the user warmly! "
                    f"Since their current level hasn't been assessed yet, ask whether they would like to take a quick "
                    f"{wq}-question Welcome Placement Test to determine their starting level and build a tailored plan, "
                    f"OR skip it and begin directly at {current_stage['label']}."
                )

            # ---------------------------------------------------------------
            # B. User replying to Welcome Placement Test offer (accept vs skip)
            # ---------------------------------------------------------------
            elif row.phase == "welcome_proposed":
                reply_cls = await classify_test_proposal_reply(
                    user_text=user_text,
                    provider_id=classifier_pid,
                    failover_provider_id=classifier_failover_pid,
                )
                if reply_cls == "accept":
                    row.phase = "welcome_test_in_progress"
                    await self._push_stage(req_id, "generating_exam")
                    generated_exam = await generate_welcome_placement_exam(
                        provider_id=eval_pid,
                        failover_provider_id=failover_pid,
                        stages=stages,
                        evaluation_rules=str(config.get("evaluation_rules") or ""),
                        allowed_question_types=allowed_qtypes,
                        question_count=int(config.get("welcome_test_question_count") or 6),
                        explanation_language=explanation_lang,
                        exam_design_instructions=exam_design_instructions,
                    )
                    _attach_active_test(row, generated_exam, replace_scopes={"welcome"})
                    turn_directive = (
                        "WELCOME PLACEMENT TEST ACCEPTED: Write a short, warm 2-3 sentence welcome telling the learner "
                        "their interactive placement quiz is ready below and to do their best (guessing or skipping tough questions is totally fine). "
                        "CRITICAL: NEVER include any answers, hints, or sample/example answers (not even as formatting examples!)."
                    )
                    await db.commit()
                else:
                    row.phase = "active"
                    plan = await self._ensure_stage_plan(
                        db=db, row=row,
                        config=config,
                        stages=stages,
                        current_idx=current_idx,
                        eval_pid=eval_pid,
                        failover_pid=failover_pid,
                        explanation_language=explanation_lang,
                        request_id=req_id,
                    )
                    await db.commit()
                    first_step = get_active_step(plan)
                    turn_directive = (
                        f"WELCOME TEST SKIPPED: Acknowledge warmly and start at {current_stage['label']}. "
                        + (
                            f"Briefly introduce their {len(plan['steps'])}-step plan from {current_stage['label']} to "
                            f"{plan['to_stage_label']} and begin Step 1: {first_step['title']}!"
                            if plan and first_step
                            else f"Begin practicing at {current_stage['label']}."
                        )
                    )

            # ---------------------------------------------------------------
            # C. Grading submitted Welcome Placement Test (Pre-LLM)
            # ---------------------------------------------------------------
            elif row.phase == "welcome_test_in_progress":
                welcome_exam = _select_phase_exam(
                    row, expected_scopes={"welcome"}, submitted_exam_id=submitted_exam_id
                )
                if detect_exam_cancel_request(user_text):
                    row.phase = "active"
                    if welcome_exam is not None:
                        _remove_active_test(row, exam_id=str(welcome_exam.get("exam_id") or ""))
                    else:
                        _remove_active_test(row, scopes={"welcome"})
                    await self._ensure_stage_plan(
                        db=db, row=row, config=config, stages=stages, current_idx=current_idx,
                        eval_pid=eval_pid, failover_pid=failover_pid,
                        explanation_language=explanation_lang,
                        request_id=req_id,
                    )
                    turn_directive = f"Welcome test cancelled. Start smoothly at {current_stage['label']} Step 1."
                    await db.commit()
                elif welcome_exam is not None:
                    await self._push_stage(req_id, "grading")
                    result = await grade_welcome_placement_exam(
                        provider_id=eval_pid,
                        failover_provider_id=failover_pid,
                        exam=welcome_exam,
                        user_text=user_text,
                        stages=stages,
                        config=config,
                        explanation_language=explanation_lang,
                        ignore_accents=ignore_accents,
                    )
                    last_exam_result = result
                    row.current_stage_id = result["placed_stage_id"]
                    row.readiness_score = 0
                    row.completed_milestones = []
                    row.turns_in_stage = 0
                    row.phase = "active"
                    _remove_active_test(row, exam_id=str(welcome_exam.get("exam_id") or ""))
                    row.stage_entered_at = datetime.now(timezone.utc)
                    row.last_evaluation_json = result
                    hist = list(row.assessment_history_json or [])
                    hist.append(
                        {
                            "type": "welcome_placement",
                            "score": result["score"],
                            "verdict": "placed",
                            "from_stage": "unplaced",
                            "to_stage": result["placed_stage_id"],
                            "feedback_summary": result["feedback_summary"],
                            "timestamp": result["graded_at"],
                        }
                    )
                    row.assessment_history_json = hist[-30:]
                    row.last_evaluated_at = datetime.now(timezone.utc)

                    current_idx = find_stage_index(stages, row.current_stage_id)
                    current_stage = stages[current_idx]
                    next_stage = stages[current_idx + 1] if current_idx + 1 < len(stages) else None
                    plan = await self._ensure_stage_plan(
                        db=db, row=row,
                        config=config,
                        stages=stages,
                        current_idx=current_idx,
                        eval_pid=eval_pid,
                        failover_pid=failover_pid,
                        weak_areas=result.get("weak_areas"),
                        force_regenerate=True,
                        explanation_language=explanation_lang,
                        request_id=req_id,
                    )
                    await db.commit()
                    first_step = get_active_step(plan)
                    turn_directive = (
                        f"OFFICIAL WELCOME PLACEMENT RESULT (AUTHORITATIVE): Score {result['score']}/100 — "
                        f"Assessed starting level: {result['placed_stage_label']} ({result['placed_stage_id']}). "
                        f"Summary: {result['feedback_summary']}. "
                        + (
                            f"Present their newly created {len(plan['steps'])}-step progression plan from "
                            f"{current_stage['label']} to {plan['to_stage_label']} and begin Step 1 ({first_step['title']})!"
                            if plan and first_step
                            else f"Welcome them at {current_stage['label']} and start practicing!"
                        )
                    )
                else:
                    remaining_welcome = _find_test_by_scope(_row_active_tests(row), {"welcome"})
                    if remaining_welcome is not None:
                        turn_directive = "That submission did not match the active placement test. Invite the user to complete it below."
                    else:
                        # Phase drift recovery: never leave the session stuck in an exam phase without an exam.
                        row.phase = "active"
                        await self._ensure_stage_plan(
                            db=db, row=row, config=config, stages=stages, current_idx=current_idx,
                            eval_pid=eval_pid, failover_pid=failover_pid,
                            explanation_language=explanation_lang,
                            request_id=req_id,
                        )
                        await db.commit()
                        turn_directive = f"No active placement test was found. Continue smoothly at {current_stage['label']}."

            # ---------------------------------------------------------------
            # D. Grading Step-Scoped Mini-Test ('Skip Step with Test') OR Step Checking Exercises
            # ---------------------------------------------------------------
            elif row.phase in ("step_test_in_progress", "step_check_in_progress"):
                is_step_check = row.phase == "step_check_in_progress"
                expected_step_scopes = {"step_check"} if is_step_check else {"step"}
                step_exam = _select_phase_exam(
                    row, expected_scopes=expected_step_scopes, submitted_exam_id=submitted_exam_id
                )
                if step_exam is None:
                    # Allow grading either step-scoped exam if phase/scope drifted between mini-test and step check.
                    step_exam = _select_phase_exam(
                        row, expected_scopes={"step", "step_check"}, submitted_exam_id=submitted_exam_id
                    )
                nav_check = detect_step_navigation_intent(
                    user_text,
                    enable_teach_and_check=enable_teach_check,
                    active_step_mode="checking",
                )
                if detect_exam_cancel_request(user_text) or (nav_check and nav_check["action"] == "back_to_teaching"):
                    row.phase = "active"
                    if step_exam is not None:
                        _remove_active_test(row, exam_id=str(step_exam.get("exam_id") or ""))
                    else:
                        _remove_active_test(row, scopes={"step", "step_check"})
                    if isinstance(row.plan_json, dict) and enable_teach_check:
                        row.plan_json, cur_s = switch_step_mode(row.plan_json, "teaching")
                        _remember(_skip_post_eval_keys, f"{pid}:{sid}", None)
                        turn_directive = (
                            f"BACK TO TEACHING: The user asked for more explanation before completing the exercises. "
                            f"Re-explain the concepts of Step {cur_s['index'] if cur_s else ''} clearly with fresh examples and answer their question."
                        )
                    else:
                        turn_directive = "Step check cancelled. Continue practicing the current step."
                    await db.commit()
                elif step_exam is not None:
                    step_idx = int(step_exam.get("step_index") or (row.plan_json or {}).get("active_step_index") or 1)
                    step_obj = get_step_by_index(row.plan_json, step_idx) or {
                        "index": step_idx,
                        "title": step_exam.get("step_title") or f"Step {step_idx}",
                        "criteria": "",
                    }
                    await self._push_stage(req_id, "grading")
                    result = await grade_step_skip_exam(
                        provider_id=eval_pid,
                        failover_provider_id=failover_pid,
                        exam=step_exam,
                        user_text=user_text,
                        current_stage=current_stage,
                        step=step_obj,
                        config=config,
                        explanation_language=explanation_lang,
                        ignore_accents=ignore_accents,
                    )
                    if is_step_check or str(step_exam.get("exam_scope") or "") == "step_check":
                        result["type"] = "step_check"
                    last_exam_result = result
                    row.phase = "active"
                    _remove_active_test(row, exam_id=str(step_exam.get("exam_id") or ""))
                    row.last_evaluation_json = result
                    hist = list(row.assessment_history_json or [])
                    hist.append(
                        {
                            "type": result["type"],
                            "score": result["score"],
                            "verdict": result["verdict"],
                            "step_index": step_idx,
                            "step_title": step_obj["title"],
                            "feedback_summary": result["feedback_summary"],
                            "timestamp": result["graded_at"],
                        }
                    )
                    row.assessment_history_json = hist[-30:]
                    row.last_evaluated_at = datetime.now(timezone.utc)

                    if result["passed"] and isinstance(row.plan_json, dict):
                        plan_with_achs, newly_unlocked = unlock_step_achievements(
                            row.plan_json, step_index=step_idx, unlock_all_for_step=True
                        )
                        if newly_unlocked:
                            row.unlocked_achievements_json = merge_unlocked_achievements(
                                list(row.unlocked_achievements_json or []), newly_unlocked
                            )
                        updated_plan, event = complete_active_step(
                            plan_with_achs,
                            mastery_score=result["score"],
                            status="completed" if is_step_check else "passed_by_test",
                        )
                        row.plan_json = updated_plan
                        row.readiness_score = max(row.readiness_score, compute_plan_progress_pct(updated_plan))
                        ach_titles = ", ".join(a["title"] for a in newly_unlocked)
                        ach_note = f" Unlocked achievements: [{ach_titles}]!" if ach_titles else ""

                        if event == "ask_post_revisit_choice":
                            turn_directive = (
                                f"STEP EXERCISES PASSED ({result['score']}/100 on Step {step_idx}: {step_obj['title']})!{ach_note} "
                                + _post_revisit_prompt_directive(updated_plan)
                            )
                        elif event == "all_steps_completed" and next_stage is not None:
                            if stage_mode == "test_gated":
                                row.phase = "test_ready"
                                turn_directive = (
                                    f"STEP PASSED ({result['score']}/100)!{ach_note} All steps in {current_stage['label']} are now complete! "
                                    f"Congratulate them and propose taking the {next_stage['label']} advancement exam now."
                                )
                            else:
                                row.current_stage_id = next_stage["id"]
                                row.readiness_score = 0
                                row.completed_milestones = []
                                row.turns_in_stage = 0
                                row.stage_entered_at = datetime.now(timezone.utc)
                                current_idx = find_stage_index(stages, row.current_stage_id)
                                current_stage = stages[current_idx]
                                next_stage = stages[current_idx + 1] if current_idx + 1 < len(stages) else None
                                new_plan = await self._ensure_stage_plan(
                                    db=db, row=row, config=config, stages=stages, current_idx=current_idx,
                                    eval_pid=eval_pid, failover_pid=failover_pid, force_regenerate=True,
                                    explanation_language=explanation_lang,
                                    request_id=req_id,
                                )
                                nxt_s = get_active_step(new_plan)
                                turn_directive = (
                                    f"STEP PASSED ({result['score']}/100) & STAGE PROMOTED to {current_stage['label']}!{ach_note} "
                                    + (f"Introduce the new plan starting at Step 1: {nxt_s['title']}." if nxt_s else "")
                                )
                        else:
                            nxt_step = get_active_step(updated_plan)
                            turn_directive = (
                                f"STEP PASSED ({result['score']}/100 on Step {step_idx}: {step_obj['title']})!{ach_note} "
                                + (
                                    f"Congratulate them and begin TEACHING Step {nxt_step['index']}: {nxt_step['title']} (Lesson Part 1)."
                                    if nxt_step
                                    else "Congratulate them!"
                                )
                            )
                    else:
                        turn_directive = (
                            f"EXERCISES SCORE {result['score']}/100 (need {result['pass_score']}% on "
                            f"Step {step_idx}: {step_obj['title']}). Gently explain what was missed "
                            f"({', '.join(result.get('weak_areas') or []) or result['feedback_summary']}), give a clear example, "
                            f"and invite them to ask questions or try another practice round."
                        )
                    await db.commit()
                else:
                    remaining_step = _find_test_by_scope(_row_active_tests(row), {"step", "step_check"})
                    if remaining_step is not None:
                        turn_directive = "That submission did not match the active step quiz. Invite the user to complete it below."
                    else:
                        # Phase drift recovery: clear stuck step-test/checking phase and resume active practice.
                        row.phase = "active"
                        _remove_active_test(row, scopes={"step", "step_check"})
                        await db.commit()
                        turn_directive = "No active step test was found. Continue guiding the current step."

            # ---------------------------------------------------------------
            # E. Active Phase: Step Plan Initialization, Navigation & Skips
            # ---------------------------------------------------------------
            elif row.phase == "active":
                plan = await self._ensure_stage_plan(
                    db=db, row=row,
                    config=config,
                    stages=stages,
                    current_idx=current_idx,
                    eval_pid=eval_pid,
                    failover_pid=failover_pid,
                    explanation_language=explanation_lang,
                    request_id=req_id,
                )

                nav_handled = False
                active_plan = plan if isinstance(plan, dict) and plan.get("steps") else None

                # Cancel standalone practice quiz/quizzes while in active learning phase.
                if detect_exam_cancel_request(user_text):
                    cancel_id = extract_cancel_exam_id(user_text)
                    if cancel_id:
                        _remove_active_test(row, exam_id=cancel_id)
                    else:
                        _remove_active_test(row, remove_all=True)
                    await db.commit()
                    nav_handled = True
                    turn_directive = (
                        "QUIZ CANCELLED: Acknowledge briefly and continue the current lesson or practice."
                    )

                if not nav_handled and active_plan is not None:
                    frontier_idx = first_unfinished_step_index(plan)
                    cur_active_step = get_active_step(plan)
                    nav = detect_step_navigation_intent(
                        user_text,
                        is_revisiting=bool(plan.get("is_revisiting")),
                        awaiting_post_revisit_choice=bool(plan.get("awaiting_post_revisit_choice")),
                        frontier_step_index=frontier_idx,
                        enable_teach_and_check=enable_teach_check,
                        active_step_mode=str((cur_active_step or {}).get("step_mode") or "teaching"),
                    )

                    if nav:
                        action = nav["action"]
                        if action == "goto_step":
                            updated_plan, target = jump_to_step(plan, nav["step_index"])
                            row.plan_json = updated_plan
                            nav_handled = True
                            if target:
                                turn_directive = (
                                    f"STEP NAVIGATION: The user jumped to Step {target['index']} ({target['title']})"
                                    + (
                                        " to review/redo it (all previously completed steps remain saved). "
                                        if updated_plan.get("is_revisiting")
                                        else ". "
                                    )
                                    + f"Begin guiding them on Step {target['index']}: {target.get('guidance', '')}"
                                )
                            await db.commit()

                        elif action == "finish_revisit":
                            updated_plan, event = finish_revisit_early(plan)
                            row.plan_json = updated_plan
                            nav_handled = True
                            if event == "ask_post_revisit_choice":
                                turn_directive = _post_revisit_prompt_directive(updated_plan)
                            else:
                                nxt = get_active_step(updated_plan)
                                turn_directive = (
                                    f"Finished reviewing that step. Resume Step {nxt['index']}: {nxt['title']}."
                                    if nxt
                                    else "Finished reviewing that step."
                                )
                            await db.commit()

                        elif action in ("choose_unfinished", "choose_sequential"):
                            mode = "sequential" if action == "choose_sequential" else "unfinished"
                            updated_plan, nxt = resolve_post_revisit_choice(plan, mode)
                            row.plan_json = updated_plan
                            nav_handled = True
                            if nxt:
                                turn_directive = (
                                    "POST-REVISIT NAVIGATION: User chose to "
                                    + (
                                        f"redo the following steps sequentially, starting with Step {nxt['index']} ({nxt['title']})."
                                        if mode == "sequential"
                                        else f"jump back to their unfinished Step {nxt['index']} ({nxt['title']})."
                                    )
                                    + f" Continue coaching Step {nxt['index']} now."
                                )
                            await db.commit()

                        elif action == "skip_direct" and allow_direct_skip:
                            cur_s = get_active_step(plan)
                            updated_plan, event = skip_active_step_direct(plan)
                            row.plan_json = updated_plan
                            row.readiness_score = max(row.readiness_score, compute_plan_progress_pct(updated_plan))
                            nav_handled = True
                            if event == "ask_post_revisit_choice":
                                turn_directive = _post_revisit_prompt_directive(updated_plan)
                            elif event == "all_steps_completed" and next_stage is not None:
                                if stage_mode == "test_gated":
                                    row.phase = "test_ready"
                                    turn_directive = (
                                        f"Skipped Step {cur_s['index'] if cur_s else ''}. All steps in {current_stage['label']} are now covered! "
                                        f"Propose taking the {next_stage['label']} advancement exam now."
                                    )
                                else:
                                    row.current_stage_id = next_stage["id"]
                                    row.readiness_score = 0
                                    row.completed_milestones = []
                                    row.turns_in_stage = 0
                                    row.stage_entered_at = datetime.now(timezone.utc)
                                    current_idx = find_stage_index(stages, row.current_stage_id)
                                    current_stage = stages[current_idx]
                                    next_stage = stages[current_idx + 1] if current_idx + 1 < len(stages) else None
                                    new_plan = await self._ensure_stage_plan(
                                        db=db, row=row, config=config, stages=stages, current_idx=current_idx,
                                        eval_pid=eval_pid, failover_pid=failover_pid, force_regenerate=True,
                                        explanation_language=explanation_lang,
                                        request_id=req_id,
                                    )
                                    nxt_s = get_active_step(new_plan)
                                    turn_directive = (
                                        f"Advanced to {current_stage['label']}! Begin Step 1: {nxt_s['title'] if nxt_s else ''}."
                                    )
                            else:
                                nxt = get_active_step(updated_plan)
                                turn_directive = (
                                    f"STEP SKIPPED: Skipped Step {cur_s['index'] if cur_s else ''} "
                                    f"({cur_s['title'] if cur_s else ''}). Acknowledge briefly and begin "
                                    f"Step {nxt['index']}: {nxt['title']}."
                                    if nxt
                                    else "Step skipped."
                                )
                            await db.commit()

                        elif action == "skip_with_test" and allow_test_skip:
                            cur_s = get_active_step(plan)
                            if cur_s:
                                row.phase = "step_test_in_progress"
                                await self._push_stage(req_id, "generating_exam")
                                generated_exam = await generate_step_skip_exam(
                                    provider_id=eval_pid,
                                    failover_provider_id=failover_pid,
                                    current_stage=current_stage,
                                    step=cur_s,
                                    evaluation_rules=str(config.get("evaluation_rules") or ""),
                                    allowed_question_types=allowed_qtypes,
                                    question_count=int(config.get("step_test_question_count") or 4),
                                    explanation_language=explanation_lang,
                                    exam_design_instructions=exam_design_instructions,
                                )
                                _attach_active_test(row, generated_exam, replace_scopes={"step"})
                                nav_handled = True
                                turn_directive = (
                                    f"STEP TEST-OUT REQUESTED: Write a brief 2-3 sentence intro for the Step {cur_s['index']} ({cur_s['title']}) "
                                    "interactive mini-test below. Passing lets the user skip directly to the next step. "
                                    "CRITICAL: NEVER reveal answers, hints, or example solutions."
                                )
                                await db.commit()

                        elif action == "next_subphase" and enable_teach_check:
                            updated_plan, ev = advance_teaching_subphase(plan)
                            row.plan_json = updated_plan
                            nav_handled = True
                            cur_s = get_active_step(updated_plan)
                            if ev == "entered_checking" and cur_s and checking_style == "interactive_exercises":
                                row.phase = "step_check_in_progress"
                                await self._push_stage(req_id, "generating_exam")
                                generated_exam = await generate_step_checking_exercises(
                                    provider_id=eval_pid,
                                    failover_provider_id=failover_pid,
                                    current_stage=current_stage,
                                    step=cur_s,
                                    evaluation_rules=str(config.get("evaluation_rules") or ""),
                                    allowed_question_types=allowed_qtypes,
                                    question_count=int(config.get("step_test_question_count") or 4),
                                    explanation_language=explanation_lang,
                                    exam_design_instructions=exam_design_instructions,
                                )
                                _attach_active_test(row, generated_exam, replace_scopes={"step_check"})
                                turn_directive = (
                                    f"TEACHING COMPLETE — ENTERING CHECKING STAGE for Step {cur_s['index']} ({cur_s['title']}): "
                                    "Write a brief 2-3 sentence intro inviting the user to complete the interactive practice exercises below. "
                                    "CRITICAL: NEVER reveal answers, hints, or example solutions."
                                )
                            elif ev == "entered_checking" and cur_s:
                                turn_directive = (
                                    f"TEACHING COMPLETE — ENTERING CHECKING STAGE for Step {cur_s['index']} ({cur_s['title']}): "
                                    "Ask 1-2 interactive practice questions covering the step's target achievements."
                                )
                            else:
                                sp = get_active_subphase(cur_s)
                                turn_directive = (
                                    f"TEACHING NEXT SUB-PHASE (Part {sp['index']} — {sp['title']}): "
                                    f"Present explanations and concrete examples for: {sp.get('teaching_points', '')}. Invite questions!"
                                    if sp
                                    else "Continue teaching the next part."
                                )
                            await db.commit()

                        elif action == "start_checking" and enable_teach_check:
                            updated_plan, cur_s = switch_step_mode(plan, "checking")
                            row.plan_json = updated_plan
                            nav_handled = True
                            if cur_s and checking_style == "interactive_exercises":
                                row.phase = "step_check_in_progress"
                                await self._push_stage(req_id, "generating_exam")
                                generated_exam = await generate_step_checking_exercises(
                                    provider_id=eval_pid,
                                    failover_provider_id=failover_pid,
                                    current_stage=current_stage,
                                    step=cur_s,
                                    evaluation_rules=str(config.get("evaluation_rules") or ""),
                                    allowed_question_types=allowed_qtypes,
                                    question_count=int(config.get("step_test_question_count") or 4),
                                    explanation_language=explanation_lang,
                                    exam_design_instructions=exam_design_instructions,
                                )
                                _attach_active_test(row, generated_exam, replace_scopes={"step_check"})
                                turn_directive = (
                                    f"CHECKING & EXERCISES STARTED for Step {cur_s['index']} ({cur_s['title']}): "
                                    "Write a brief 2-3 sentence intro inviting the user to complete the interactive practice exercises below. "
                                    "CRITICAL: NEVER reveal answers, hints, or example solutions."
                                )
                            else:
                                turn_directive = (
                                    f"CHECKING STAGE STARTED for Step {cur_s['index'] if cur_s else ''}: "
                                    "Engage the user with interactive practice questions and exercises on what was taught."
                                )
                            await db.commit()

                        elif action == "back_to_teaching" and enable_teach_check:
                            updated_plan, cur_s = switch_step_mode(plan, "teaching")
                            row.plan_json = updated_plan
                            nav_handled = True
                            _remember(_skip_post_eval_keys, f"{pid}:{sid}", None)
                            sp = get_active_subphase(cur_s)
                            turn_directive = (
                                f"SWITCHED BACK TO TEACHING for Step {cur_s['index'] if cur_s else ''}: "
                                f"Explain {sp['title'] if sp else 'the material'} clearly with fresh examples and answer the user's question."
                            )
                            await db.commit()

                    # If post-LLM already transitioned the active step into 'checking' mode and checking_style uses interactive exercises
                    elif (
                        enable_teach_check
                        and checking_style == "interactive_exercises"
                        and cur_active_step
                        and cur_active_step.get("step_mode") == "checking"
                        and not plan.get("awaiting_post_revisit_choice")
                    ):
                        row.phase = "step_check_in_progress"
                        await self._push_stage(req_id, "generating_exam")
                        generated_exam = await generate_step_checking_exercises(
                            provider_id=eval_pid,
                            failover_provider_id=failover_pid,
                            current_stage=current_stage,
                            step=cur_active_step,
                            evaluation_rules=str(config.get("evaluation_rules") or ""),
                            allowed_question_types=allowed_qtypes,
                            question_count=int(config.get("step_test_question_count") or 4),
                            explanation_language=explanation_lang,
                            exam_design_instructions=exam_design_instructions,
                        )
                        _attach_active_test(row, generated_exam, replace_scopes={"step_check"})
                        nav_handled = True
                        turn_directive = (
                            f"TEACHING COMPLETE — CHECKING STAGE for Step {cur_active_step['index']} ({cur_active_step['title']}): "
                            "Present the interactive practice exercises below clearly without revealing answers."
                        )
                        await db.commit()

                    # If post-LLM previously flagged awaiting_post_revisit_choice and user didn't answer it yet
                    elif plan.get("awaiting_post_revisit_choice"):
                        turn_directive = _post_revisit_prompt_directive(plan)

                # Standalone interactive practice quiz / exercise request (stackable, never alters progression)
                if not nav_handled and practice_quiz_allowed:
                    generated_exam = await _attach_new_practice_quiz()
                    nav_handled = True
                    turn_directive = (
                        "INTERACTIVE PRACTICE QUIZ READY: A self-contained practice quiz is rendered below the reply. "
                        "Write a brief 2-3 sentence intro inviting the user to complete it at their own pace. "
                        "There may be several active quizzes at once — do not cancel or replace other quizzes. "
                        "CRITICAL: NEVER reveal answers, hints, or example solutions."
                    )

                # On-demand full stage exam OR fixed-time goal trigger
                if not nav_handled and next_stage is not None:
                    if allow_on_demand and stage_mode == "test_gated" and detect_on_demand_test_request(user_text):
                        row.phase = "test_in_progress"
                        await self._push_stage(req_id, "generating_exam")
                        generated_exam = await generate_structured_exam(
                            provider_id=eval_pid,
                            failover_provider_id=failover_pid,
                            current_stage=current_stage,
                            next_stage=next_stage,
                            evaluation_rules=str(config.get("evaluation_rules") or ""),
                            allowed_question_types=allowed_qtypes,
                            question_count=qcount,
                            weak_areas=(row.last_evaluation_json or {}).get("weak_areas") or [],
                            recent_transcript=transcript,
                            explanation_language=explanation_lang,
                            exam_design_instructions=exam_design_instructions,
                        )
                        delivery_mode = str(config.get("test_delivery_mode") or "single_sheet")
                        generated_exam["delivery_mode"] = delivery_mode
                        if delivery_mode == "interactive_multi_turn":
                            generated_exam["current_q_index"] = 0
                            generated_exam["collected_answers"] = {}
                        stored_exam = generated_exam
                        _attach_active_test(row, stored_exam, replace_scopes={"stage"})
                        if delivery_mode == "interactive_multi_turn" and generated_exam.get("questions"):
                            q0 = generated_exam["questions"][0]
                            generated_exam = {**generated_exam, "questions": [q0]}
                            turn_directive = (
                                f"EXAM QUESTION 1 OF {len(stored_exam['questions'])}: "
                                "Ask ONLY Question 1 below and wait for the user's answer before continuing."
                            )
                        else:
                            turn_directive = (
                                f"The user requested an exam to advance from {current_stage['label']} to {next_stage['label']}. "
                                "Present the exam below clearly and encouragingly without revealing any answers."
                            )
                        await db.commit()
                    elif row.cooldown_remaining <= 0 and str(config.get("goal_trigger_mode") or "") == "fixed_time":
                        goal_ok, _ = check_goal_satisfied(
                            config=config,
                            stage=current_stage,
                            readiness_score=row.readiness_score,
                            completed_milestones=list(row.completed_milestones or []),
                            turns_in_stage=row.turns_in_stage,
                            stage_entered_at=row.stage_entered_at,
                        )
                        if goal_ok and stage_mode == "test_gated":
                            row.phase = "test_ready"
                            await db.commit()

            # ---------------------------------------------------------------
            # F. End-of-Stage Exam Proposal & Grading Lifecycle
            # ---------------------------------------------------------------
            if not early_turn_handled and row.phase == "test_ready" and next_stage is not None and not turn_directive:
                turn_directive = (
                    f"EXAM PROPOSAL REQUIRED: The user has reached readiness ({row.readiness_score}%) "
                    f"to advance from {current_stage['label']} to {next_stage['label']}! "
                    f"Congratulate them briefly on their progress and ask if they would like to take the "
                    f"{next_stage['label']} advancement exam now."
                )

            elif not early_turn_handled and row.phase == "test_proposed" and next_stage is not None:
                reply_cls = await classify_test_proposal_reply(
                    user_text=user_text,
                    provider_id=classifier_pid,
                    failover_provider_id=classifier_failover_pid,
                )
                if reply_cls == "accept":
                    row.phase = "test_in_progress"
                    await self._push_stage(req_id, "generating_exam")
                    generated_exam = await generate_structured_exam(
                        provider_id=eval_pid,
                        failover_provider_id=failover_pid,
                        current_stage=current_stage,
                        next_stage=next_stage,
                        evaluation_rules=str(config.get("evaluation_rules") or ""),
                        allowed_question_types=allowed_qtypes,
                        question_count=qcount,
                        weak_areas=(row.last_evaluation_json or {}).get("weak_areas") or [],
                        recent_transcript=transcript,
                        explanation_language=explanation_lang,
                        exam_design_instructions=exam_design_instructions,
                    )
                    delivery_mode = str(config.get("test_delivery_mode") or "single_sheet")
                    generated_exam["delivery_mode"] = delivery_mode
                    if delivery_mode == "interactive_multi_turn":
                        generated_exam["current_q_index"] = 0
                        generated_exam["collected_answers"] = {}
                    stored_exam = generated_exam
                    _attach_active_test(row, stored_exam, replace_scopes={"stage"})
                    if delivery_mode == "interactive_multi_turn" and generated_exam.get("questions"):
                        q0 = generated_exam["questions"][0]
                        generated_exam = {**generated_exam, "questions": [q0]}
                        turn_directive = (
                            f"EXAM ACCEPTED — QUESTION 1 OF {len(stored_exam['questions'])}: "
                            "Present ONLY Question 1 below without revealing answers."
                        )
                    else:
                        turn_directive = (
                            f"EXAM ACCEPTED: Present the {next_stage['label']} exam below clearly and encouragingly. "
                            "Do NOT reveal answers or give hints yet."
                        )
                    await db.commit()
                else:
                    row.phase = "active"
                    row.cooldown_remaining = cooldown_turns
                    turn_directive = (
                        f"The user chose to postpone the exam. Respect their choice warmly and continue normal "
                        f"{current_stage['label']} conversation/practice."
                    )
                    await db.commit()

            elif not early_turn_handled and row.phase == "test_in_progress" and generated_exam is None:
                stage_exam = _select_phase_exam(
                    row, expected_scopes={"stage"}, submitted_exam_id=submitted_exam_id
                )
                if detect_exam_cancel_request(user_text):
                    row.phase = "active"
                    if stage_exam is not None:
                        _remove_active_test(row, exam_id=str(stage_exam.get("exam_id") or ""))
                    else:
                        _remove_active_test(row, scopes={"stage"})
                    row.cooldown_remaining = cooldown_turns
                    turn_directive = "The user cancelled the exam. Acknowledge warmly and resume normal practice."
                    await db.commit()
                elif stage_exam is not None:
                    exam_obj = dict(stage_exam)
                    questions_all = list(exam_obj.get("questions") or [])
                    if (
                        exam_obj.get("delivery_mode") == "interactive_multi_turn"
                        and "[OPENPIPE_EXAM_SUBMISSION]" not in user_text
                    ):
                        qidx = int(exam_obj.get("current_q_index") or 0)
                        collected = dict(exam_obj.get("collected_answers") or {})
                        if 0 <= qidx < len(questions_all):
                            collected[questions_all[qidx]["id"]] = user_text
                        if qidx + 1 < len(questions_all):
                            exam_obj["collected_answers"] = collected
                            exam_obj["current_q_index"] = qidx + 1
                            _upsert_active_test(row, exam_obj)
                            next_q = questions_all[qidx + 1]
                            generated_exam = {**exam_obj, "questions": [next_q]}
                            turn_directive = (
                                f"EXAM QUESTION {qidx + 2} OF {len(questions_all)}: "
                                "Acknowledge the user's answer neutrally (do NOT grade yet) and present the next question below."
                            )
                            await db.commit()
                            questions_all = []
                        else:
                            user_text = "\n".join(f"{qid}: {ans}" for qid, ans in collected.items())

                    if questions_all:
                        await self._push_stage(req_id, "grading")
                        result = await grade_exam_submission(
                            provider_id=eval_pid,
                            failover_provider_id=failover_pid,
                            exam=exam_obj,
                            user_text=user_text,
                            stages=stages,
                            current_idx=current_idx,
                            config=config,
                            explanation_language=explanation_lang,
                            ignore_accents=ignore_accents,
                        )
                        last_exam_result = result
                        verdict = result["verdict"]
                        old_stage_label = current_stage["label"]
                        stage_changed = False

                        if verdict == "promote":
                            row.current_stage_id = result["new_stage_id"]
                            row.readiness_score = 0
                            row.completed_milestones = []
                            row.turns_in_stage = 0
                            row.cooldown_remaining = 0
                            row.stage_entered_at = datetime.now(timezone.utc)
                            stage_changed = True
                        elif verdict == "demote":
                            row.current_stage_id = result["new_stage_id"]
                            row.readiness_score = 50
                            row.completed_milestones = []
                            row.turns_in_stage = 0
                            row.cooldown_remaining = cooldown_turns
                            row.stage_entered_at = datetime.now(timezone.utc)
                            stage_changed = True
                        else:
                            row.readiness_score = min(row.readiness_score, 65)
                            row.cooldown_remaining = cooldown_turns

                        row.phase = "active"
                        _remove_active_test(row, exam_id=str(stage_exam.get("exam_id") or ""))
                        row.last_evaluation_json = {"type": "exam", **result}
                        history_list = list(row.assessment_history_json or [])
                        history_list.append(
                            {
                                "type": "exam",
                                "score": result["score"],
                                "verdict": verdict,
                                "from_stage": result["previous_stage_id"],
                                "to_stage": result["new_stage_id"],
                                "feedback_summary": result["feedback_summary"],
                                "timestamp": result["graded_at"],
                            }
                        )
                        row.assessment_history_json = history_list[-30:]
                        row.last_evaluated_at = datetime.now(timezone.utc)

                        current_idx = find_stage_index(stages, row.current_stage_id)
                        new_plan = None
                        if stage_changed and enable_step_plan:
                            new_plan = await self._ensure_stage_plan(
                                db=db, row=row,
                                config=config,
                                stages=stages,
                                current_idx=current_idx,
                                eval_pid=eval_pid,
                                failover_pid=failover_pid,
                                weak_areas=result.get("weak_areas"),
                                force_regenerate=True,
                                explanation_language=explanation_lang,
                                request_id=req_id,
                            )
                        await db.commit()

                        verdict_verb = (
                            f"PASSED & PROMOTED from {old_stage_label} to {result['new_stage_label']}"
                            if verdict == "promote"
                            else f"DECREASED from {old_stage_label} to {result['new_stage_label']}"
                            if verdict == "demote"
                            else f"STAYED at {old_stage_label}"
                        )
                        plan_note = ""
                        if new_plan:
                            s1 = get_active_step(new_plan)
                            plan_note = (
                                f" A brand-new {len(new_plan['steps'])}-step plan ({new_plan['from_stage_id']} → "
                                f"{new_plan['to_stage_id']}) has been created — introduce it briefly starting with "
                                f"Step 1 ({s1['title'] if s1 else ''})."
                            )
                        turn_directive = (
                            f"OFFICIAL EXAM RESULT (AUTHORITATIVE — DO NOT CONTRADICT): "
                            f"Score: {result['score']}/100 (pass mark: {result['pass_score']}%). "
                            f"Verdict: {verdict_verb}. Summary: {result['feedback_summary']}. "
                            f"Weak areas: {', '.join(result.get('weak_areas') or []) or 'None'}."
                            f"{plan_note}"
                        )
                else:
                    remaining_stage = _find_test_by_scope(_row_active_tests(row), {"stage"})
                    if remaining_stage is not None:
                        turn_directive = "That submission did not match the active stage exam. Invite the user to complete it below."
                    else:
                        # Phase drift recovery: clear a stuck stage-exam phase when no exam exists.
                        row.phase = "active"
                        _remove_active_test(row, scopes={"stage"})
                        row.cooldown_remaining = cooldown_turns
                        await db.commit()
                        turn_directive = "No active stage exam was found. Resume normal practice warmly."

            if last_exam_result is not None or early_turn_handled:
                _remember(_skip_post_eval_keys, f"{pid}:{sid}", None)

            prog_ctx = build_progression_context(
                stages=stages,
                current_idx=current_idx,
                readiness_score=row.readiness_score,
                completed_milestones=list(row.completed_milestones or []),
                phase=row.phase,
                turns_in_stage=row.turns_in_stage,
                turn_directive=turn_directive,
                last_exam_result=last_exam_result,
                generated_exam=generated_exam,
                plan=row.plan_json if enable_step_plan else None,
                unlocked_achievements=list(row.unlocked_achievements_json or []),
                explanation_language=explanation_lang,
                ignore_accents=ignore_accents,
                client_mode=str(ctx.get("client_mode") or "openai_api"),
                is_language_learning=is_lang_mode,
                planner_instructions=planner_instructions,
            )

            return self._build_read_output(config, msg, ctx, prog_ctx, last_exam_result)

    async def _execute_update(self, config: dict, msg: PipelineMessage) -> None:
        ctx = dict(msg.context or {})
        pid = str(ctx.get("pipeline_id") or config.get("pipeline_id") or "default")
        sid = str(ctx.get("session_id") or msg.session_id or "default")
        assistant_text = extract_text_data(msg).strip()
        if not assistant_text or is_pipeline_error_text(assistant_text):
            return

        key = f"{pid}:{sid}"
        if key in _skip_post_eval_keys:
            _skip_post_eval_keys.pop(key, None)
            _pending_user_turn.pop(key, None)
            _pending_transcript.pop(key, None)
            return

        stages = parse_stages(config.get("stages_json"))
        user_text = str(
            ctx.get("progression_user_text")
            or ctx.get("working_memory_user_text")
            or _pending_user_turn.pop(f"{pid}:{sid}", "")
            or ""
        ).strip()
        cached_tr, cached_sum = _pending_transcript.pop(f"{pid}:{sid}", ("", ""))
        transcript = f"{cached_tr}\nASSISTANT: {assistant_text[:800]}".strip() if cached_tr else f"USER: {user_text}\nASSISTANT: {assistant_text[:800]}"

        eval_pid = str(config.get("evaluator_provider_id") or "").strip()
        classifier_pid = str(config.get("classifier_provider_id") or "").strip() or eval_pid
        failover_pid = str(config.get("failover_provider_id") or "").strip() or None
        classifier_failover_pid = failover_pid or (eval_pid if eval_pid and classifier_pid != eval_pid else None)
        cadence = max(1, int(config.get("evaluation_cadence_turns") or 1))
        default_adv_mode = str(config.get("default_advancement_mode") or "test_gated")
        allow_demotion = bool(config.get("allow_demotion", True))
        demote_below = max(0, int(config.get("demote_below_score") or 35))
        enable_step_plan = bool(config.get("enable_step_plan", True))

        async with AsyncSessionLocal() as db:
            row = await _get_or_create_record(db, pid, sid, stages, config.get("initial_stage_id"))

            if row.phase == "test_ready":
                row.phase = "test_proposed"
                await db.commit()
                return

            if row.phase in (
                "welcome_proposed",
                "welcome_test_in_progress",
                "step_test_in_progress",
                "step_check_in_progress",
                "test_proposed",
                "test_in_progress",
            ):
                return

            row.total_turns += 1
            row.turns_in_stage += 1
            if row.cooldown_remaining > 0:
                row.cooldown_remaining -= 1

            current_idx = find_stage_index(stages, row.current_stage_id)
            current_stage = stages[current_idx]
            next_stage = stages[current_idx + 1] if current_idx + 1 < len(stages) else None
            prev_stage = stages[current_idx - 1] if current_idx > 0 else None
            stage_mode = resolve_stage_advancement_mode(current_stage, default_adv_mode)
            active_step = get_active_step(row.plan_json) if enable_step_plan else None

            eval_result = None
            if classifier_pid and (row.turns_in_stage % cadence == 0):
                eval_result = await evaluate_intermediate_progress(
                    provider_id=classifier_pid,
                    failover_provider_id=classifier_failover_pid,
                    stages=stages,
                    current_idx=current_idx,
                    readiness_score=row.readiness_score,
                    completed_milestones=list(row.completed_milestones or []),
                    evaluation_rules=str(config.get("evaluation_rules") or ""),
                    transcript=transcript,
                    working_summary=cached_sum,
                    active_step=active_step,
                )
                if eval_result:
                    row.readiness_score = eval_result["readiness_score"]
                    row.completed_milestones = eval_result["completed_milestones"]
                    row.last_evaluation_json = {"type": "continuous", **eval_result}
                    row.last_evaluated_at = datetime.now(timezone.utc)

                    # Advance teaching sub-phases, unlock achievements, or complete step in checking mode
                    if enable_step_plan and isinstance(row.plan_json, dict) and active_step:
                        enable_teach_check = bool(config.get("enable_teach_and_check_phases", False))
                        plan_working = dict(row.plan_json)

                        # 1) Unlock any newly demonstrated achievements
                        ach_ids = eval_result.get("unlocked_achievement_ids") or []
                        if ach_ids:
                            plan_working, newly_u = unlock_step_achievements(
                                plan_working,
                                step_index=int(active_step["index"]),
                                achievement_ids=ach_ids,
                            )
                            if newly_u:
                                row.unlocked_achievements_json = merge_unlocked_achievements(
                                    list(row.unlocked_achievements_json or []), newly_u
                                )

                        step_mode = str(active_step.get("step_mode") or "checking")
                        step_mastery = int(eval_result.get("active_step_mastery") or 0)

                        # 2) If in TEACHING mode: hold sub-phase on open question, else advance sub-phase when ready
                        if enable_teach_check and step_mode == "teaching":
                            if eval_result.get("subphase_ready_to_advance") and not eval_result.get("user_has_open_question"):
                                plan_working, _sp_ev = advance_teaching_subphase(plan_working)
                            row.plan_json = plan_working
                        # 3) In CHECKING mode (or non-teach/check mode): complete step when mastery demonstrated
                        elif eval_result.get("active_step_completed"):
                            plan_working, newly_u = unlock_step_achievements(
                                plan_working,
                                step_index=int(active_step["index"]),
                                unlock_all_for_step=True,
                            )
                            if newly_u:
                                row.unlocked_achievements_json = merge_unlocked_achievements(
                                    list(row.unlocked_achievements_json or []), newly_u
                                )
                            updated_plan, _ev = complete_active_step(
                                plan_working,
                                mastery_score=max(step_mastery, 80),
                                status="completed",
                            )
                            row.plan_json = updated_plan
                            row.readiness_score = max(row.readiness_score, compute_plan_progress_pct(updated_plan))
                        else:
                            if step_mastery > 0:
                                steps_copy = [dict(s) for s in (plan_working.get("steps") or [])]
                                for s in steps_copy:
                                    if int(s["index"]) == int(active_step["index"]):
                                        if plan_working.get("is_revisiting"):
                                            s["revisit_progress"] = max(int(s.get("revisit_progress") or 0), step_mastery)
                                        else:
                                            s["mastery_score"] = max(int(s.get("mastery_score") or 0), step_mastery)
                                plan_working["steps"] = steps_copy
                            row.plan_json = plan_working

            # Demotion check in direct ai_evaluation mode
            if (
                stage_mode == "ai_evaluation"
                and allow_demotion
                and prev_stage is not None
                and eval_result
                and eval_result.get("decision") == "demote"
                and row.readiness_score <= demote_below
            ):
                old_id = row.current_stage_id
                row.current_stage_id = prev_stage["id"]
                row.readiness_score = 50
                row.completed_milestones = []
                row.turns_in_stage = 0
                row.stage_entered_at = datetime.now(timezone.utc)
                hist = list(row.assessment_history_json or [])
                hist.append(
                    {
                        "type": "ai_evaluation",
                        "verdict": "demote",
                        "from_stage": old_id,
                        "to_stage": prev_stage["id"],
                        "feedback_summary": eval_result.get("reasoning", ""),
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }
                )
                row.assessment_history_json = hist[-30:]
                if enable_step_plan:
                    await self._ensure_stage_plan(
                        db=db, row=row, config=config, stages=stages, current_idx=current_idx - 1,
                        eval_pid=eval_pid, failover_pid=failover_pid, force_regenerate=True,
                    )
                await db.commit()
                return

            # Check goal trigger (OR all plan steps completed) for advancement / exam proposal
            if next_stage is not None:
                goal_ok, _ = check_goal_satisfied(
                    config=config,
                    stage=current_stage,
                    readiness_score=row.readiness_score,
                    completed_milestones=list(row.completed_milestones or []),
                    turns_in_stage=row.turns_in_stage,
                    stage_entered_at=row.stage_entered_at,
                )
                plan_done = enable_step_plan and are_all_steps_completed(row.plan_json)
                if goal_ok or plan_done:
                    if stage_mode == "ai_evaluation":
                        old_id = row.current_stage_id
                        row.current_stage_id = next_stage["id"]
                        row.readiness_score = 0
                        row.completed_milestones = []
                        row.turns_in_stage = 0
                        row.stage_entered_at = datetime.now(timezone.utc)
                        hist = list(row.assessment_history_json or [])
                        hist.append(
                            {
                                "type": "ai_evaluation",
                                "verdict": "promote",
                                "from_stage": old_id,
                                "to_stage": next_stage["id"],
                                "feedback_summary": (eval_result or {}).get("reasoning", "Stage goal met."),
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                            }
                        )
                        row.assessment_history_json = hist[-30:]
                        if enable_step_plan:
                            await self._ensure_stage_plan(
                                db=db, row=row, config=config, stages=stages, current_idx=current_idx + 1,
                                eval_pid=eval_pid, failover_pid=failover_pid, force_regenerate=True,
                            )
                    elif stage_mode == "test_gated" and row.cooldown_remaining <= 0:
                        row.phase = "test_ready"

            await db.commit()

    @classmethod
    async def collect_chat_turn_metadata(
        cls,
        db: Any,
        *,
        pipeline_id: str,
        session_id: str,
        raw_user_text: str,
    ) -> Dict[str, Any]:
        """Attach exam_result metadata to persisted Studio replies for exam submissions."""
        if "[OPENPIPE_EXAM_SUBMISSION]" not in (raw_user_text or ""):
            return {}
        try:
            from .exam_toolbox import extract_submitted_exam_id

            submitted_exam_id = extract_submitted_exam_id(raw_user_text)
            row = (
                await db.execute(
                    select(ProgressionRecord).where(
                        ProgressionRecord.pipeline_id == pipeline_id,
                        ProgressionRecord.session_key == session_id,
                    )
                )
            ).scalar_one_or_none()
            if row is None or not isinstance(row.last_evaluation_json, dict):
                return {}
            last_eval = row.last_evaluation_json
            eval_type = last_eval.get("type")
            eval_exam_id = str(last_eval.get("exam_id") or "").strip()
            matches_exam = not submitted_exam_id or not eval_exam_id or submitted_exam_id == eval_exam_id
            if eval_type in (
                "exam",
                "welcome_placement",
                "step_test",
                "step_check",
                "practice_quiz",
            ) and matches_exam:
                return {"exam_result": last_eval}
        except Exception as exc:
            logger.debug("Could not attach exam_result metadata to persisted message: %s", exc)
        return {}

    @classmethod
    async def on_session_cleared(cls, db: Any, session_id: str, pipeline_id: Optional[str] = None) -> None:
        from sqlalchemy import delete

        stmt = delete(ProgressionRecord).where(ProgressionRecord.session_key == session_id)
        if pipeline_id:
            stmt = stmt.where(ProgressionRecord.pipeline_id == pipeline_id)
        await db.execute(stmt)

    @classmethod
    async def get_session_metadata(
        cls,
        db: Any,
        sessions: List[Dict[str, Any]],
    ) -> Dict[str, Dict[str, Any]]:
        sids = [str(s["id"]) for s in sessions if s.get("id")]
        if not sids:
            return {}
        rows = (
            await db.execute(select(ProgressionRecord).where(ProgressionRecord.session_key.in_(sids)))
        ).scalars().all()
        by_key: Dict[str, ProgressionRecord] = {}
        for p in rows:
            by_key[f"{p.pipeline_id}:{p.session_key}"] = p
            by_key.setdefault(p.session_key, p)
        result: Dict[str, Dict[str, Any]] = {}
        for s in sessions:
            sid = str(s["id"])
            pid = s.get("pipeline_id")
            prog = by_key.get(f"{pid}:{sid}") or by_key.get(sid)
            if prog is not None:
                result[sid] = {
                    "progression_stage": prog.current_stage_id,
                    "progression_readiness": int(prog.readiness_score),
                    "progression_phase": prog.phase,
                    "has_active_quiz": bool(_row_active_tests(prog)),
                }
        return result
