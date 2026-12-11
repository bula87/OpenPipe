"""Unit & integration tests for User Settings & Organic Onboarding + dynamic language propagation."""
from __future__ import annotations

import asyncio

from app.core.llm_context import read_llm_context
from app.core.protocol import PipelineMessage
from app.plugins.utilities.persona.plugin import PersonaPlugin
from app.plugins.utilities.progression.plugin import ProgressionPlugin
from app.plugins.utilities.progression.presets import default_stages_json
from app.plugins.utilities.user_settings.plugin import (
    DEFAULT_FIELDS_JSON,
    UserSettingsPlugin,
    language_name_to_code,
)


def test_language_name_to_code():
    assert language_name_to_code("Polish") == "pl"
    assert language_name_to_code("po polsku") == "pl"
    assert language_name_to_code("English") == "en"
    assert language_name_to_code("German") == "de"


def test_organic_onboarding_persona_and_progression_hold(client):
    us_plugin = UserSettingsPlugin()
    persona_plugin = PersonaPlugin()
    prog_plugin = ProgressionPlugin()

    pipe_id = "pipe-us-test-1"
    sess_id = "sess-us-test-1"
    us_cfg = {"pipeline_id": pipe_id, "fields_json": DEFAULT_FIELDS_JSON}
    persona_cfg = {
        "character_definition": (
            "Explain in {{ user_settings.native_language | default('English') }}."
            "{% if user_settings.ignore_accents %} Ignore accents.{% endif %}"
        )
    }
    prog_cfg = {
        "pipeline_id": pipe_id,
        "stages_json": default_stages_json("cefr_language"),
        "enable_welcome_test": True,
        "enable_step_plan": True,
    }

    async def _run():
        # Turn 1: User says only "Hi!" (no language yet) -> onboarding_pending=True, Welcome Test deferred!
        m1 = PipelineMessage(session_id=sess_id, source_node_id="in", data="Hi!", context={"pipeline_id": pipe_id, "session_id": sess_id})
        r1 = await us_plugin.execute_node("user_settings", us_cfg, "read_input", m1)
        out1 = r1["read_output"]
        us_ctx1 = read_llm_context(out1)["user_settings"]
        assert us_ctx1["onboarding_pending"] is True
        assert "native_language" in us_ctx1["missing_required"]
        assert "ORGANIC USER SETTINGS ONBOARDING" in us_ctx1["directive"]

        # Progression holds Welcome Test while onboarding_pending=True
        p1 = await prog_plugin.execute_node("progression_tracker", prog_cfg, "read_input", out1)
        prog_ctx1 = read_llm_context(p1["read_output"])["progression"]
        assert prog_ctx1["phase"] == "active"
        assert "WELCOME PLACEMENT OFFER" not in prog_ctx1["turn_directive"]

        # Turn 2: User replies in Polish -> extracted pre-LLM on SAME turn!
        m2 = PipelineMessage(
            session_id=sess_id,
            source_node_id="in",
            data="Cześć! Chcę się uczyć hiszpańskiego po polsku.",
            context={"pipeline_id": pipe_id, "session_id": sess_id},
        )
        r2 = await us_plugin.execute_node("user_settings", us_cfg, "read_input", m2)
        out2 = r2["read_output"]
        us_ctx2 = read_llm_context(out2)["user_settings"]
        assert us_ctx2["onboarding_pending"] is False
        assert us_ctx2["native_language"] == "Polish"
        assert us_ctx2["native_language_code"] == "pl"

        # Downstream Persona dynamically renders Polish + Ignore accents!
        per2 = await persona_plugin.execute_node("persona", persona_cfg, "text_input", out2)
        per_ctx2 = read_llm_context(per2)["persona"]
        assert per_ctx2["character_definition"] == "Explain in Polish. Ignore accents."

        # Downstream Progression NOW proposes Welcome Test with Polish language rule!
        p2 = await prog_plugin.execute_node("progression_tracker", prog_cfg, "read_input", out2)
        prog_ctx2 = read_llm_context(p2["read_output"])["progression"]
        assert prog_ctx2["phase"] == "welcome_proposed"
        assert "in clear Polish" in prog_ctx2["summary_block"]
        assert "in Polish" in prog_ctx2["summary_block"]

    asyncio.run(_run())


def test_user_settings_rest_api_and_session_clear(client):
    # Create a pipeline from the spanish_teacher template (which includes user_settings)
    cr = client.post("/api/v1/pipelines/from-template", json={"template_id": "spanish_teacher"})
    assert cr.status_code == 201
    pipe_id = cr.json()["id"]

    # Create a chat session
    s_resp = client.post(
        "/api/v1/chat-sessions",
        json={"model_slug": "spanish-teacher", "pipeline_id": pipe_id, "title": "Polish Test"},
    )
    assert s_resp.status_code == 201
    sid = s_resp.json()["id"]

    # GET initial user settings -> enabled=True, native_language=""
    g1 = client.get("/api/v1/user-settings", params={"pipeline_id": pipe_id, "session_key": sid})
    assert g1.status_code == 200
    assert g1.json()["enabled"] is True
    assert g1.json()["onboarding_complete"] is False
    assert g1.json()["settings"]["native_language"] == ""

    # PUT Polish -> onboarding_complete=True
    p1 = client.put(
        "/api/v1/user-settings",
        params={"pipeline_id": pipe_id, "session_key": sid},
        json={"settings": {"native_language": "Polish", "ignore_accents": True}},
    )
    assert p1.status_code == 200
    assert p1.json()["onboarding_complete"] is True
    assert p1.json()["settings"]["native_language"] == "Polish"

    # Clearing chat session also clears user_settings
    clr = client.post(f"/api/v1/chat-sessions/{sid}/clear")
    assert clr.status_code == 200
    g2 = client.get("/api/v1/user-settings", params={"pipeline_id": pipe_id, "session_key": sid})
    assert g2.json()["settings"]["native_language"] == ""
    assert g2.json()["onboarding_complete"] is False

    # Clean up
    client.delete(f"/api/v1/chat-sessions/{sid}")
    client.delete(f"/api/v1/pipelines/{pipe_id}")
