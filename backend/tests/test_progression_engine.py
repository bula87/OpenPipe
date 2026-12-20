"""Unit and end-to-end tests for the Generic Progression & Interactive Exam Toolbox Engine."""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone

from app.plugins.providers.openai import plugin as openai_mod
from app.plugins.utilities.progression import evaluator as prog_eval
from app.plugins.utilities.progression import exam_toolbox as toolbox
from app.plugins.utilities.progression.presets import DOMAIN_PRESETS, default_stages_json
from tests.test_openai_gateway import _FakeResponse, _MockHttpClient


def test_exam_toolbox_all_7_formats_scoring_and_sanitization():
    raw_exam = {
        "title": "A1 -> A2 Spanish Check",
        "instructions": "Answer all items.",
        "questions": [
            {
                "id": "q1",
                "type": "single_choice",
                "prompt": "Which verb describes temporary location?",
                "points": 15,
                "options": [{"id": "a", "label": "ser"}, {"id": "b", "label": "estar"}],
                "correct_option_id": "b",
                "explanation": "Use estar for locations.",
            },
            {
                "id": "q2",
                "type": "multiple_choice",
                "prompt": "Select all feminine nouns.",
                "points": 15,
                "options": [
                    {"id": "a", "label": "la casa"},
                    {"id": "b", "label": "el libro"},
                    {"id": "c", "label": "la mesa"},
                ],
                "correct_option_ids": ["a", "c"],
            },
            {
                "id": "q3",
                "type": "fill_blank",
                "prompt": "Complete the sentence",
                "sentence_template": "Ayer yo ___ al mercado y ___ pan.",
                "word_bank": ["fui", "compré", "voy"],
                "correct_answers": ["fui", "compré"],
                "points": 20,
            },
            {
                "id": "q4",
                "type": "matching",
                "prompt": "Match Spanish to English",
                "pairs": [{"left": "hola", "right": "hello"}, {"left": "gracias", "right": "thanks"}],
                "points": 15,
            },
            {
                "id": "q5",
                "type": "word_order",
                "prompt": "Build the sentence",
                "correct_sequence": ["Yo", "hablo", "español"],
                "points": 15,
            },
            {
                "id": "q6",
                "type": "true_false",
                "prompt": "'Estar' is used for permanent professions.",
                "correct_answer": False,
                "points": 10,
            },
            {
                "id": "q7",
                "type": "short_answer",
                "prompt": "Introduce yourself in Spanish.",
                "points": 10,
                "rubric": "Must include name and greeting.",
            },
        ],
    }

    exam = toolbox.normalize_exam_payload(
        raw_exam,
        title="Fallback",
        target_stage_id="A2",
        allowed_types=list(toolbox.VALID_QUESTION_TYPES),
        expected_count=7,
    )
    assert len(exam["questions"]) == 7

    # Client sanitization must strip all answer keys & rubrics
    client_exam = toolbox.sanitize_exam_for_client(exam)
    assert client_exam is not None
    for q in client_exam["questions"]:
        assert "answer_key" not in q
        assert "rubric" not in q

    # Markdown renderer produces clean readable text
    md = toolbox.render_exam_markdown(exam)
    assert "A1 -> A2 Spanish Check" in md
    assert "(A) ser" in md
    assert "Ayer yo ___ al mercado" in md

    # Deterministic scoring on all 6 objective questions + queueing q7 for LLM
    matching_q = next(q for q in exam["questions"] if q["id"] == "q4")
    correct_pair_map = dict(matching_q["answer_key"])
    answers = {
        "q1": "b",
        "q2": ["a", "c"],
        "q3": ["fui", "compre"],  # accent-tolerant match!
        "q4": correct_pair_map,
        "q5": ["Yo", "hablo", "espanol"],  # accent-tolerant match!
        "q6": False,
        "q7": "Hola, me llamo Ana.",
    }
    scored, needs_llm = toolbox.score_objective_questions(exam, answers)
    assert len(scored) == 6
    assert all(item["correct"] is True for item in scored)
    assert len(needs_llm) == 1
    assert needs_llm[0]["id"] == "q7"


def test_goal_trigger_modes():
    stage = DOMAIN_PRESETS["cefr_language"]["stages"][0]  # A1, min_turns=4
    all_ms = list(stage["milestones"])
    now = datetime.now(timezone.utc)

    # ai_readiness: requires threshold + milestones
    ok, _ = prog_eval.check_goal_satisfied(
        config={"goal_trigger_mode": "ai_readiness", "advancement_threshold": 85, "require_all_milestones": True},
        stage=stage,
        readiness_score=90,
        completed_milestones=all_ms,
        turns_in_stage=1,
        stage_entered_at=now,
        now=now,
    )
    assert ok is True

    # ai_and_minimum_pacing: blocked when turns < min_turns
    ok2, _ = prog_eval.check_goal_satisfied(
        config={"goal_trigger_mode": "ai_and_minimum_pacing", "advancement_threshold": 85, "require_all_milestones": True},
        stage=stage,
        readiness_score=95,
        completed_milestones=all_ms,
        turns_in_stage=2,
        stage_entered_at=now,
        now=now,
    )
    assert ok2 is False

    # fixed_turns
    ok3, _ = prog_eval.check_goal_satisfied(
        config={"goal_trigger_mode": "fixed_turns", "goal_turns_in_stage": 5},
        stage=stage,
        readiness_score=10,
        completed_milestones=[],
        turns_in_stage=5,
        stage_entered_at=now,
        now=now,
    )
    assert ok3 is True

    # fixed_time
    ok4, _ = prog_eval.check_goal_satisfied(
        config={"goal_trigger_mode": "fixed_time", "goal_minutes_in_stage": 10},
        stage=stage,
        readiness_score=0,
        completed_milestones=[],
        turns_in_stage=0,
        stage_entered_at=now - timedelta(minutes=12),
        now=now,
    )
    assert ok4 is True


def _create_progression_pipeline(client, prov_id: str, slug: str, prog_cfg: dict) -> dict:
    dag = {
        "nodes": [
            {"id": "n_in", "type": "custom_node", "position": {"x": 0, "y": 0}, "data": {"plugin_type": "openai_api_ingress", "placement": "edge_ingress", "model_slug": slug, "history_mode": "auto"}},
            {"id": "n_prog", "type": "custom_node", "position": {"x": 200, "y": 0}, "data": {"plugin_type": "progression_tracker", "placement": "middle", "evaluator_provider_id": prov_id, **prog_cfg}},
            {"id": "n_llm", "type": "custom_node", "position": {"x": 400, "y": 0}, "data": {"plugin_type": "universal_llm", "placement": "middle", "provider_instance_id": prov_id, "streaming": False}},
            {"id": "n_out", "type": "custom_node", "position": {"x": 600, "y": 0}, "data": {"plugin_type": "openai_api_egress", "placement": "edge_egress"}},
        ],
        "edges": [
            {"id": "e1", "source": "n_in", "sourceHandle": "text_output", "target": "n_prog", "targetHandle": "read_input"},
            {"id": "e2", "source": "n_prog", "sourceHandle": "read_output", "target": "n_llm", "targetHandle": "text_input"},
            {"id": "e3", "source": "n_llm", "sourceHandle": "text_output", "target": "n_out", "targetHandle": "text_input"},
            {"id": "e4", "source": "n_llm", "sourceHandle": "text_output", "target": "n_prog", "targetHandle": "update_input"},
        ],
    }
    pipe = client.post("/api/v1/pipelines", json={"name": f"Prog {slug}", "dag_json": dag}).json()
    client.put(f"/api/v1/pipelines/{pipe['id']}", json={"is_enabled": True})
    return pipe


