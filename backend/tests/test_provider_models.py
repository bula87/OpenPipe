"""Tests for upstream provider /models discovery endpoint."""
from __future__ import annotations

import httpx

from app.routers.providers import _extract_model_ids


def test_extract_model_ids_formats():
    # OpenAI standard format
    assert _extract_model_ids({
        "object": "list",
        "data": [{"id": "gpt-4o"}, {"id": "gpt-4o-mini"}, {"id": "gpt-4o"}],
    }) == ["gpt-4o", "gpt-4o-mini"]

    # Ollama / custom models key
    assert _extract_model_ids({
        "models": [{"name": "llama3.1:8b"}, {"model": "nomic-embed-text"}],
    }) == ["llama3.1:8b", "nomic-embed-text"]

    # Plain list of strings
    assert _extract_model_ids(["z-model", "a-model"]) == ["a-model", "z-model"]

    # Null / empty / unexpected shapes
    assert _extract_model_ids(None) == []
    assert _extract_model_ids({}) == []
    assert _extract_model_ids({"data": []}) == []
    assert _extract_model_ids("unexpected") == []


def test_fetch_models_endpoint_success_and_edge_cases(client, monkeypatch):
    captured = {}

    class DummyResponse:
        def __init__(self, status_code: int, content: bytes, json_data=None):
            self.status_code = status_code
            self.content = content
            self._json = json_data

        def raise_for_status(self):
            if self.status_code >= 400:
                req = httpx.Request("GET", "https://example.com/v1/models")
                resp = httpx.Response(self.status_code, content=self.content, request=req)
                raise httpx.HTTPStatusError("err", request=req, response=resp)

        def json(self):
            if self._json is None:
                raise ValueError("not json")
            return self._json

    def make_client(response: DummyResponse):
        class DummyAsyncClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, exc_type, exc, tb):
                return False

            async def get(self, url, headers=None):
                captured["url"] = url
                captured["headers"] = headers or {}
                return response

        return DummyAsyncClient

    # 1. Invalid URL
    r = client.post("/api/v1/providers/fetch-models", json={"base_url": "not-a-url", "api_key": "sk-123"})
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert r.json()["models"] == []

    # 2. Standard OpenAI payload
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        make_client(DummyResponse(200, b"{}", {"data": [{"id": "gpt-4o-mini"}, {"id": "gpt-4o"}]})),
    )
    r = client.post(
        "/api/v1/providers/fetch-models",
        json={"base_url": "https://api.openai.com/v1/", "api_key": "sk-secret"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["models"] == ["gpt-4o", "gpt-4o-mini"]
    assert captured["url"] == "https://api.openai.com/v1/models"
    assert captured["headers"].get("Authorization") == "Bearer sk-secret"

    # 3. Null / empty body returns ok=True with empty models list
    monkeypatch.setattr(httpx, "AsyncClient", make_client(DummyResponse(200, b"", None)))
    r = client.post(
        "/api/v1/providers/fetch-models",
        json={"base_url": "https://custom.local/v1", "api_key": "sk-test"},
    )
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.json()["models"] == []

    # 4. Upstream 401 returns ok=False gracefully
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        make_client(DummyResponse(401, b'{"error":{"message":"Invalid API key"}}')),
    )
    r = client.post(
        "/api/v1/providers/fetch-models",
        json={"base_url": "https://api.openai.com/v1", "api_key": "sk-bad"},
    )
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert r.json()["models"] == []
    assert "401" in r.json()["message"]


def test_fetch_models_for_existing_provider_and_update_model(client, monkeypatch):
    # Create provider with secret api_key
    create_resp = client.post(
        "/api/v1/providers",
        json={
            "name": "Existing Provider",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {
                "base_url": "https://api.example.com/v1",
                "model": "gpt-4o-mini",
                "api_key": "sk-stored-secret",
            },
        },
    )
    assert create_resp.status_code == 201
    provider_id = create_resp.json()["id"]

    captured = {}

    class DummyResponse:
        status_code = 200
        content = b"{}"

        def raise_for_status(self):
            pass

        def json(self):
            return {"data": [{"id": "gpt-4.1"}, {"id": "gpt-4o-mini"}]}

    class DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url, headers=None):
            captured["url"] = url
            captured["headers"] = headers or {}
            return DummyResponse()

    monkeypatch.setattr(httpx, "AsyncClient", DummyAsyncClient)

    # Fetch models using stored provider credentials
    r = client.post(f"/api/v1/providers/{provider_id}/fetch-models")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.json()["models"] == ["gpt-4.1", "gpt-4o-mini"]
    assert captured["url"] == "https://api.example.com/v1/models"
    assert captured["headers"].get("Authorization") == "Bearer sk-stored-secret"

    # Update only the model name; base_url and redacted api_key remain intact
    upd = client.put(
        f"/api/v1/providers/{provider_id}",
        json={"config": {"model": "gpt-4.1"}},
    )
    assert upd.status_code == 200
    assert upd.json()["config"]["model"] == "gpt-4.1"
    assert upd.json()["config"]["base_url"] == "https://api.example.com/v1"
    assert upd.json()["config"]["api_key"] == "••••••••"

    # Clean up
    client.delete(f"/api/v1/providers/{provider_id}")

