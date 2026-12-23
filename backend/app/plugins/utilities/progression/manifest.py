"""Progression & Exam Tracker Node Manifest & JSON Schema Definition."""
from __future__ import annotations

from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest

from .presets import DEFAULT_QUESTION_TYPES, DOMAIN_PRESETS, default_stages_json


def build_progression_manifest() -> PluginManifest:
    default_preset = DOMAIN_PRESETS["cefr_language"]
    return PluginManifest(
        plugin_id="progression_utility",
        name="Progression & Exam Tracker",
        plugin_category="utility",
        icon="trending-up",
        description=(
            "Generic stage progression engine with one-time Welcome Placement Test, dynamic step-by-step plans, "
            "non-linear step navigation, dual step-skip modes, and interactive Duolingo-style exams."
        ),
        provided_nodes=[
            NodeManifest(
                node_type_id="progression_tracker",
                name="Progression & Exam Tracker",
                description=(
                    "Wire read_input → read_output before the LLM to expose {{ progression.* }} and handle welcome/step/stage exams, "
                    "and wire the LLM reply into update_input to evaluate progress and step mastery after each turn."
                ),
                node_class="native",
                placement="middle",
                ui_stage="preparing",
                ui_category="Context",
                icon="trending-up",
                color="amber",
                config_schema={
                    "type": "object",
                    "required": ["evaluator_provider_id"],
                    "properties": {
                        "stages_json": {
                            "type": "string",
                            "title": "Progression Stages, Milestones & Rules",
                            "ui:widget": "progression_stages_editor",
                            "default": default_stages_json("cefr_language"),
                            "description": "Define ordered levels/stages, milestones, written evaluation criteria, and stage behavior instructions (or load a domain preset).",
                        },
                        "initial_stage_id": {
                            "type": "string",
                            "title": "Initial Stage ID (optional)",
                            "default": "",
                            "placeholder": "Defaults to first stage (e.g. A1)",
                        },
                        "evaluator_provider_id": {
                            "type": "string",
                            "title": "Planner, Exam & Grading LLM (Deep / Smart)",
                            "ui:widget": "capability_instance_selector",
                            "target_capability": "llm",
                            "description": "Primary LLM used for generating step-by-step plans, creating exams/exercises, and grading open-ended answers (also used for classification if Fast Classifier LLM is empty).",
                        },
                        "classifier_provider_id": {
                            "type": "string",
                            "title": "Fast Classifier & Progress LLM (optional)",
                            "ui:widget": "capability_instance_selector",
                            "target_capability": "llm",
                            "description": "Optional smaller/faster LLM for turn-by-turn progress/sub-phase evaluation and yes/no proposal classification. Falls back to the primary LLM when left empty.",
                        },
                        "failover_provider_id": {
                            "type": "string",
                            "title": "Evaluator Failover Provider (optional)",
                            "ui:widget": "capability_instance_selector",
                            "target_capability": "llm",
                        },
                        "enable_welcome_test": {
                            "type": "boolean",
                            "title": "Offer Welcome Placement Test on New Session (Once)",
                            "default": False,
                            "description": "When ON, the assistant asks once on Turn 1 if the user wants a placement test to assess their starting level or skip.",
                        },
                        "welcome_test_question_count": {
                            "type": "integer",
                            "title": "Welcome Placement Test Questions",
                            "default": 6,
                            "minimum": 2,
                            "maximum": 12,
                            "ui:visible_when": {"field": "enable_welcome_test", "equals": True},
                        },
                        "enable_step_plan": {
                            "type": "boolean",
                            "title": "Generate Dynamic Step-by-Step Progression Plan",
                            "default": True,
                            "description": "Creates an ordered multi-step plan from the current level to the next level, with full step revisit & skip navigation.",
                        },
                        "steps_per_stage": {
                            "type": "integer",
                            "title": "Steps per Stage Plan",
                            "default": 10,
                            "minimum": 2,
                            "maximum": 12,
                            "ui:visible_when": {"field": "enable_step_plan", "equals": True},
                        },
                        "enable_teach_and_check_phases": {
                            "type": "boolean",
                            "title": "Two-Stage Steps: Teaching Sub-Phases → Interactive Checking",
                            "default": False,
                            "description": "When ON, each step first presents lesson sub-phases (explanations, examples, target achievements & Q&A) before running interactive checking exercises.",
                            "ui:visible_when": {"field": "enable_step_plan", "equals": True},
                        },
                        "teaching_subphases_per_step": {
                            "type": "integer",
                            "title": "Teaching Sub-Phases per Step",
                            "default": 3,
                            "minimum": 1,
                            "maximum": 5,
                            "ui:visible_when": {"field": "enable_teach_and_check_phases", "equals": True},
                        },
                        "checking_style": {
                            "type": "string",
                            "title": "Step Checking Style",
                            "enum": ["interactive_exercises", "conversational_practice"],
                            "enumNames": [
                                "Interactive Toolbox Exercises + Tutor Feedback (Recommended)",
                                "Conversational Practice Questions in Chat",
                            ],
                            "default": "interactive_exercises",
                            "ui:visible_when": {"field": "enable_teach_and_check_phases", "equals": True},
                        },
                        "allow_direct_step_skip": {
                            "type": "boolean",
                            "title": "Allow Direct Step Skip ('Just Skip')",
                            "default": True,
                            "ui:visible_when": {"field": "enable_step_plan", "equals": True},
                        },
                        "allow_test_step_skip": {
                            "type": "boolean",
                            "title": "Allow Step Skip via Mini-Test ('Skip with Test')",
                            "default": True,
                            "ui:visible_when": {"field": "enable_step_plan", "equals": True},
                        },
                        "allow_practice_quizzes": {
                            "type": "boolean",
                            "title": "Allow Interactive Practice Quizzes / Exercises On Request",
                            "default": True,
                            "description": "When ON, learner requests like 'quiz me', 'give me exercises', or 'another quiz' create interactive quiz cards that stack alongside any active exam without changing progression.",
                        },
                        "practice_quiz_question_count": {
                            "type": "integer",
                            "title": "Practice Quiz Questions",
                            "default": 4,
                            "minimum": 1,
                            "maximum": 10,
                            "ui:visible_when": {"field": "allow_practice_quizzes", "equals": True},
                        },
                        "step_test_question_count": {
                            "type": "integer",
                            "title": "Step Mini-Test Questions",
                            "default": 4,
                            "minimum": 1,
                            "maximum": 8,
                            "ui:visible_when": {"field": "allow_test_step_skip", "equals": True},
                        },
                        "step_test_pass_score": {
                            "type": "integer",
                            "title": "Step Mini-Test Pass Score (%)",
                            "default": 75,
                            "minimum": 1,
                            "maximum": 100,
                            "ui:visible_when": {"field": "allow_test_step_skip", "equals": True},
                        },
                        "evaluation_rules": {
                            "type": "string",
                            "title": "Global Evaluation Rules / Rubric",
                            "ui:widget": "textarea",
                            "ui:options": {"rows": 4},
                            "default": default_preset["evaluation_rules"],
                        },
                        "planner_instructions": {
                            "type": "string",
                            "title": "Planner & Sub-Phase Style Instructions (optional)",
                            "ui:widget": "textarea",
                            "ui:options": {"rows": 4},
                            "default": default_preset.get("planner_instructions", ""),
                            "description": "Customizes how step plans and sub-phases are structured for this domain (e.g., language textbook tables, physics derivations & worked examples, RPG scenes & choices, or relationship rapport beats).",
                        },
                        "exam_design_instructions": {
                            "type": "string",
                            "title": "Exam / Check Design Instructions (optional)",
                            "ui:widget": "textarea",
                            "ui:options": {"rows": 3},
                            "default": default_preset.get("exam_design_instructions", ""),
                            "description": "Customizes the style of generated assessments or checks (e.g., DELE contextual language tasks, STEM calculation problems, in-world RPG puzzles, or support verification checklists).",
                        },
                        "is_language_learning": {
                            "type": "boolean",
                            "title": "Language Learning Mode (CEFR Native/Target Ratio & Accent Rules)",
                            "default": False,
                            "description": "Enable ONLY for language-tutor pipelines (applies beginner native/target explanation language guardrails and optional keyboard accent tolerance). Leave OFF for Physics, RPG, Relationships, Sales, or Support.",
                        },
                        "default_advancement_mode": {
                            "type": "string",
                            "title": "Default Stage Gate Mode",
                            "enum": ["test_gated", "ai_evaluation"],
                            "enumNames": [
                                "Exam / Test Gated (Propose & grade test when ready)",
                                "Direct AI Evaluation (Auto-advance when goal is met)",
                            ],
                            "default": "test_gated",
                        },
                        "goal_trigger_mode": {
                            "type": "string",
                            "title": "Progression Goal Trigger",
                            "enum": ["ai_and_minimum_pacing", "ai_readiness", "fixed_turns", "fixed_time"],
                            "enumNames": [
                                "AI Readiness + Minimum Turns/Time (Recommended)",
                                "AI Evaluation & Milestones Only",
                                "Fixed Turn Count in Stage",
                                "Fixed Elapsed Time in Stage (Minutes)",
                            ],
                            "default": "ai_and_minimum_pacing",
                        },
                        "advancement_threshold": {
                            "type": "integer",
                            "title": "AI Readiness Threshold (%)",
                            "default": 85,
                            "minimum": 10,
                            "maximum": 100,
                            "ui:visible_when": {"field": "goal_trigger_mode", "equals": ["ai_and_minimum_pacing", "ai_readiness"]},
                        },
                        "require_all_milestones": {
                            "type": "boolean",
                            "title": "Require All Stage Milestones Completed",
                            "default": True,
                            "ui:visible_when": {"field": "goal_trigger_mode", "equals": ["ai_and_minimum_pacing", "ai_readiness"]},
                        },
                        "goal_turns_in_stage": {
                            "type": "integer",
                            "title": "Goal Turns in Stage",
                            "default": 6,
                            "minimum": 1,
                            "maximum": 200,
                            "ui:visible_when": {"field": "goal_trigger_mode", "equals": "fixed_turns"},
                        },
                        "goal_minutes_in_stage": {
                            "type": "integer",
                            "title": "Goal Elapsed Minutes in Stage",
                            "default": 15,
                            "minimum": 1,
                            "maximum": 43200,
                            "ui:visible_when": {"field": "goal_trigger_mode", "equals": "fixed_time"},
                        },
                        "evaluation_cadence_turns": {
                            "type": "integer",
                            "title": "Evaluate Every N Turns",
                            "default": 1,
                            "minimum": 1,
                            "maximum": 20,
                        },
                        "history_turns_window": {
                            "type": "integer",
                            "title": "Past Turns Window for Evaluation",
                            "default": 8,
                            "minimum": 2,
                            "maximum": 30,
                        },
                        "allowed_question_types": {
                            "type": "array",
                            "title": "Exam Toolbox — Enabled Question Formats",
                            "ui:widget": "question_types_selector",
                            "default": DEFAULT_QUESTION_TYPES,
                        },
                        "test_delivery_mode": {
                            "type": "string",
                            "title": "Exam Delivery Mode",
                            "enum": ["single_sheet", "interactive_multi_turn"],
                            "enumNames": [
                                "Single Interactive Exam Sheet (Recommended)",
                                "One Question Per Turn (Multi-Turn)",
                            ],
                            "default": "single_sheet",
                        },
                        "test_question_count": {
                            "type": "integer",
                            "title": "Questions per Stage Exam",
                            "default": 6,
                            "minimum": 1,
                            "maximum": 12,
                        },
                        "test_pass_score": {
                            "type": "integer",
                            "title": "Stage Exam Pass Score (%)",
                            "default": 75,
                            "minimum": 1,
                            "maximum": 100,
                        },
                        "allow_demotion": {
                            "type": "boolean",
                            "title": "Allow Level Decrease (Demotion)",
                            "default": True,
                        },
                        "demote_below_score": {
                            "type": "integer",
                            "title": "Demote Below Score (%)",
                            "default": 35,
                            "minimum": 0,
                            "maximum": 90,
                            "ui:visible_when": {"field": "allow_demotion", "equals": True},
                        },
                        "allow_multi_stage_jump": {
                            "type": "boolean",
                            "title": "Allow Multi-Stage Jump on High Score",
                            "default": False,
                        },
                        "allow_on_demand_test": {
                            "type": "boolean",
                            "title": "Allow User to Request Stage Exam Early",
                            "default": True,
                        },
                        "propose_cooldown_turns": {
                            "type": "integer",
                            "title": "Cooldown Turns After Decline or Fail",
                            "default": 3,
                            "minimum": 0,
                            "maximum": 30,
                        },
                        "reset_progression": {
                            "type": "null",
                            "title": "Reset All Progression States for Pipeline",
                            "ui:widget": "action_button",
                            "ui:options": {
                                "icon": "Trash2",
                                "variant": "danger",
                                "confirm": True,
                                "request": {
                                    "method": "POST",
                                    "url": "/api/v1/progression/reset",
                                    "body_from_context": ["pipeline_id"],
                                },
                            },
                        },
                    },
                },
                io_inputs=[
                    IOPortDecl(id="read_input", label="Read & Exam Gate (Pre-LLM)", io_type="text", stream_modes=["batch"], required=False),
                    IOPortDecl(id="update_input", label="Evaluate Turn (Post-LLM)", io_type="text", stream_modes=["batch"], required=False),
                ],
                io_outputs=[
                    IOPortDecl(id="read_output", label="With Progression", io_type="text", stream_modes=["batch"], required=False),
                ],
                provides_llm_context_vars=[
                    LlmContextContribution(
                        namespace="progression",
                        tag="{{ progression.summary_block }}",
                        hint="Drop-in Markdown block with current stage, step-by-step plan, behavior guide, and exam directives.",
                    ),
                    LlmContextContribution(
                        namespace="progression",
                        tag="{{ progression.stage_id }}",
                        hint="Current stage ID (e.g. A1, discovery, friend).",
                    ),
                    LlmContextContribution(
                        namespace="progression",
                        tag="{{ progression.stage_label }}",
                        hint="Human-readable current stage label.",
                    ),
                    LlmContextContribution(
                        namespace="progression",
                        tag="{{ progression.active_step_title }}",
                        hint="Current active step title in the stage's progression plan.",
                    ),
                    LlmContextContribution(
                        namespace="progression",
                        tag="{{ progression.readiness_score }}",
                        hint="Intermediate readiness percentage (0-100) toward the next stage.",
                    ),
                    LlmContextContribution(
                        namespace="progression",
                        tag="{{ progression.phase }}",
                        hint="Lifecycle phase (welcome_proposed, active, step_test_in_progress, test_in_progress, etc.).",
                    ),
                    LlmContextContribution(
                        namespace="progression",
                        tag="{{ progression.turn_directive }}",
                        hint="High-priority instruction for welcome test, step navigation, or exam grading.",
                    ),
                ],
            ),
        ],
    )