def test_full_exam_lifecycle_promote_stay_and_demote(client, monkeypatch):
    prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Prog Mock LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-prog/v1", "model": "mock-gpt", "api_key": "k"},
        },
    ).json()

    a1_milestones = DOMAIN_PRESETS["cefr_language"]["stages"][0]["milestones"]

    pipe = _create_progression_pipeline(
        client,
        prov["id"],
        "spanish-prog",
        {
            "stages_json": default_stages_json("cefr_language"),
            "default_advancement_mode": "test_gated",
            "goal_trigger_mode": "ai_readiness",
            "advancement_threshold": 85,
            "require_all_milestones": True,
            "test_pass_score": 75,
            "allow_demotion": True,
            "demote_below_score": 35,
            "propose_cooldown_turns": 0,
        },
    )

    def handler(kind, url, body):
        sys_msg = next((m["content"] for m in body.get("messages", []) if m["role"] == "system"), "")
        if "objective progression evaluator" in sys_msg:
            return _FakeResponse(
                200,
                json_data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "readiness_score": 92,
                                        "completed_milestones": a1_milestones,
                                        "decision": "ready_to_advance",
                                        "demonstrated_stage_id": "A2",
                                        "confidence": 0.9,
                                        "strengths": ["Clear present tense"],
                                        "weak_areas": [],
                                        "reasoning": "All A1 milestones demonstrated.",
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        if "expert assessment designer" in sys_msg:
            return _FakeResponse(
                200,
                json_data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "title": "Spanish Level Exam",
                                        "instructions": "Answer both items.",
                                        "questions": [
                                            {
                                                "id": "q1",
                                                "type": "single_choice",
                                                "prompt": "Pick 'estar' for location",
                                                "points": 50,
                                                "options": [{"id": "a", "label": "ser"}, {"id": "b", "label": "estar"}],
                                                "correct_option_id": "b",
                                            },
                                            {
                                                "id": "q2",
                                                "type": "true_false",
                                                "prompt": "'Hola' means hello.",
                                                "points": 50,
                                                "correct_answer": True,
                                            },
                                        ],
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        # Main conversational LLM response
        return _FakeResponse(
            200,
            json_data={"choices": [{"message": {"content": "Tutor reply"}}]},
        )

    async def _fake_client():
        return _MockHttpClient(handler)

    monkeypatch.setattr(openai_mod, "_get_shared_client", _fake_client)

    sess = "student-42"

    # Turn 1: Student chats -> post-LLM evaluator hits 92% + all milestones -> phase becomes test_ready
    r1 = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-prog", "stream": False, "messages": [{"role": "user", "content": "Hola, soy Ana y estudio español."}]},
    )
    assert r1.status_code == 200
    prog = {}
    for _ in range(15):
        prog = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()
        if prog.get("state", {}).get("phase") == "test_ready":
            break
        time.sleep(0.05)
    assert prog["state"]["phase"] == "test_ready"
    assert prog["state"]["readiness_score"] == 92

    # Turn 2: Assistant proposes exam -> post-LLM transitions test_ready -> test_proposed
    r2 = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-prog", "stream": False, "messages": [{"role": "user", "content": "¿Qué hacemos hoy?"}]},
    )
    assert r2.status_code == 200
    for _ in range(15):
        prog = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()
        if prog["state"]["phase"] == "test_proposed":
            break
        time.sleep(0.05)
    assert prog["state"]["phase"] == "test_proposed"

    # Turn 3: Student accepts -> generates exam -> phase becomes test_in_progress with sanitized active_exam
    r3 = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-prog", "stream": False, "messages": [{"role": "user", "content": "Yes, let's start the exam!"}]},
    )
    assert r3.status_code == 200
    prog = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()
    assert prog["state"]["phase"] == "test_in_progress"
    assert prog["state"]["active_exam"] is not None
    assert len(prog["state"]["active_exam"]["questions"]) == 2
    assert "answer_key" not in prog["state"]["active_exam"]["questions"][0]

    # Turn 4: Submit 100% passing structured answers -> PROMOTE A1 -> A2
    sub_pass = f"{toolbox.SUBMISSION_PREFIX} " + json.dumps({"answers": {"q1": "b", "q2": True}})
    r4 = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-prog", "stream": False, "messages": [{"role": "user", "content": sub_pass}]},
    )
    assert r4.status_code == 200
    prog = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()
    assert prog["state"]["current_stage_id"] == "A2"
    assert prog["state"]["phase"] == "active"
    assert prog["state"]["last_evaluation"]["verdict"] == "promote"
    assert prog["state"]["last_evaluation"]["score"] == 100

    # Now force-propose an A2 exam, accept, and submit 0% -> DEMOTE A2 -> A1!
    client.post("/api/v1/progression/propose-test", json={"pipeline_id": pipe["id"], "session_key": sess})
    client.put(
        "/api/v1/progression",
        params={"pipeline_id": pipe["id"], "session_key": sess},
        json={"phase": "test_proposed"},
    )
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-prog", "stream": False, "messages": [{"role": "user", "content": "Yes, ready!"}]},
    )
    sub_fail = f"{toolbox.SUBMISSION_PREFIX} " + json.dumps({"answers": {"q1": "a", "q2": False}})
    r_demote = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-prog", "stream": False, "messages": [{"role": "user", "content": sub_fail}]},
    )
    assert r_demote.status_code == 200
    prog = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()
    assert prog["state"]["current_stage_id"] == "A1"
    assert prog["state"]["last_evaluation"]["verdict"] == "demote"
    assert prog["state"]["last_evaluation"]["score"] == 0


def test_direct_ai_evaluation_sales_funnel_auto_promotes(client, monkeypatch):
    prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Sales Mock LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-sales/v1", "model": "mock-gpt", "api_key": "k"},
        },
    ).json()

    sales_ms = DOMAIN_PRESETS["sales_call"]["stages"][0]["milestones"]
    pipe = _create_progression_pipeline(
        client,
        prov["id"],
        "sales-coach",
        {
            "stages_json": default_stages_json("sales_call"),
            "default_advancement_mode": "ai_evaluation",
            "goal_trigger_mode": "ai_readiness",
            "advancement_threshold": 80,
            "require_all_milestones": True,
        },
    )

    def handler(kind, url, body):
        sys_msg = next((m["content"] for m in body.get("messages", []) if m["role"] == "system"), "")
        if "objective progression evaluator" in sys_msg:
            return _FakeResponse(
                200,
                json_data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "readiness_score": 88,
                                        "completed_milestones": sales_ms,
                                        "decision": "ready_to_advance",
                                        "demonstrated_stage_id": "qualification",
                                        "confidence": 0.9,
                                        "reasoning": "Pain point and workflow clearly identified.",
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        return _FakeResponse(200, json_data={"choices": [{"message": {"content": "Great, tell me about your budget."}}]})

    async def _fake_client():
        return _MockHttpClient(handler)

    monkeypatch.setattr(openai_mod, "_get_shared_client", _fake_client)

    r = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": "lead-1"},
        json={"model": "sales-coach", "stream": False, "messages": [{"role": "user", "content": "We manually copy CSVs every day and lose 10 hours a week."}]},
    )
    assert r.status_code == 200
    prog = {}
    for _ in range(15):
        prog = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": "lead-1"}).json()
        if prog.get("state", {}).get("current_stage_id") == "qualification":
            break
        time.sleep(0.05)
    assert prog["state"]["current_stage_id"] == "qualification"
    assert prog["state"]["phase"] == "active"


