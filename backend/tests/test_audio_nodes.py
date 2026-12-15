"""Tests for AIVoice / OpenAI-compatible STT & TTS provider plugins, multimodal chat, and /v1/audio/* gateway."""
from __future__ import annotations

import base64
import io
import json
import wave

import httpx

from app.plugins.providers.openai import plugin as llm_mod
from app.plugins.providers.openai_stt import plugin as stt_mod
from app.plugins.providers.openai_tts import plugin as tts_mod


def _make_wav() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 1600)
    return buf.getvalue()


class _FakeAudioResp:
    def __init__(
        self,
        *,
        status_code: int = 200,
        json_data: dict | None = None,
        content: bytes = b"",
        content_type: str = "application/json",
    ):
        self.status_code = status_code
        self._json = json_data or {}
        self.content = content
        self.text = content.decode("utf-8", errors="replace") if content else json.dumps(self._json)
        self.headers = {"content-type": content_type}

    def raise_for_status(self):
        if self.status_code >= 400:
            req = httpx.Request("POST", "http://mock-audio/v1/audio")
            resp = httpx.Response(self.status_code, request=req)
            raise httpx.HTTPStatusError(f"HTTP {self.status_code}", request=req, response=resp)

    def json(self):
        return self._json


class _MockAudioClient:
    def __init__(self, handler):
        self._handler = handler
        self.is_closed = False

    async def post(self, url, headers=None, json=None, data=None, files=None, timeout=None):
        return self._handler(url, json=json, data=data, files=files)


def test_audio_manifests_and_templates_discovered(client):
    m = client.get("/api/plugins/manifests").json()
    node_ids = {n["node_type_id"] for n in m["nodes"]}
    assert "universal_stt" in node_ids
    assert "universal_tts" in node_ids

    # Verify PL & ES plugin locales loaded automatically
    stt_node = next(n for n in m["nodes"] if n["node_type_id"] == "universal_stt")
    tts_node = next(n for n in m["nodes"] if n["node_type_id"] == "universal_tts")
    assert "pl" in stt_node["i18n"] and "es" in stt_node["i18n"]
    assert "pl" in tts_node["i18n"] and "es" in tts_node["i18n"]

    tpls = client.get("/api/v1/pipelines/templates").json()
    tpl_ids = {t["id"] for t in tpls}
    assert "voice_assistant" in tpl_ids
    assert "audio_stt_endpoint" in tpl_ids
    assert "audio_tts_endpoint" in tpl_ids


