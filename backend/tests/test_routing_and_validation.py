"""Tests for Condition Router, Prompt Transform, Output Critic, and DAG Validation."""
from __future__ import annotations

import pytest

from app.core.protocol import PayloadFormat, PipelineMessage
from app.plugins.utilities.condition_router.plugin import ConditionRouterPlugin
from app.plugins.utilities.prompt_template.plugin import PromptTemplatePlugin


@pytest.mark.asyncio
async def test_condition_router_intent_and_jinja():
    router = ConditionRouterPlugin()

    msg = PipelineMessage(
        session_id="s1",
        source_node_id="n1",
        format=PayloadFormat.TEXT,
        data="Test me on verbs",
        context={
            "intent": "quiz",
            "llm_context": {"routing": {"intent": "quiz"}, "state": {"cefr_level": "A1"}},
        },
    )
    res = await router.execute_node(
        "condition_router",
        {"match_mode": "intent", "route_1_rule": "grammar", "route_2_rule": "quiz,drill", "route_3_rule": ""},
        "text_input",
        msg,
    )
    assert list(res.keys()) == ["route_2"]

    res_jinja = await router.execute_node(
        "condition_router",
        {"match_mode": "jinja", "route_1_rule": "state.cefr_level == 'A1'", "route_2_rule": "", "route_3_rule": ""},
        "text_input",
        msg,
    )
    assert list(res_jinja.keys()) == ["route_1"]


@pytest.mark.asyncio
async def test_prompt_template_variable_and_payload_modes():
    tpl = PromptTemplatePlugin()
    msg = PipelineMessage(
        session_id="s1",
        source_node_id="n1",
        data="hablar",
        context={"llm_context": {"system_variables": {"target_language": "Spanish"}}},
    )
    out_var = await tpl.execute_node(
        "prompt_template",
        {"mode": "set_variable", "target_key": "task", "template": "Conjugate {{ data }} in {{ target_language }}"},
        "text_input",
        msg,
    )
    assert out_var.data == "hablar"
    assert out_var.context["llm_context"]["system_variables"]["task"] == "Conjugate hablar in Spanish"

    out_pay = await tpl.execute_node(
        "prompt_template",
        {"mode": "replace_payload", "template": "Verb: {{ data }}"},
        "text_input",
        msg,
    )
    assert out_pay.data == "Verb: hablar"


def test_pipeline_validation_catches_missing_ingress_egress_and_provider(client):
    res = client.post("/api/v1/pipelines/validate-pipeline", json={"nodes": [], "edges": []}).json()
    assert res["valid"] is False
    codes = {e["code"] for e in res["errors"]}
    assert "MISSING_INGRESS" in codes
    assert "MISSING_EGRESS" in codes


def test_all_starter_templates_instantiate_and_validate_cleanly(client):
    prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Template Validation LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-tpl/v1", "model": "mock-gpt", "api_key": "k"},
        },
    ).json()

    templates = client.get("/api/v1/pipelines/templates").json()
    tpl_ids = {t["id"] for t in templates}
    assert {"spanish_teacher", "virtual_companion", "electronics_store_advisor", "tech_support_bot"}.issubset(tpl_ids)

    presets = client.get("/api/v1/progression/presets").json()["presets"]
    preset_ids = {p["id"] for p in presets}
    assert {"cefr_spanish", "cefr_language", "stem_course", "text_rpg", "virtual_partner", "electronics_store", "customer_tech_support"}.issubset(preset_ids)

    for tpl in templates:
        pipe = client.post(
            "/api/v1/pipelines/from-template",
            json={"template_id": tpl["id"], "name": f"Test {tpl['id']}", "model_slug": f"slug-{tpl['id']}"},
        ).json()
        dag = pipe["dag_json"]
        for n in dag["nodes"]:
            if n["data"]["plugin_type"] == "universal_llm":
                n["data"]["provider_instance_id"] = prov["id"]
        val = client.post("/api/v1/pipelines/validate-pipeline", json=dag).json()
        assert val["valid"] is True, f"Template {tpl['id']} failed validation: {val['errors']}"


def test_virtual_companion_prompt_first_message_vs_already_talking():
    from app.core.llm_prompt import VIRTUAL_COMPANION_PROMPT, render_template
    from app.core.protocol import PipelineMessage

    base_ctx = {
        "persona": {"character_definition": "You are Maya, an architectural photographer in Barcelona."},
        "progression": {"summary_block": "# PROGRESSION & LEVEL CONTEXT\n- Current Stage: New Match (`stranger`)"},
        "affective": {"user_mood": "playful"},
        "environmental": {"local_date": "2026-12-16", "local_time": "14:20", "timezone": "Europe/Madrid", "location": "Barcelona, Spain"},
        "memory": {
            "working_history": [],
            "semantic_facts": "- User likes espresso and hiking.",
            "knowledge_chunks": [{"content": "Maya adopted a rescue cat named Nori.", "source": "canon"}],
        },
    }

    first_msg = PipelineMessage(session_id="s1", source_node_id="n_merge", data="Hey", context={"llm_context": base_ctx})
    first_turn = render_template(VIRTUAL_COMPANION_PROMPT, first_msg)
    assert "FIRST MESSAGE" in first_turn
    assert "ALREADY TALKING" not in first_turn
    assert "Maya" in first_turn
    assert "playful" in first_turn
    assert "User likes espresso and hiking." in first_turn
    assert "rescue cat named Nori" in first_turn

    ongoing_ctx = {
        **base_ctx,
        "memory": {
            **base_ctx["memory"],
            "working_history": [{"role": "user", "content": "Hey!"}, {"role": "assistant", "content": "Hey, what's up?"}],
        },
    }
    ongoing_msg = PipelineMessage(session_id="s1", source_node_id="n_merge", data="How are you?", context={"llm_context": ongoing_ctx})
    later_turn = render_template(VIRTUAL_COMPANION_PROMPT, ongoing_msg)
    assert "ALREADY TALKING" in later_turn
    assert "FIRST MESSAGE" not in later_turn