def test_welcome_placement_asked_once_accept_and_skip(client, monkeypatch):
    prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Welcome Mock LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-welcome/v1", "model": "mock-gpt", "api_key": "k"},
        },
    ).json()

    pipe = _create_progression_pipeline(
        client,
        prov["id"],
        "spanish-welcome",
        {
            "stages_json": default_stages_json("cefr_language"),
            "enable_welcome_test": True,
            "welcome_test_question_count": 3,
            "enable_step_plan": True,
            "steps_per_stage": 5,
            "default_advancement_mode": "test_gated",
        },
    )

    def handler(kind, url, body):
        sys_msg = next((m["content"] for m in body.get("messages", []) if m["role"] == "system"), "")
        if "diagnostic placement exam designer" in sys_msg:
            return _FakeResponse(
                200,
                json_data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "title": "Welcome Placement Test",
                                        "instructions": "Assess your starting level.",
                                        "questions": [
                                            {"id": "q1", "stage_id": "A1", "type": "true_false", "prompt": "Hola = hello", "points": 34, "correct_answer": True},
                                            {"id": "q2", "stage_id": "A2", "type": "true_false", "prompt": "Fui = I went", "points": 33, "correct_answer": True},
                                            {"id": "q3", "stage_id": "B1", "type": "true_false", "prompt": "Quisiera = I would like", "points": 33, "correct_answer": True},
                                        ],
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        if "curriculum and progression planner" in sys_msg:
            return _FakeResponse(
                200,
                json_data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "overview": "Tailored 5-step learning path.",
                                        "steps": [
                                            {"title": f"Tailored Step {i}", "guidance": f"Practice {i}", "criteria": f"Master {i}"}
                                            for i in range(1, 6)
                                        ],
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        return _FakeResponse(200, json_data={"choices": [{"message": {"content": "Tutor reply"}}]})

    async def _fake_client():
        return _MockHttpClient(handler)

    monkeypatch.setattr(openai_mod, "_get_shared_client", _fake_client)

    # Session A: Turn 1 offers Welcome Test once -> Accept -> Score 67% -> Placed at B1/B2 & 5-step plan generated!
    r1 = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": "welcome-accept"},
        json={"model": "spanish-welcome", "stream": False, "messages": [{"role": "user", "content": "Hi, I want to learn Spanish!"}]},
    )
    assert r1.status_code == 200
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": "welcome-accept"}).json()["state"]
    assert st["phase"] == "welcome_proposed"
    assert st["welcome_handled"] is True

    r2 = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": "welcome-accept"},
        json={"model": "spanish-welcome", "stream": False, "messages": [{"role": "user", "content": "Yes, let's take the welcome test!"}]},
    )
    assert r2.status_code == 200
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": "welcome-accept"}).json()["state"]
    assert st["phase"] == "welcome_test_in_progress"
    assert st["active_exam"]["exam_scope"] == "welcome"

    sub_welcome = f"{toolbox.SUBMISSION_PREFIX} " + json.dumps({"answers": {"q1": True, "q2": True, "q3": False}})
    r3 = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": "welcome-accept"},
        json={"model": "spanish-welcome", "stream": False, "messages": [{"role": "user", "content": sub_welcome}]},
    )
    assert r3.status_code == 200
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": "welcome-accept"}).json()["state"]
    assert st["phase"] == "active"
    assert st["current_stage_id"] != "A1"  # Placed above A1!
    assert st["last_evaluation"]["verdict"] == "placed"
    assert st["plan"] is not None
    assert len(st["plan"]["steps"]) == 5
    assert st["plan"]["from_stage_id"] == st["current_stage_id"]

    # Session B: Turn 1 offers Welcome Test -> Skip -> starts at A1 with 5-step plan, NEVER asked again
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": "welcome-skip"},
        json={"model": "spanish-welcome", "stream": False, "messages": [{"role": "user", "content": "Hello!"}]},
    )
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": "welcome-skip"},
        json={"model": "spanish-welcome", "stream": False, "messages": [{"role": "user", "content": "No, skip the test please."}]},
    )
    st_skip = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": "welcome-skip"}).json()["state"]
    assert st_skip["phase"] == "active"
    assert st_skip["welcome_handled"] is True
    assert st_skip["current_stage_id"] == "A1"
    assert len(st_skip["plan"]["steps"]) == 5

    # Next normal turn does NOT re-offer welcome test
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": "welcome-skip"},
        json={"model": "spanish-welcome", "stream": False, "messages": [{"role": "user", "content": "Hola, me llamo Carlos."}]},
    )
    st_skip2 = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": "welcome-skip"}).json()["state"]
    assert st_skip2["phase"] == "active"