def test_voice_assistant_end_to_end_multimodal_and_standalone_audio_apis(client, monkeypatch):
    """Covers Option 1 (/v1/chat/completions audio-in -> STT -> LLM -> TTS -> audio-out, JSON + SSE)
    and Option 2 (standalone /v1/audio/transcriptions, /v1/audio/translations, /v1/audio/speech).
    """
    calls: list[dict] = []
    fake_mp3 = b"ID3FAKE_MP3_BYTES_FOR_ALEXA"

    def _stt_handler(url, json=None, data=None, files=None):
        calls.append({"kind": "stt", "url": url, "data": data})
        if "primary-stt" in url:
            return _FakeAudioResp(status_code=503)  # force failover to backup STT
        txt = "Turn on living room light" if url.endswith("/audio/translations") else "Włącz światło w salonie"
        return _FakeAudioResp(
            json_data={"text": txt, "language": "pl", "duration": 1.2, "segments": []},
            content_type="application/json",
        )

    def _llm_handler(url, json=None, data=None, files=None):
        calls.append({"kind": "llm", "url": url, "json": json})
        return _FakeAudioResp(
            json_data={
                "choices": [{"message": {"role": "assistant", "content": "**Gotowe!** Włączyłem światło w salonie."}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 9, "total_tokens": 21},
            }
        )

    def _tts_handler(url, json=None, data=None, files=None):
        calls.append({"kind": "tts", "url": url, "json": json})
        return _FakeAudioResp(content=fake_mp3, content_type="audio/mpeg")

    monkeypatch.setattr(stt_mod, "_shared_client", _MockAudioClient(_stt_handler))
    monkeypatch.setattr(llm_mod, "_shared_client", _MockAudioClient(_llm_handler))
    monkeypatch.setattr(tts_mod, "_shared_client", _MockAudioClient(_tts_handler))

    # Create primary STT (will 503), failover STT, LLM, and TTS providers
    stt_primary = client.post(
        "/api/v1/providers",
        json={
            "name": "Primary STT",
            "plugin_type": "stt",
            "plugin_subtype": "openai_stt_provider",
            "config": {"base_url": "http://primary-stt.local/v1", "model": "whisper/large-v3-turbo", "api_key": "k1", "retry_attempts": 0},
        },
    ).json()
    stt_backup = client.post(
        "/api/v1/providers",
        json={
            "name": "Backup STT",
            "plugin_type": "stt",
            "plugin_subtype": "openai_stt_provider",
            "config": {"base_url": "http://backup-stt.local/v1", "model": "vosk/pl-small", "api_key": "k1", "retry_attempts": 0},
        },
    ).json()
    llm_prov = client.post(
        "/api/v1/providers",
        json={
            "name": "Alexa LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-llm.local/v1", "model": "gpt-4o-mini", "api_key": "k1"},
        },
    ).json()
    tts_prov = client.post(
        "/api/v1/providers",
        json={
            "name": "AIVoice Piper PL",
            "plugin_type": "tts",
            "plugin_subtype": "openai_tts_provider",
            "config": {"base_url": "http://mock-tts.local/v1", "model": "piper/pl_PL-gosia-medium", "api_key": "k1"},
        },
    ).json()

    # Build full DIY Alexa Voice Assistant pipeline: Input -> STT -> LLM -> TTS -> Output
    alexa_dag = {
        "nodes": [
            {"id": "n_in", "type": "custom_node", "position": {"x": 0, "y": 0}, "data": {"plugin_type": "openai_api_ingress", "placement": "edge_ingress", "model_slug": "diy-alexa"}},
            {
                "id": "n_stt",
                "type": "custom_node",
                "position": {"x": 200, "y": 0},
                "data": {
                    "plugin_type": "universal_stt",
                    "placement": "middle",
                    "provider_instance_id": stt_primary["id"],
                    "failover_provider_id": stt_backup["id"],
                    "language": "pl",
                    "passthrough_text": True,
                },
            },
            {
                "id": "n_llm",
                "type": "custom_node",
                "position": {"x": 400, "y": 0},
                "data": {
                    "plugin_type": "universal_llm",
                    "placement": "middle",
                    "provider_instance_id": llm_prov["id"],
                    "streaming": False,
                },
            },
            {
                "id": "n_tts",
                "type": "custom_node",
                "position": {"x": 600, "y": 0},
                "data": {
                    "plugin_type": "universal_tts",
                    "placement": "middle",
                    "provider_instance_id": tts_prov["id"],
                    "language": "Polish",
                    "response_format": "mp3",
                    "strip_markdown": True,
                    "tts_trigger": "when_audio_input",
                },
            },
            {"id": "n_out", "type": "custom_node", "position": {"x": 800, "y": 0}, "data": {"plugin_type": "openai_api_egress", "placement": "edge_egress"}},
        ],
        "edges": [
            {"id": "e1", "source": "n_in", "sourceHandle": "text_output", "target": "n_stt", "targetHandle": "audio_input"},
            {"id": "e2", "source": "n_stt", "sourceHandle": "text_output", "target": "n_llm", "targetHandle": "text_input"},
            {"id": "e3", "source": "n_llm", "sourceHandle": "text_output", "target": "n_tts", "targetHandle": "text_input"},
            {"id": "e4", "source": "n_tts", "sourceHandle": "audio_output", "target": "n_out", "targetHandle": "text_input"},
        ],
    }
    p_res = client.post("/api/v1/pipelines", json={"name": "DIY Alexa", "dag_json": alexa_dag})
    assert p_res.status_code == 201, p_res.text
    assert client.put(f"/api/v1/pipelines/{p_res.json()['id']}", json={"is_enabled": True}).status_code == 200

    # 1. Option 1 (Non-streaming JSON): send input_audio -> STT failover -> LLM -> TTS (markdown stripped!) -> content + message.audio
    wav_b64 = base64.b64encode(_make_wav()).decode("ascii")
    r_voice = client.post(
        "/v1/chat/completions",
        json={
            "model": "diy-alexa",
            "stream": False,
            "messages": [{"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": wav_b64, "format": "wav"}}]}],
        },
    )
    assert r_voice.status_code == 200, r_voice.text
    v_body = r_voice.json()
    msg = v_body["choices"][0]["message"]
    assert "Włączyłem światło w salonie" in msg["content"]
    assert msg["audio"]["format"] == "mp3"
    assert base64.b64decode(msg["audio"]["data"]) == fake_mp3
    # Verify TTS received markdown-stripped text (no **)
    last_tts_call = [c for c in calls if c["kind"] == "tts"][-1]
    assert "**" not in last_tts_call["json"]["input"]
    assert "Gotowe!" in last_tts_call["json"]["input"]

    # 2. Option 1 (Streaming SSE): verify delta.audio is emitted
    r_sse = client.post(
        "/v1/chat/completions",
        json={
            "model": "diy-alexa",
            "stream": True,
            "messages": [{"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": wav_b64, "format": "wav"}}]}],
        },
    )
    assert r_sse.status_code == 200
    assert '"audio":' in r_sse.text
    assert "data: [DONE]" in r_sse.text

    # 3. Hybrid pass-through: plain text input skips BOTH STT and TTS (tts_trigger="when_audio_input")
    prev_stt = len([c for c in calls if c["kind"] == "stt"])
    prev_tts = len([c for c in calls if c["kind"] == "tts"])
    r_text = client.post(
        "/v1/chat/completions",
        json={"model": "diy-alexa", "stream": False, "messages": [{"role": "user", "content": "Cześć!"}]},
    )
    assert r_text.status_code == 200
    assert "audio" not in r_text.json()["choices"][0]["message"]
    assert len([c for c in calls if c["kind"] == "stt"]) == prev_stt
    assert len([c for c in calls if c["kind"] == "tts"]) == prev_tts

    # 4. Option 2 (Home Assistant standalone /v1/audio/transcriptions & /v1/audio/translations)
    stt_dag = {
        "nodes": [
            {"id": "n_in", "type": "custom_node", "position": {"x": 0, "y": 0}, "data": {"plugin_type": "openai_api_ingress", "placement": "edge_ingress", "model_slug": "ha-stt"}},
            {"id": "n_stt", "type": "custom_node", "position": {"x": 200, "y": 0}, "data": {"plugin_type": "universal_stt", "placement": "middle", "provider_instance_id": stt_backup["id"]}},
            {"id": "n_out", "type": "custom_node", "position": {"x": 400, "y": 0}, "data": {"plugin_type": "openai_api_egress", "placement": "edge_egress"}},
        ],
        "edges": [
            {"id": "e1", "source": "n_in", "sourceHandle": "text_output", "target": "n_stt", "targetHandle": "audio_input"},
            {"id": "e2", "source": "n_stt", "sourceHandle": "text_output", "target": "n_out", "targetHandle": "text_input"},
        ],
    }
    p_stt = client.post("/api/v1/pipelines", json={"name": "HA STT", "dag_json": stt_dag})
    assert p_stt.status_code == 201
    assert client.put(f"/api/v1/pipelines/{p_stt.json()['id']}", json={"is_enabled": True}).status_code == 200

    r_tr = client.post(
        "/v1/audio/transcriptions",
        data={"model": "ha-stt", "language": "pl", "response_format": "json"},
        files={"file": ("cmd.wav", _make_wav(), "audio/wav")},
    )
    assert r_tr.status_code == 200, r_tr.text
    assert r_tr.json()["text"] == "Włącz światło w salonie"

    r_tl = client.post(
        "/v1/audio/translations",
        data={"model": "ha-stt", "response_format": "text"},
        files={"file": ("cmd.wav", _make_wav(), "audio/wav")},
    )
    assert r_tl.status_code == 200, r_tl.text
    assert r_tl.text == "Turn on living room light"

    # 5. Option 2 (Home Assistant standalone /v1/audio/speech)
    tts_dag = {
        "nodes": [
            {"id": "n_in", "type": "custom_node", "position": {"x": 0, "y": 0}, "data": {"plugin_type": "openai_api_ingress", "placement": "edge_ingress", "model_slug": "ha-tts"}},
            {"id": "n_tts", "type": "custom_node", "position": {"x": 200, "y": 0}, "data": {"plugin_type": "universal_tts", "placement": "middle", "provider_instance_id": tts_prov["id"]}},
            {"id": "n_out", "type": "custom_node", "position": {"x": 400, "y": 0}, "data": {"plugin_type": "openai_api_egress", "placement": "edge_egress"}},
        ],
        "edges": [
            {"id": "e1", "source": "n_in", "sourceHandle": "text_output", "target": "n_tts", "targetHandle": "text_input"},
            {"id": "e2", "source": "n_tts", "sourceHandle": "audio_output", "target": "n_out", "targetHandle": "text_input"},
        ],
    }
    p_tts = client.post("/api/v1/pipelines", json={"name": "HA TTS", "dag_json": tts_dag})
    assert p_tts.status_code == 201
    assert client.put(f"/api/v1/pipelines/{p_tts.json()['id']}", json={"is_enabled": True}).status_code == 200

    r_sp = client.post(
        "/v1/audio/speech",
        json={"model": "ha-tts", "input": "Dzień dobry!", "response_format": "mp3"},
    )
    assert r_sp.status_code == 200, r_sp.text
    assert r_sp.headers["content-type"].startswith("audio/mpeg")
    assert r_sp.content == fake_mp3


