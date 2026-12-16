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


class _MockStreamingLlmClient:
    def __init__(self, chunks: list[str]):
        self._chunks = chunks
        self.is_closed = False

    def stream(self, method, url, headers=None, json=None, timeout=None):
        chunks = self._chunks

        class _Ctx:
            status_code = 200

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            def raise_for_status(self):
                return None

            async def aiter_lines(self):
                for ch in chunks:
                    yield f"data: {json_mod.dumps({'choices': [{'delta': {'content': ch}}]})}"
                yield "data: [DONE]"

        import json as json_mod

        return _Ctx()


def test_stream_through_tts_web_events_user_audio_transcript_and_on_demand_speak(client, monkeypatch):
    """Covers streaming LLM -> stream-through TTS, Studio web_ui events, user audio/transcript persistence,
    session auto-title update, external API isolation, and on-demand /speak caching.
    """
    tts_calls = 0
    fake_mp3 = b"ID3STREAM_TTS_BYTES"

    def _stt_handler(url, json=None, data=None, files=None):
        return _FakeAudioResp(
            json_data={"text": "Hola Sofia, quiero practicar español", "language": "es", "duration": 1.8},
            content_type="application/json",
        )

    def _tts_handler(url, json=None, data=None, files=None):
        nonlocal tts_calls
        tts_calls += 1
        return _FakeAudioResp(content=fake_mp3, content_type="audio/mpeg")

    monkeypatch.setattr(stt_mod, "_shared_client", _MockAudioClient(_stt_handler))
    monkeypatch.setattr(llm_mod, "_shared_client", _MockStreamingLlmClient(["¡Hola! ", "Claro, ", "empecemos."]))
    monkeypatch.setattr(tts_mod, "_shared_client", _MockAudioClient(_tts_handler))

    stt_p = client.post(
        "/api/v1/providers",
        json={
            "name": "STT",
            "plugin_type": "stt",
            "plugin_subtype": "openai_stt_provider",
            "config": {"base_url": "http://mock-stt.local/v1", "model": "whisper/large-v3-turbo", "api_key": "k"},
        },
    ).json()
    llm_p = client.post(
        "/api/v1/providers",
        json={
            "name": "LLM",
            "plugin_type": "llm",
            "plugin_subtype": "openai_provider",
            "config": {"base_url": "http://mock-llm.local/v1", "model": "gpt-4o-mini", "api_key": "k"},
        },
    ).json()
    tts_p = client.post(
        "/api/v1/providers",
        json={
            "name": "TTS",
            "plugin_type": "tts",
            "plugin_subtype": "openai_tts_provider",
            "config": {"base_url": "http://mock-tts.local/v1", "model": "piper/es_ES-davefx-medium", "api_key": "k"},
        },
    ).json()

    dag = {
        "nodes": [
            {"id": "n_in", "type": "custom_node", "position": {"x": 0, "y": 0}, "data": {"plugin_type": "openai_api_ingress", "placement": "edge_ingress", "model_slug": "stream-tutor"}},
            {"id": "n_stt", "type": "custom_node", "position": {"x": 200, "y": 0}, "data": {"plugin_type": "universal_stt", "placement": "middle", "provider_instance_id": stt_p["id"], "passthrough_text": True}},
            {"id": "n_llm", "type": "custom_node", "position": {"x": 400, "y": 0}, "data": {"plugin_type": "universal_llm", "placement": "middle", "provider_instance_id": llm_p["id"], "streaming": True}},
            {"id": "n_tts", "type": "custom_node", "position": {"x": 600, "y": 0}, "data": {"plugin_type": "universal_tts", "placement": "middle", "provider_instance_id": tts_p["id"], "tts_trigger": "when_audio_input", "response_format": "mp3"}},
            {"id": "n_out", "type": "custom_node", "position": {"x": 800, "y": 0}, "data": {"plugin_type": "openai_api_egress", "placement": "edge_egress"}},
        ],
        "edges": [
            {"id": "e1", "source": "n_in", "sourceHandle": "text_output", "target": "n_stt", "targetHandle": "audio_input"},
            {"id": "e2", "source": "n_stt", "sourceHandle": "text_output", "target": "n_llm", "targetHandle": "text_input"},
            {"id": "e3", "source": "n_llm", "sourceHandle": "text_output", "target": "n_tts", "targetHandle": "text_input"},
            {"id": "e4", "source": "n_tts", "sourceHandle": "audio_output", "target": "n_out", "targetHandle": "text_input"},
        ],
    }
    pl = client.post("/api/v1/pipelines", json={"name": "Stream Tutor", "dag_json": dag}).json()
    assert client.put(f"/api/v1/pipelines/{pl['id']}", json={"is_enabled": True}).status_code == 200

    # 1. Studio /models exposes has_stt & has_tts capability flags
    models = client.get("/api/v1/chat-sessions/models").json()["data"]
    m_entry = next(m for m in models if m["id"] == "stream-tutor")
    assert m_entry["has_stt"] is True
    assert m_entry["has_tts"] is True

    # 2. Studio Web UI voice turn: emits stage + user_transcript + streamed deltas + audio
    sess = client.post(
        "/api/v1/chat-sessions",
        json={"model_slug": "stream-tutor", "pipeline_id": pl["id"], "title": "New Chat"},
    ).json()
    wav_b64 = base64.b64encode(_make_wav()).decode("ascii")
    r_voice = client.post(
        "/api/v1/chat-sessions/completions",
        headers={"X-Session-Id": sess["id"]},
        json={
            "model": "stream-tutor",
            "stream": True,
            "modalities": ["text", "audio"],
            "openpipe_display_user_content": "🎤 Voice message",
            "messages": [{"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": wav_b64, "format": "wav"}}]}],
        },
    )
    assert r_voice.status_code == 200, r_voice.text
    sse_text = r_voice.text
    assert '"openpipe_event"' in sse_text
    assert '"user_transcript"' in sse_text
    assert '"Hola Sofia, quiero practicar español"' in sse_text
    assert '"synthesizing"' in sse_text
    assert '"audio":' in sse_text
    assert tts_calls == 1

    # Verify user audio + STT transcript persisted and session title auto-renamed from transcript
    detail = client.get(f"/api/v1/chat-sessions/{sess['id']}").json()
    assert detail["title"].startswith("Hola Sofia, quiero practicar español")
    u_msg = detail["messages"][0]
    assert u_msg["role"] == "user"
    assert u_msg["metadata_json"]["audio"]["data"] == wav_b64
    assert u_msg["metadata_json"]["transcript"] == "Hola Sofia, quiero practicar español"
    assert u_msg["metadata_json"]["stt_language"] == "es"
    a_msg = detail["messages"][1]
    assert a_msg["role"] == "assistant"
    assert "¡Hola! Claro, empecemos." in a_msg["content"]
    assert base64.b64decode(a_msg["metadata_json"]["audio"]["data"]) == fake_mp3

    # 3. Text turn skips TTS (when_audio_input), then on-demand /speak synthesizes & caches audio
    r_text = client.post(
        "/api/v1/chat-sessions/completions",
        headers={"X-Session-Id": sess["id"]},
        json={
            "model": "stream-tutor",
            "stream": True,
            "modalities": ["text"],
            "messages": [{"role": "user", "content": "Gracias!"}],
        },
    )
    assert r_text.status_code == 200
    assert tts_calls == 1  # untouched
    detail2 = client.get(f"/api/v1/chat-sessions/{sess['id']}").json()
    text_asst_msg = detail2["messages"][-1]
    assert not (text_asst_msg.get("metadata_json") or {}).get("audio")

    sp1 = client.post(f"/api/v1/chat-sessions/{sess['id']}/messages/{text_asst_msg['id']}/speak")
    assert sp1.status_code == 200, sp1.text
    assert sp1.json()["cached"] is False
    assert base64.b64decode(sp1.json()["audio"]["data"]) == fake_mp3
    assert tts_calls == 2

    sp2 = client.post(f"/api/v1/chat-sessions/{sess['id']}/messages/{text_asst_msg['id']}/speak")
    assert sp2.status_code == 200
    assert sp2.json()["cached"] is True
    assert tts_calls == 2  # served from cache

    # 4. Manual audio mode (modalities=["text"]) skips TTS even on a voice-input turn!
    r_manual_voice = client.post(
        "/api/v1/chat-sessions/completions",
        headers={"X-Session-Id": sess["id"]},
        json={
            "model": "stream-tutor",
            "stream": True,
            "modalities": ["text"],
            "messages": [{"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": wav_b64, "format": "wav"}}]}],
        },
    )
    assert r_manual_voice.status_code == 200
    assert tts_calls == 2  # skipped TTS in manual mode even though user sent voice!

    # 5. Audio mode (modalities=["text", "audio"]) triggers TTS even on a plain text turn!
    r_audio_text = client.post(
        "/api/v1/chat-sessions/completions",
        headers={"X-Session-Id": sess["id"]},
        json={
            "model": "stream-tutor",
            "stream": True,
            "modalities": ["text", "audio"],
            "messages": [{"role": "user", "content": "Buenos días!"}],
        },
    )
    assert r_audio_text.status_code == 200
    assert tts_calls == 3  # TTS triggered on text turn because audio modality was requested

    # 6. External /v1/chat/completions MUST NOT leak openpipe_event frames
    r_ext = client.post(
        "/v1/chat/completions",
        json={
            "model": "stream-tutor",
            "stream": True,
            "messages": [{"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": wav_b64, "format": "wav"}}]}],
        },
    )
    assert r_ext.status_code == 200
    assert "openpipe_event" not in r_ext.text
    assert '"audio":' in r_ext.text