def test_five_step_revisit_choice_and_dual_step_skip_modes(client, monkeypatch):
    prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Step Nav Mock LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-steps/v1", "model": "mock-gpt", "api_key": "k"},
        },
    ).json()

    pipe = _create_progression_pipeline(
        client,
        prov["id"],
        "spanish-steps",
        {
            "stages_json": default_stages_json("cefr_language"),
            "enable_welcome_test": False,
            "enable_step_plan": True,
            "steps_per_stage": 5,
            "allow_direct_step_skip": True,
            "allow_test_step_skip": True,
            "step_test_question_count": 2,
            "step_test_pass_score": 75,
        },
    )

    def handler(kind, url, body):
        sys_msg = next((m["content"] for m in body.get("messages", []) if m["role"] == "system"), "")
        if "Step Test-Out Mini-Exam" in sys_msg:
            return _FakeResponse(
                200,
                json_data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "title": "Step 2 Test-Out",
                                        "instructions": "Pass to skip Step 2.",
                                        "questions": [
                                            {"id": "q1", "type": "true_false", "prompt": "Hablar -> hablo", "points": 50, "correct_answer": True},
                                            {"id": "q2", "type": "true_false", "prompt": "Comer -> como", "points": 50, "correct_answer": True},
                                        ],
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        return _FakeResponse(200, json_data={"choices": [{"message": {"content": "Tutor step reply"}}]})

    async def _fake_client():
        return _MockHttpClient(handler)

    monkeypatch.setattr(openai_mod, "_get_shared_client", _fake_client)
    sess = "nav-user"

    # Turn 1: Initializes 5-step plan at Step 1
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-steps", "stream": False, "messages": [{"role": "user", "content": "Let's begin!"}]},
    )
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert len(st["plan"]["steps"]) == 5
    assert st["plan"]["active_step_index"] == 1

    # Skip Step 1 directly ("Just skip this step") -> moves to Step 2
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-steps", "stream": False, "messages": [{"role": "user", "content": "Just skip this step"}]},
    )
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert st["plan"]["steps"][0]["status"] == "skipped"
    assert st["plan"]["steps"][0]["ever_completed"] is True
    assert st["plan"]["active_step_index"] == 2

    # Skip Step 2 WITH TEST -> generates step-only mini-exam -> fail stays on Step 2 -> pass advances to Step 3!
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-steps", "stream": False, "messages": [{"role": "user", "content": "Skip this step with a test"}]},
    )
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert st["phase"] == "step_test_in_progress"
    assert st["active_exam"]["exam_scope"] == "step"
    assert st["active_exam"]["step_index"] == 2

    # Submit passing answers -> Step 2 marked passed_by_test & advances to Step 3!
    sub_step_pass = f"{toolbox.SUBMISSION_PREFIX} " + json.dumps({"answers": {"q1": True, "q2": True}})
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-steps", "stream": False, "messages": [{"role": "user", "content": sub_step_pass}]},
    )
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert st["phase"] == "active"
    assert st["plan"]["steps"][1]["status"] == "passed_by_test"
    assert st["plan"]["active_step_index"] == 3

    # Skip Step 3 and Step 4 so Steps 1..4 are completed and Step 5 is unfinished!
    client.post("/api/v1/progression/step-action", json={"pipeline_id": pipe["id"], "session_key": sess, "action": "skip_direct"})
    client.post("/api/v1/progression/step-action", json={"pipeline_id": pipe["id"], "session_key": sess, "action": "skip_direct"})
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert st["plan"]["active_step_index"] == 5

    # Now user jumps back to redo Step 2 ("I want to do step 2 again")
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-steps", "stream": False, "messages": [{"role": "user", "content": "I want to do step 2 again"}]},
    )
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert st["plan"]["active_step_index"] == 2
    assert st["plan"]["is_revisiting"] is True
    assert st["plan"]["resume_frontier_step_index"] == 5
    # Verify Steps 1..4 all preserved their saved completion state
    assert all(st["plan"]["steps"][i]["ever_completed"] is True for i in range(4))

    # User says "That's enough for step 2" -> asks post-revisit choice (redo following steps vs jump back to Step 5)
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-steps", "stream": False, "messages": [{"role": "user", "content": "That's enough for step 2"}]},
    )
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert st["plan"]["awaiting_post_revisit_choice"] is True
    assert st["plan"]["resume_frontier_step_index"] == 5

    # User chooses to jump back to unfinished Step 5!
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-steps", "stream": False, "messages": [{"role": "user", "content": "Come back to step 5"}]},
    )
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert st["plan"]["active_step_index"] == 5
    assert st["plan"]["is_revisiting"] is False
    assert st["plan"]["awaiting_post_revisit_choice"] is False


def test_two_stage_teaching_subphases_checking_exercises_and_achievements(client, monkeypatch):
    prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Teach Check Mock LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-teach/v1", "model": "mock-gpt", "api_key": "k"},
        },
    ).json()

    pipe = _create_progression_pipeline(
        client,
        prov["id"],
        "spanish-teach-check",
        {
            "stages_json": default_stages_json("cefr_language"),
            "enable_welcome_test": False,
            "enable_step_plan": True,
            "steps_per_stage": 4,
            "enable_teach_and_check_phases": True,
            "teaching_subphases_per_step": 2,
            "checking_style": "interactive_exercises",
            "step_test_question_count": 2,
            "step_test_pass_score": 75,
        },
    )

    eval_state = {"user_has_question": True}

    def handler(kind, url, body):
        sys_msg = next((m["content"] for m in body.get("messages", []) if m["role"] == "system"), "")
        if "curriculum and progression planner" in sys_msg:
            return _FakeResponse(
                200,
                json_data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "overview": "Structured teach-then-check Spanish path.",
                                        "steps": [
                                            {
                                                "title": "Foundational greetings & simple present sentences",
                                                "guidance": "Teach greetings and -ar verbs.",
                                                "criteria": "Uses greetings and -ar verbs.",
                                                "achievements": [
                                                    {
                                                        "title": "Core Greeting Words",
                                                        "category": "vocabulary",
                                                        "target_items": ["hola", "buenos días", "mucho gusto"],
                                                    },
                                                    {
                                                        "title": "Regular -ar Present Verbs",
                                                        "category": "grammar",
                                                        "target_items": ["hablo", "hablas", "habla"],
                                                    },
                                                ],
                                                "sub_phases": [
                                                    {"title": "Everyday Greetings", "teaching_points": "Hola, buenos días", "examples_hint": "Hola Ana"},
                                                    {"title": "Regular -ar Verbs", "teaching_points": "Hablar -> hablo/hablas", "examples_hint": "Yo hablo español"},
                                                ],
                                            },
                                            {
                                                "title": "Ser vs Estar Basics",
                                                "guidance": "Teach ser vs estar.",
                                                "criteria": "Distinguishes ser and estar.",
                                                "achievements": [{"title": "Ser vs Estar", "category": "grammar", "target_items": ["soy", "estoy"]}],
                                                "sub_phases": [
                                                    {"title": "Identity with Ser", "teaching_points": "Soy de Madrid", "examples_hint": "Soy estudiante"},
                                                    {"title": "States with Estar", "teaching_points": "Estoy cansado", "examples_hint": "Estoy aquí"},
                                                ],
                                            },
                                        ],
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        if "interactive learning exercise designer" in sys_msg:
            return _FakeResponse(
                200,
                json_data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "title": "Practice & Check — Step 1",
                                        "instructions": "Practice what we learned!",
                                        "questions": [
                                            {"id": "q1", "type": "true_false", "prompt": "'Hola' means hello", "points": 50, "correct_answer": True},
                                            {"id": "q2", "type": "true_false", "prompt": "'Yo hablo' is 1st person present", "points": 50, "correct_answer": True},
                                        ],
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        if "objective progression evaluator" in sys_msg:
            return _FakeResponse(
                200,
                json_data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "readiness_score": 25,
                                        "completed_milestones": [],
                                        "active_step_mastery": 40,
                                        "active_step_completed": False,
                                        "user_has_open_question": eval_state["user_has_question"],
                                        "subphase_ready_to_advance": not eval_state["user_has_question"],
                                        "unlocked_achievement_ids": [],
                                        "decision": "stay",
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        return _FakeResponse(200, json_data={"choices": [{"message": {"content": "Lesson reply"}}]})

    async def _fake_client():
        return _MockHttpClient(handler)

    monkeypatch.setattr(openai_mod, "_get_shared_client", _fake_client)
    sess = "learner-tc"

    # Turn 1: User asks a clarifying question during Teaching Sub-phase 1 -> stays on Sub-phase 1!
    eval_state["user_has_question"] = True
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-teach-check", "stream": False, "messages": [{"role": "user", "content": "When do I say buenos días vs buenas tardes?"}]},
    )
    time.sleep(0.1)
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    step1 = st["plan"]["steps"][0]
    assert step1["step_mode"] == "teaching"
    assert step1["active_subphase_index"] == 1
    assert len(step1["achievements"]) == 2
    assert "hola" in step1["achievements"][0]["target_items"]

    # Turn 2: User understands Sub-phase 1 -> advances to Teaching Sub-phase 2
    eval_state["user_has_question"] = False
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-teach-check", "stream": False, "messages": [{"role": "user", "content": "Got it, makes total sense!"}]},
    )
    for _ in range(15):
        st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
        if st["plan"]["steps"][0]["active_subphase_index"] == 2:
            break
        time.sleep(0.05)
    assert st["plan"]["steps"][0]["step_mode"] == "teaching"
    assert st["plan"]["steps"][0]["active_subphase_index"] == 2

    # Turn 3: User understands final Sub-phase 2 -> post-LLM transitions step_mode to 'checking'!
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-teach-check", "stream": False, "messages": [{"role": "user", "content": "Understood! Let's continue."}]},
    )
    for _ in range(15):
        st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
        if st["plan"]["steps"][0]["step_mode"] == "checking":
            break
        time.sleep(0.05)
    assert st["plan"]["steps"][0]["step_mode"] == "checking"

    # Turn 4: Entering checking turn launches interactive exercises (step_check_in_progress)
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-teach-check", "stream": False, "messages": [{"role": "user", "content": "Okay!"}]},
    )
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert st["phase"] == "step_check_in_progress"
    assert st["active_exam"]["exam_scope"] == "step_check"

    # User can switch back to teaching ("Explain this rule again") if needed!
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-teach-check", "stream": False, "messages": [{"role": "user", "content": "Explain this rule again please"}]},
    )
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert st["phase"] == "active"
    assert st["plan"]["steps"][0]["step_mode"] == "teaching"

    # User jumps back into exercises ("Start exercises") and submits passing answers -> unlocks achievements & starts Step 2 in TEACHING!
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-teach-check", "stream": False, "messages": [{"role": "user", "content": "Start exercises"}]},
    )
    sub_pass = f"{toolbox.SUBMISSION_PREFIX} " + json.dumps({"answers": {"q1": True, "q2": True}})
    client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-teach-check", "stream": False, "messages": [{"role": "user", "content": sub_pass}]},
    )
    st = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert st["phase"] == "active"
    assert st["plan"]["steps"][0]["ever_completed"] is True
    assert all(a["unlocked"] is True for a in st["plan"]["steps"][0]["achievements"])
    assert len(st["unlocked_achievements"]) == 2
    # Step 2 starts fresh in TEACHING mode at sub-phase 1!
    assert st["plan"]["active_step_index"] == 2
    assert st["plan"]["steps"][1]["step_mode"] == "teaching"
    assert st["plan"]["steps"][1]["active_subphase_index"] == 1


