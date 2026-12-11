"""Tests for OpenAI-compatible API gateway, Bearer auth, streaming SSE, and pipeline validation."""
from __future__ import annotations

import json
import pytest
import httpx

from app.plugins.providers.openai import plugin as openai_mod


class _FakeResponse:
    def __init__(self, status_code: int = 200, json_data: dict | None = None, sse_lines: list[str] | None = None):
        self.status_code = status_code
        self._json = json_data or {}
        self._lines = sse_lines or []

    def raise_for_status(self):
        if self.status_code >= 400:
            req = httpx.Request("POST", "http://mock-llm/v1/chat/completions")
            resp = httpx.Response(self.status_code, request=req)
            raise httpx.HTTPStatusError(f"HTTP {self.status_code}", request=req, response=resp)

    def json(self):
        return self._json

    async def aiter_lines(self):
        for ln in self._lines:
            yield ln

    async def aclose(self):
        pass


class _FakeStreamCM:
    def __init__(self, resp: _FakeResponse):
        self._resp = resp

    async def __aenter__(self):
        return self._resp

    async def __aexit__(self, *args):
        return False


class _MockHttpClient:
    def __init__(self, handler):
        self._handler = handler
        self.is_closed = False

    async def post(self, url, headers=None, json=None, timeout=None):
        return self._handler("post", url, json)

    def stream(self, method, url, headers=None, json=None, timeout=None):
        return _FakeStreamCM(self._handler("stream", url, json))


def test_manifests_and_context_catalog(client):
    m = client.get("/api/plugins/manifests").json()
    node_ids = {n["node_type_id"] for n in m["nodes"]}
    assert "openai_api_ingress" in node_ids
    assert "openai_api_egress" in node_ids
    assert "universal_llm" in node_ids
    assert "condition_router" in node_ids
    assert "query_rewriter" in node_ids
    assert "session_state" in node_ids
    assert "input_guardrail" in node_ids
    assert "output_critic" in node_ids
    assert "prompt_template" in node_ids
    assert "working_memory" in node_ids
    assert "rag_retrieval" in node_ids
    # Ensure legacy chat nodes are NOT present
    assert "webchat_ingress" not in node_ids
    assert "persona_chat_ingress" not in node_ids

    cat = client.get("/api/plugins/llm-context-catalog").json()
    namespaces = {g["namespace"] for g in cat["groups"]}
    assert {"persona", "system_variables", "state", "memory", "routing", "caller", "payload"}.issubset(namespaces)


def test_openai_models_and_chat_completions_batch_and_stream(client, monkeypatch):
    # Create a mock LLM provider
    prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Mock Primary",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-llm/v1", "model": "mock-gpt", "api_key": "test-key"},
        },
    ).json()

    # Create pipeline from simple_role template and bind provider
    pipe = client.post(
        "/api/v1/pipelines/from-template",
        json={"template_id": "simple_role", "name": "Test Tutor", "model_slug": "test-tutor"},
    ).json()
    dag = pipe["dag_json"]
    for n in dag["nodes"]:
        if n["data"]["plugin_type"] == "universal_llm":
            n["data"]["provider_instance_id"] = prov["id"]
    client.put(f"/api/v1/pipelines/{pipe['id']}", json={"dag_json": dag, "is_enabled": True})

    # Verify /v1/models exposes test-tutor
    models = client.get("/v1/models").json()
    assert any(m["id"] == "test-tutor" for m in models["data"])

    def fake_handler(kind, url, body):
        if kind == "stream":
            return _FakeResponse(
                200,
                sse_lines=[
                    'data: {"choices":[{"delta":{"content":"Hola "}}]}',
                    'data: {"choices":[{"delta":{"content":"amigo!"}}]}',
                    'data: {"choices":[],"usage":{"prompt_tokens":20,"completion_tokens":4,"total_tokens":24}}',
                    "data: [DONE]",
                ],
            )
        return _FakeResponse(
            200,
            json_data={
                "choices": [{"message": {"content": "Hola amigo!"}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 4, "total_tokens": 24},
            },
        )

    async def _fake_client():
        return _MockHttpClient(fake_handler)

    monkeypatch.setattr(openai_mod, "_get_shared_client", _fake_client)

    # 1) Non-streaming request
    r_batch = client.post(
        "/v1/chat/completions",
        json={"model": "test-tutor", "stream": False, "messages": [{"role": "user", "content": "Hi"}]},
    )
    assert r_batch.status_code == 200
    body = r_batch.json()
    assert body["object"] == "chat.completion"
    assert body["model"] == "test-tutor"
    assert body["choices"][0]["message"]["content"] == "Hola amigo!"
    assert body["usage"]["total_tokens"] == 24
    run_id = r_batch.headers.get("X-OpenPipe-Run-Id")
    assert run_id

    # Verify trace endpoint recorded steps
    trace = client.get(f"/api/v1/runs/{run_id}").json()
    assert trace["model_slug"] == "test-tutor"
    assert len(trace["steps"]) >= 3

    # 2) Streaming SSE request
    r_stream = client.post(
        "/v1/chat/completions",
        json={"model": "test-tutor", "stream": True, "messages": [{"role": "user", "content": "Hi"}]},
    )
    assert r_stream.status_code == 200
    assert "text/event-stream" in r_stream.headers["content-type"]
    collected = ""
    saw_done = False
    for line in r_stream.text.splitlines():
        if line.startswith("data: "):
            val = line[6:].strip()
            if val == "[DONE]":
                saw_done = True
            else:
                obj = json.loads(val)
                choices = obj.get("choices") or []
                if choices:
                    collected += (choices[0].get("delta") or {}).get("content") or ""
    assert saw_done
    assert collected == "Hola amigo!"

    # 3) Bearer API key auth enforcement & allowed_models scoping on /v1/models
    key_res = client.post("/api/v1/api-keys", json={"name": "Test Key", "allowed_models": ["test-tutor"]}).json()
    plaintext = key_res["key_plaintext"]
    other_key_res = client.post("/api/v1/api-keys", json={"name": "Other Key", "allowed_models": ["other-model"]}).json()
    other_plaintext = other_key_res["key_plaintext"]

    assert client.get("/v1/models").status_code == 401
    assert client.get("/v1/models", headers={"Authorization": "Bearer wrong"}).status_code == 401

    allowed_resp = client.get("/v1/models", headers={"Authorization": f"Bearer {plaintext}"})
    assert allowed_resp.status_code == 200
    assert [m["id"] for m in allowed_resp.json()["data"]] == ["test-tutor"]

    restricted_resp = client.get("/v1/models", headers={"Authorization": f"Bearer {other_plaintext}"})
    assert restricted_resp.status_code == 200
    assert restricted_resp.json()["data"] == []

    # Cleanup keys so other tests can run open-access
    client.delete(f"/api/v1/api-keys/{key_res['id']}")
    client.delete(f"/api/v1/api-keys/{other_key_res['id']}")
