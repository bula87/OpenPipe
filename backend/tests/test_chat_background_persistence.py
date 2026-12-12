"""Tests for server-side Studio chat persistence and background completion on client disconnect."""
from __future__ import annotations

import json
import time

from app.plugins.providers.openai import plugin as openai_mod
from tests.test_openai_gateway import _FakeResponse, _MockHttpClient


def _create_provider_and_pipeline(client, slug: str = "bg-test-chat"):
    prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Mock BG LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-llm/v1", "api_key": "sk-test", "model": "mock-gpt"},
        },
    ).json()

    pipe = client.post(
        "/api/v1/pipelines/from-template",
        json={"template_id": "simple_role", "name": f"Pipe {slug}", "model_slug": slug},
    ).json()

    dag = pipe["dag_json"]
    for n in dag["nodes"]:
        if n["data"]["plugin_type"] == "universal_llm":
            n["data"]["provider_instance_id"] = prov["id"]

    client.put(f"/api/v1/pipelines/{pipe['id']}", json={"dag_json": dag, "is_enabled": True})
    return pipe


def test_studio_chat_persists_user_and_assistant_server_side_on_disconnect(client, monkeypatch):
    def fake_handler(mode, url, payload):
        if mode == "stream":
            return _FakeResponse(
                200,
                sse_lines=[
                    f"data: {json.dumps({'choices': [{'delta': {'content': 'Hola '}}]})}",
                    f"data: {json.dumps({'choices': [{'delta': {'content': 'amigo!'}}]})}",
                    "data: [DONE]",
                ],
            )
        return _FakeResponse(
            200,
            json_data={"choices": [{"message": {"content": "Hola amigo!"}}]},
        )

    async def _fake_client():
        return _MockHttpClient(fake_handler)

    monkeypatch.setattr(openai_mod, "_get_shared_client", _fake_client)
    pipe = _create_provider_and_pipeline(client, slug="bg-persist-1")

    sess = client.post(
        "/api/v1/chat-sessions",
        json={"model_slug": "bg-persist-1", "pipeline_id": pipe["id"], "title": "New Chat"},
    ).json()
    sid = sess["id"]

    # Send streaming turn via /api/v1/chat-sessions/completions WITHOUT calling /turns manually
    with client.stream(
        "POST",
        "/api/v1/chat-sessions/completions",
        headers={"X-Session-Id": sid},
        json={
            "model": "bg-persist-1",
            "stream": True,
            "messages": [{"role": "user", "content": "Hello Spanish teacher!"}],
        },
    ) as resp:
        assert resp.status_code == 200
        # Simulate mobile browser closing the connection immediately after headers arrive
        resp.close()

    # Wait briefly for detached background _run_pipeline() task to finish persisting assistant reply
    detail = None
    for _ in range(40):
        detail = client.get(f"/api/v1/chat-sessions/{sid}").json()
        if len(detail["messages"]) >= 2 and not detail.get("is_generating"):
            break
        time.sleep(0.05)

    assert detail is not None
    assert detail["title"] == "Hello Spanish teacher!"
    assert detail["message_count"] == 2
    assert detail["is_generating"] is False
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["messages"][0]["content"] == "Hello Spanish teacher!"
    assert detail["messages"][1]["content"] == "Hola amigo!"