def test_cefr_spanish_curriculum_depth_and_stage_prefix_sanitizer():
    from app.plugins.utilities.progression import planner as prog_planner

    # 1. Dedicated Spanish Mastery preset preserves full PCIC/DELE depth & instructions
    spanish = DOMAIN_PRESETS["cefr_spanish"]
    assert spanish["steps_per_stage"] == 10
    assert spanish["is_language_learning"] is True
    assert "Instituto Cervantes" in spanish["planner_instructions"]
    assert "DELE" in spanish["exam_design_instructions"]
    by_id = {s["id"]: s for s in spanish["stages"]}
    assert list(by_id.keys()) == ["A1", "A2", "B1", "B2", "C1", "C2"]
    for lvl in ("A1", "A2", "B1", "B2"):
        assert len(by_id[lvl]["milestones"]) >= 10
        assert by_id[lvl]["test_instructions"]
    assert len(by_id["C1"]["milestones"]) >= 8
    assert len(by_id["C2"]["milestones"]) >= 6

    # 2. Generic CEFR preset has zero Spanish-specific terminology (works for English, German, French, etc.)
    generic_lang = DOMAIN_PRESETS["cefr_language"]
    assert generic_lang["is_language_learning"] is True
    serialized_generic = json.dumps(generic_lang, ensure_ascii=False).lower()
    assert "ser vs estar" not in serialized_generic
    assert "cervantes" not in serialized_generic
    assert "dele" not in serialized_generic

    # 3. Non-language presets (Physics/STEM, Text RPG, Relationship) stay completely free of language-tutor rules
    for preset_id in ("stem_course", "text_rpg", "virtual_partner"):
        preset = DOMAIN_PRESETS[preset_id]
        assert preset["is_language_learning"] is False
        assert preset["planner_instructions"]
        ctx = prog_eval.build_progression_context(
            stages=preset["stages"],
            current_idx=0,
            readiness_score=10,
            completed_milestones=[],
            phase="active",
            turns_in_stage=1,
            is_language_learning=preset["is_language_learning"],
            planner_instructions=preset["planner_instructions"],
        )
        assert "target-language words/phrases" not in ctx["summary_block"]
        assert "Instituto Cervantes" not in ctx["summary_block"]

    # 4. Backward compatibility: legacy saved CEFR pipelines without is_language_learning still infer True
    legacy_cefr_ctx = prog_eval.build_progression_context(
        stages=spanish["stages"],
        current_idx=0,
        readiness_score=0,
        completed_milestones=[],
        phase="active",
        turns_in_stage=0,
        explanation_language="Polish",
        is_language_learning=None,
    )
    assert "Language Support Rule (STRICT)" in legacy_cefr_ctx["summary_block"]

    # 5. Deterministic 10-step A1 plan maps cleanly across all 10 PCIC/DELE A1 units
    plan = prog_planner.build_deterministic_fallback_plan(
        current_stage=by_id["A1"],
        next_stage=by_id["A2"],
        steps_count=10,
        enable_teach_and_check=True,
        subphases_count=3,
    )
    assert len(plan["steps"]) == 10
    assert all(len(st["sub_phases"]) == 3 for st in plan["steps"])

    # 6. Defensive step title cleaner strips CEFR and arbitrary custom stage prefixes
    assert prog_planner._clean_step_title("A2 — Elementarny: Czasowniki regularne", "Step 2") == "Czasowniki regularne"
    assert prog_planner._clean_step_title("A1: Powitania", "Step 1") == "Powitania"
    assert prog_planner._clean_step_title("prologue: The Mysterious Letter", "Step 1", stage_ids=["prologue"]) == "The Mysterious Letter"
    assert prog_planner._clean_step_title("Ser vs estar vs hay", "Step 6") == "Ser vs estar vs hay"