def test_provider_clone_with_overrides_and_edit_capability(client):
    """Cloning applies chosen name/capability/model while preserving source base_url & api_key;
    editing allows changing name, capability (auto-updating subtype), and model.
    """
    src = client.post(
        "/api/v1/providers",
        json={
            "name": "AIVoice STT",
            "plugin_type": "stt",
            "plugin_subtype": "openai_stt_provider",
            "config": {"base_url": "http://aivoice.local/v1", "model": "whisper/large-v3-turbo", "api_key": "secret-123"},
        },
    ).json()

    # Clone STT provider into a TTS provider with custom name & model (base_url & api_key stay from source)
    cloned = client.post(
        f"/api/v1/providers/{src['id']}/duplicate",
        json={
            "name": "AIVoice TTS PL",
            "plugin_type": "tts",
            "config": {"model": "piper/pl_PL-gosia-medium", "base_url": "http://ignored.local/v1", "api_key": "ignored"},
        },
    )
    assert cloned.status_code == 201, cloned.text
    c_body = cloned.json()
    assert c_body["name"] == "AIVoice TTS PL"
    assert c_body["plugin_type"] == "tts"
    assert c_body["plugin_subtype"] == "openai_tts_provider"
    assert c_body["config"]["model"] == "piper/pl_PL-gosia-medium"
    assert c_body["config"]["base_url"] == "http://aivoice.local/v1"
    assert c_body["config"]["api_key"] == "••••••••"

    # Edit capability + name + model on existing provider
    updated = client.put(
        f"/api/v1/providers/{c_body['id']}",
        json={
            "name": "AIVoice Embeddings",
            "plugin_type": "embedding",
            "config": {"model": "nomic-embed-text"},
        },
    )
    assert updated.status_code == 200, updated.text
    u_body = updated.json()
    assert u_body["name"] == "AIVoice Embeddings"
    assert u_body["plugin_type"] == "embedding"
    assert u_body["plugin_subtype"] == "openai_embeddings_provider"
    assert u_body["config"]["model"] == "nomic-embed-text"
    assert u_body["config"]["base_url"] == "http://aivoice.local/v1"
    assert u_body["config"]["api_key"] == "••••••••"