def test_query_rewriter_fast_skips_first_turn_and_empty_kb(client, monkeypatch):
    """QueryRewriter skips calling an LLM when there is no history or no RAG/LTM chunks in DB."""
    import asyncio

    from app.core.llm_context import merge_llm_context
    from app.core.protocol import PipelineMessage
    from app.plugins.utilities.query_rewriter import plugin as qr_mod

    llm_called = False

    async def _fail_if_called(**kwargs):
        nonlocal llm_called
        llm_called = True
        return "rewritten"

    monkeypatch.setattr(qr_mod, "call_llm_batch", _fail_if_called)

    # Turn 1 (no history) -> skips LLM
    msg1 = PipelineMessage(session_id="s1", source_node_id="n_in", data="Hola Sofia")
    out1 = asyncio.run(
        qr_mod.QueryRewriterPlugin().execute_node(
            "query_rewriter", {"rewriter_provider_id": "p1"}, "text_input", msg1
        )
    )
    assert llm_called is False
    assert out1.context["retrieval_query"] == "Hola Sofia"
    assert "skipped rewrite (first turn)" in out1.context["trace_summary"]

    # Turn 2 (with history, but zero RagChunk rows in DB) -> also skips LLM
    msg2 = PipelineMessage(session_id="s1", source_node_id="n_in", data="Tell me more about it")
    msg2.context = merge_llm_context(msg2, memory={"working_history": [{"role": "user", "content": "Hola"}]})
    out2 = asyncio.run(
        qr_mod.QueryRewriterPlugin().execute_node(
            "query_rewriter", {"rewriter_provider_id": "p1"}, "text_input", msg2
        )
    )
    assert llm_called is False
    assert out2.context["retrieval_query"] == "Hola" or out2.context["retrieval_query"] == "Tell me more about it"
    assert "skipped rewrite (no KB/LTM data)" in out2.context["trace_summary"]


def test_strip_markdown_for_speech_removes_tables_emojis_and_keeps_lang_tags():
    raw = (
        "<pl>Cześć! 🙂</pl>\n\n"
        "| Hiszpański | Polski |\n"
        "|---|---|\n"
        "| <es>Hola, me llamo Wojtek.</es> | <pl>Cześć, nazywam się Wojtek.</pl> |\n"
        "| <es>¿Cómo estás?</es> | <pl>Jak się masz?</pl> |\n\n"
        "📌 **Mała regułka:** nie <em>el casa</em>, tylko <es>la casa</es>! ✍️\n"
    )
    cleaned = tts_mod.strip_markdown_for_speech(raw)
    assert "|" not in cleaned
    assert "---" not in cleaned
    assert "🙂" not in cleaned
    assert "📌" not in cleaned
    assert "<em>" not in cleaned
    assert "**" not in cleaned
    assert "<es>Hola, me llamo Wojtek.</es> — <pl>Cześć, nazywam się Wojtek.</pl>" in cleaned
    assert "<es>la casa</es>" in cleaned