def test_welcome_placement_test_still_offered_after_user_settings_onboarding(client, monkeypatch):
    """When User Settings onboarding takes Turn 1 (e.g. asking native language), Turn 2 MUST still offer the Welcome Placement Test."""
    from app.plugins.utilities.user_settings.plugin import DEFAULT_FIELDS_JSON as US_FIELDS

    prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Onboard Welcome Mock LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-onboard/v1", "model": "mock-gpt", "api_key": "k"},
        },
    ).json()

    dag = {
        "nodes": [
            {"id": "n_in", "type": "custom_node", "position": {"x": 0, "y": 0}, "data": {"plugin_type": "openai_api_ingress", "placement": "edge_ingress", "model_slug": "onboard-welcome", "history_mode": "auto"}},
            {"id": "n_us", "type": "custom_node", "position": {"x": 150, "y": 0}, "data": {"plugin_type": "user_settings", "placement": "middle", "fields_json": US_FIELDS}},
            {
                "id": "n_prog",
                "type": "custom_node",
                "position": {"x": 300, "y": 0},
                "data": {
                    "plugin_type": "progression_tracker",
                    "placement": "middle",
                    "evaluator_provider_id": prov["id"],
                    "stages_json": default_stages_json("cefr_spanish"),
                    "enable_welcome_test": True,
                    "welcome_test_question_count": 6,
                    "enable_step_plan": True,
                    "steps_per_stage": 10,
                },
            },
            {"id": "n_llm", "type": "custom_node", "position": {"x": 450, "y": 0}, "data": {"plugin_type": "universal_llm", "placement": "middle", "provider_instance_id": prov["id"], "streaming": False}},
            {"id": "n_out", "type": "custom_node", "position": {"x": 600, "y": 0}, "data": {"plugin_type": "openai_api_egress", "placement": "edge_egress"}},
        ],
        "edges": [
            {"id": "e1", "source": "n_in", "sourceHandle": "text_output", "target": "n_us", "targetHandle": "read_input"},
            {"id": "e2", "source": "n_us", "sourceHandle": "read_output", "target": "n_prog", "targetHandle": "read_input"},
            {"id": "e3", "source": "n_prog", "sourceHandle": "read_output", "target": "n_llm", "targetHandle": "text_input"},
            {"id": "e4", "source": "n_llm", "sourceHandle": "text_output", "target": "n_out", "targetHandle": "text_input"},
            {"id": "e5", "source": "n_llm", "sourceHandle": "text_output", "target": "n_prog", "targetHandle": "update_input"},
        ],
    }
    pipe = client.post("/api/v1/pipelines", json={"name": "Onboard Welcome", "dag_json": dag}).json()
    client.put(f"/api/v1/pipelines/{pipe['id']}", json={"is_enabled": True})

    def handler(kind, url, body):
        return _FakeResponse(200, json_data={"choices": [{"message": {"content": "Reply"}}]})

    async def _fake_client():
        return _MockHttpClient(handler)

    monkeypatch.setattr(openai_mod, "_get_shared_client", _fake_client)
    sess = "onboard-then-welcome"

    # Turn 1: User just says "Cześć!" -> user_settings asks for native language; progression MUST defer (no plan, no turn count, welcome_handled=False)
    r1 = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "onboard-welcome", "stream": False, "messages": [{"role": "user", "content": "Cześć!"}]},
    )
    assert r1.status_code == 200
    st1 = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert st1["phase"] == "active"
    assert st1["welcome_handled"] is False
    assert st1["plan"] is None
    assert st1["total_turns"] == 0

    # Turn 2: User replies "Po polsku" -> onboarding completes -> Welcome Placement Test MUST now be offered!
    r2 = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "onboard-welcome", "stream": False, "messages": [{"role": "user", "content": "Po polsku"}]},
    )
    assert r2.status_code == 200
    st2 = client.get("/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}).json()["state"]
    assert st2["phase"] == "welcome_proposed"
    assert st2["welcome_handled"] is True
    assert st2["plan"] is None


def test_proposal_reply_fast_path_polish_spanish_english(monkeypatch):
    """Common PL/ES/EN accept & decline replies must resolve locally in <1ms without calling an LLM."""
    import asyncio

    import app.plugins.utilities.progression.evaluator as eval_mod

    llm_called = []

    async def _fail_if_called(**kwargs):
        llm_called.append(kwargs)
        return '{"intent": "other"}'

    monkeypatch.setattr(eval_mod, "call_llm_batch", _fail_if_called)

    async def _run():
        assert await eval_mod.classify_test_proposal_reply(user_text="Zacznij od A1", provider_id="p1", failover_provider_id=None) == "decline"
        assert await eval_mod.classify_test_proposal_reply(user_text="Pomiń test", provider_id="p1", failover_provider_id=None) == "decline"
        assert await eval_mod.classify_test_proposal_reply(user_text="Start at A1", provider_id="p1", failover_provider_id=None) == "decline"
        assert await eval_mod.classify_test_proposal_reply(user_text="Omitir", provider_id="p1", failover_provider_id=None) == "decline"
        assert await eval_mod.classify_test_proposal_reply(user_text="Zróbmy test", provider_id="p1", failover_provider_id=None) == "accept"
        assert await eval_mod.classify_test_proposal_reply(user_text="Chcę zrobić test", provider_id="p1", failover_provider_id=None) == "accept"

    asyncio.run(_run())
    assert llm_called == []


def test_dual_llm_routes_fast_classifier_and_deep_planner(client, monkeypatch):
    """Progression node routes plan/exam to deep evaluator LLM and per-turn evaluation/classification to fast classifier LLM."""
    import app.plugins.providers.openai.plugin as openai_mod
    import app.plugins.utilities.progression.plugin as prog_mod

    manifest = prog_mod.ProgressionPlugin.get_manifest()
    props = manifest.provided_nodes[0].config_schema["properties"]
    assert "classifier_provider_id" in props
    assert props["classifier_provider_id"]["target_capability"] == "llm"
    assert "classifier_provider_id" not in manifest.provided_nodes[0].config_schema["required"]

    deep_prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Deep LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-deep/v1", "model": "deep-120b", "api_key": "k"},
        },
    ).json()
    fast_prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Fast LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-fast/v1", "model": "fast-35b", "api_key": "k"},
        },
    ).json()

    recorded_calls = []

    async def _fake_plan(**kwargs):
        recorded_calls.append(("plan", kwargs["provider_id"], kwargs.get("failover_provider_id")))
        return {
            "plan_id": "p_dual",
            "from_stage_id": "A1",
            "from_stage_label": "A1",
            "to_stage_id": "A2",
            "to_stage_label": "A2",
            "overview": "Test plan",
            "enable_teach_and_check": False,
            "active_step_index": 1,
            "is_revisiting": False,
            "sequential_redo_mode": False,
            "awaiting_post_revisit_choice": False,
            "steps": [{"index": 1, "id": "s1", "title": "Greetings", "guidance": "Teach hola", "criteria": "Say hola", "status": "in_progress", "ever_completed": False, "mastery_score": 0}],
        }

    async def _fake_eval(**kwargs):
        recorded_calls.append(("eval", kwargs["provider_id"], kwargs.get("failover_provider_id")))
        return {"readiness_score": 25, "completed_milestones": [], "active_step_mastery": 30, "active_step_completed": False, "decision": "stay", "reasoning": "ok"}

    monkeypatch.setattr(prog_mod, "generate_stage_plan", _fake_plan)
    monkeypatch.setattr(prog_mod, "evaluate_intermediate_progress", _fake_eval)

    _create_progression_pipeline(
        client,
        deep_prov["id"],
        "dual-llm-prog",
        {
            "classifier_provider_id": fast_prov["id"],
            "enable_welcome_test": False,
            "enable_step_plan": True,
            "evaluation_cadence_turns": 1,
        },
    )

    def handler(kind, url, body):
        return _FakeResponse(200, json_data={"choices": [{"message": {"content": "Hola!"}}]})

    async def _fake_client():
        return _MockHttpClient(handler)

    monkeypatch.setattr(openai_mod, "_get_shared_client", _fake_client)

    resp = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": "dual-llm-sess"},
        json={"model": "dual-llm-prog", "stream": False, "messages": [{"role": "user", "content": "Hello"}]},
    )
    assert resp.status_code == 200
    for _ in range(40):
        if any(c[0] == "eval" for c in recorded_calls):
            break
        time.sleep(0.05)
    assert ("plan", deep_prov["id"], None) in recorded_calls
    assert ("eval", fast_prov["id"], deep_prov["id"]) in recorded_calls


def test_active_exam_helpers_multi_stale_legacy_and_id_extraction():
    from types import SimpleNamespace

    from app.plugins.utilities.progression.plugin import (
        _row_active_tests,
        _select_phase_exam,
    )
    from app.plugins.utilities.progression.router import _client_active_exams

    stage_exam = {
        "exam_id": "stage-111111",
        "exam_scope": "stage",
        "title": "Stage Exam",
        "questions": [
            {"id": "q1", "type": "true_false", "prompt": "Stage item", "points": 10, "answer_key": True}
        ],
    }
    practice1 = {
        "exam_id": "practice-222222",
        "exam_scope": "practice",
        "title": "Practice One",
        "questions": [
            {"id": "q1", "type": "true_false", "prompt": "Practice item 1", "points": 10, "answer_key": True}
        ],
    }
    practice2 = {
        "exam_id": "practice-333333",
        "exam_scope": "practice",
        "title": "Practice Two",
        "questions": [
            {"id": "q1", "type": "true_false", "prompt": "Practice item 2", "points": 10, "answer_key": False}
        ],
    }

    # Stale legacy single-slot stage exam is hidden once the session is no longer in a gated phase.
    stale = SimpleNamespace(phase="active", active_tests_json=None, active_test_json=stage_exam)
    assert _row_active_tests(stale) == []
    assert _client_active_exams(stale) == []

    # Legacy single-slot practice quiz stays visible in the active phase and is sanitized for clients.
    legacy_practice = SimpleNamespace(phase="active", active_tests_json=None, active_test_json=practice1)
    assert len(_row_active_tests(legacy_practice)) == 1
    cleaned_legacy = _client_active_exams(legacy_practice)
    assert len(cleaned_legacy) == 1
    assert "answer_key" not in cleaned_legacy[0]["questions"][0]

    # Multiple concurrent quizzes/exams are returned; gated phase scope sorts first.
    multi = SimpleNamespace(
        phase="test_in_progress",
        active_tests_json=[practice1, practice2, stage_exam],
        active_test_json=practice1,
    )
    cleaned_multi = _client_active_exams(multi)
    assert [e["exam_id"] for e in cleaned_multi] == ["stage-111111", "practice-222222", "practice-333333"]
    assert all("answer_key" not in q for e in cleaned_multi for q in e["questions"])

    # Submission selecting a specific exam id must never grade a different scoped exam.
    assert _select_phase_exam(multi, expected_scopes={"stage"}, submitted_exam_id="practice-222222") is None
    assert _select_phase_exam(multi, expected_scopes={"stage"}, submitted_exam_id=None)["exam_id"] == "stage-111111"
    assert (
        _select_phase_exam(multi, expected_scopes={"stage"}, submitted_exam_id="stage-111111")["exam_id"]
        == "stage-111111"
    )

    # Cancel-by-id and structured submission id extraction.
    assert prog_eval.extract_cancel_exam_id("Cancel quiz practice-222222") == "practice-222222"
    assert prog_eval.extract_cancel_exam_id("cancelar el examen practice-222222") == "practice-222222"
    assert prog_eval.extract_cancel_exam_id("Cancel exam") is None
    sub = f"{toolbox.SUBMISSION_PREFIX} " + json.dumps(
        {"exam_id": "practice-222222", "answers": {"q1": True}}
    )
    assert toolbox.extract_submitted_exam_id(sub) == "practice-222222"
    assert toolbox.extract_submitted_exam_id("just a normal message") is None

    # Practice request detection does not hijack on-demand stage exam requests.
    assert prog_eval.detect_practice_quiz_request("Quiz me on greetings") is True
    assert prog_eval.detect_practice_quiz_request("Give me a practice quiz") is True
    assert prog_eval.detect_practice_quiz_request("Hola, let's practice Spanish.") is False
    assert prog_eval.detect_practice_quiz_request("I want to take the exam") is False
    assert prog_eval.detect_on_demand_test_request("I want to take the exam") is True


def test_multiple_concurrent_quizzes_cancel_by_id_and_graded_persistence(client, monkeypatch):
    prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Multi Quiz Mock LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-multiquiz/v1", "model": "mock-gpt", "api_key": "k"},
        },
    ).json()

    pipe = _create_progression_pipeline(
        client,
        prov["id"],
        "spanish-multi-quiz",
        {
            "stages_json": default_stages_json("cefr_language"),
            "enable_welcome_test": False,
            "enable_step_plan": False,
            "default_advancement_mode": "test_gated",
            "allow_on_demand_test": True,
            "test_pass_score": 75,
        },
    )

    def _quiz_questions(label: str):
        return {
            "title": f"{label} Quiz",
            "instructions": "Answer both items.",
            "questions": [
                {"id": "q1", "type": "true_false", "prompt": f"{label}: 'Hola' means hello.", "points": 50, "correct_answer": True},
                {"id": "q2", "type": "true_false", "prompt": f"{label}: 'Adiós' means goodbye.", "points": 50, "correct_answer": True},
            ],
        }

    def handler(kind, url, body):
        sys_msg = next((m["content"] for m in body.get("messages", []) if m["role"] == "system"), "")
        if "objective progression evaluator" in sys_msg:
            return _FakeResponse(
                200,
                json_data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "readiness_score": 5,
                                        "completed_milestones": [],
                                        "decision": "stay",
                                        "demonstrated_stage_id": "A1",
                                        "confidence": 0.5,
                                        "strengths": [],
                                        "weak_areas": [],
                                        "reasoning": "Still practicing.",
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        if "self-contained practice quiz" in sys_msg:
            return _FakeResponse(
                200,
                json_data={"choices": [{"message": {"content": json.dumps(_quiz_questions("Practice"))}}]},
            )
        if "expert assessment designer" in sys_msg:
            return _FakeResponse(
                200,
                json_data={"choices": [{"message": {"content": json.dumps(_quiz_questions("Stage"))}}]},
            )
        return _FakeResponse(200, json_data={"choices": [{"message": {"content": "Tutor reply"}}]})

    async def _fake_client():
        return _MockHttpClient(handler)

    monkeypatch.setattr(openai_mod, "_get_shared_client", _fake_client)
    sess = "multi-quiz-user"

    def _state():
        return client.get(
            "/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}
        ).json()["state"]

    def _say(content: str):
        r = client.post(
            "/v1/chat/completions",
            headers={"X-Session-Id": sess},
            json={"model": "spanish-multi-quiz", "stream": False, "messages": [{"role": "user", "content": content}]},
        )
        assert r.status_code == 200

    # Turn 1 initializes the progression record in the active phase.
    _say("Hola, let's practice Spanish.")
    st = _state()
    assert st["phase"] == "active"
    assert st["active_exams"] == []
    assert st["active_exam"] is None

    # Two standalone practice quizzes stack concurrently without changing the phase or stage.
    _say("Quiz me on Spanish greetings")
    st = _state()
    assert st["phase"] == "active"
    assert len(st["active_exams"]) == 1
    assert st["active_exams"][0]["exam_scope"] == "practice"
    quiz_a = st["active_exams"][0]["exam_id"]

    _say("Give me another practice quiz on Spanish verbs")
    st = _state()
    assert st["phase"] == "active"
    assert len(st["active_exams"]) == 2
    quiz_ids = {e["exam_id"] for e in st["active_exams"]}
    assert quiz_a in quiz_ids
    assert all(e["exam_scope"] == "practice" for e in st["active_exams"])
    assert {e["title"] for e in st["active_exams"]}

    # On-demand stage exam adds a gated exam while keeping practice quizzes stacked.
    _say("I want to take the exam")
    st = _state()
    assert st["phase"] == "test_in_progress"
    assert len(st["active_exams"]) == 3
    stage_exam = next(e for e in st["active_exams"] if e["exam_scope"] == "stage")
    stage_id = stage_exam["exam_id"]
    assert st["active_exam"]["exam_id"] == stage_id  # phase-matching exam is primary legacy slot

    # A practice quiz requested while the gated exam is active stacks without disturbing it.
    _say("Quiz me on ser and estar")
    st = _state()
    assert st["phase"] == "test_in_progress"
    assert len(st["active_exams"]) == 4
    practice_ids = [e["exam_id"] for e in st["active_exams"] if e["exam_scope"] == "practice"]
    assert stage_id in {e["exam_id"] for e in st["active_exams"]}
    assert len(set(practice_ids)) == 3

    # Cancel one specific practice quiz by id; gated exam and other practice quizzes stay active.
    _say(f"Cancel quiz {quiz_a}")
    st = _state()
    assert st["phase"] == "test_in_progress"
    remaining_ids = {e["exam_id"] for e in st["active_exams"]}
    assert quiz_a not in remaining_ids
    assert stage_id in remaining_ids
    assert len(st["active_exams"]) == 3

    # Grading a practice quiz during a gated exam leaves the phase and stage exam intact.
    practice_id = practice_ids[-1]
    sub_practice = f"{toolbox.SUBMISSION_PREFIX} " + json.dumps(
        {"exam_id": practice_id, "answers": {"q1": True, "q2": True}}
    )
    _say(sub_practice)
    st = _state()
    assert st["phase"] == "test_in_progress"
    assert st["current_stage_id"] == "A1"
    assert stage_id in {e["exam_id"] for e in st["active_exams"]}
    assert practice_id not in {e["exam_id"] for e in st["active_exams"]}
    assert st["last_evaluation"]["type"] == "practice_quiz"
    assert st["last_evaluation"]["verdict"] == "practice_passed"
    assert st["last_evaluation"]["exam_id"] == practice_id
    assert st["assessment_history"][-1]["type"] == "practice_quiz"

    # Submitting the stage exam by id grades it, promotes, clears it, and leaves remaining practice quiz.
    sub_stage = f"{toolbox.SUBMISSION_PREFIX} " + json.dumps(
        {"exam_id": stage_id, "answers": {"q1": True, "q2": True}}
    )
    _say(sub_stage)
    st = _state()
    assert st["phase"] == "active"
    assert st["current_stage_id"] == "A2"
    assert st["last_evaluation"]["type"] == "exam"
    assert st["last_evaluation"]["verdict"] == "promote"
    assert stage_id not in {e["exam_id"] for e in st["active_exams"]}
    assert all(e["exam_scope"] == "practice" for e in st["active_exams"])
    assert len(st["active_exams"]) == 1
    remaining_quiz = st["active_exams"][0]["exam_id"]

    # Submitting the last practice quiz with wrong answers grades practice_failed and removes it only.
    sub_fail = f"{toolbox.SUBMISSION_PREFIX} " + json.dumps(
        {"exam_id": remaining_quiz, "answers": {"q1": False, "q2": False}}
    )
    _say(sub_fail)
    st = _state()
    assert st["phase"] == "active"
    assert st["current_stage_id"] == "A2"
    assert st["active_exams"] == []
    assert st["last_evaluation"]["type"] == "practice_quiz"
    assert st["last_evaluation"]["verdict"] == "practice_failed"
    assert st["last_evaluation"]["exam_id"] == remaining_quiz


def test_stale_gated_phase_recovers_after_normal_turn(client, monkeypatch):
    prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Stale Phase Mock LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-stale/v1", "model": "mock-gpt", "api_key": "k"},
        },
    ).json()

    pipe = _create_progression_pipeline(
        client,
        prov["id"],
        "spanish-stale-phase",
        {
            "stages_json": default_stages_json("cefr_language"),
            "enable_welcome_test": False,
            "enable_step_plan": False,
            "default_advancement_mode": "test_gated",
        },
    )

    def handler(kind, url, body):
        sys_msg = next((m["content"] for m in body.get("messages", []) if m["role"] == "system"), "")
        if "objective progression evaluator" in sys_msg:
            return _FakeResponse(
                200,
                json_data={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "readiness_score": 5,
                                        "completed_milestones": [],
                                        "decision": "stay",
                                        "demonstrated_stage_id": "A1",
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        return _FakeResponse(200, json_data={"choices": [{"message": {"content": "Tutor reply"}}]})

    async def _fake_client():
        return _MockHttpClient(handler)

    monkeypatch.setattr(openai_mod, "_get_shared_client", _fake_client)
    sess = "stale-phase-user"

    # Force a gated phase with no active exam to simulate stale persisted state.
    r = client.put(
        "/api/v1/progression",
        params={"pipeline_id": pipe["id"], "session_key": sess},
        json={"phase": "test_in_progress", "readiness_score": 90},
    )
    assert r.status_code == 200
    assert r.json()["state"]["phase"] == "test_in_progress"
    assert r.json()["state"]["active_exam"] is None
    assert r.json()["state"]["active_exams"] == []

    # The next normal turn must recover the session instead of leaving it stuck in the gated phase.
    resp = client.post(
        "/v1/chat/completions",
        headers={"X-Session-Id": sess},
        json={"model": "spanish-stale-phase", "stream": False, "messages": [{"role": "user", "content": "Let's continue practicing."}]},
    )
    assert resp.status_code == 200
    st = client.get(
        "/api/v1/progression", params={"pipeline_id": pipe["id"], "session_key": sess}
    ).json()["state"]
    assert st["phase"] == "active"
    assert st["active_exam"] is None


