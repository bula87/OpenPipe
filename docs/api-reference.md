# OpenAI-Compatible API Reference

Every enabled pipeline with an **OpenAI API Input** node and an **OpenAI API Output** node is exposed as a standard OpenAI-compatible model at `/v1` — supporting text chat, multimodal voice chat (`input_audio` + `message.audio`), and standalone `/v1/audio/*` endpoints.

## Authentication

All `/v1/*` endpoints require a Bearer API key created in **OpenPipe Studio → API Keys**:

```http
Authorization: Bearer op_live_...
```

- Keys are **fail-closed** (`ALLOW_OPEN_API_WITHOUT_KEYS=false` by default).
- Keys can be restricted to a specific subset of pipelines (**Allowed Pipelines**). Unauthorized models return `403 model_not_allowed` and are hidden from `GET /v1/models`.

---

## Endpoints

### `GET /v1/models`
Lists all enabled pipelines accessible to the authenticated API key.

```bash
curl http://localhost:5173/v1/models \
  -H "Authorization: Bearer op_live_YOUR_KEY"
```

Response:
```json
{
  "object": "list",
  "data": [
    {
      "id": "spanish-teacher",
      "object": "model",
      "created": 1765400000,
      "owned_by": "openpipe",
      "description": "Spanish Tutor pipeline with CEFR progression",
      "pipeline_id": "..."
    }
  ]
}
```

### `GET /v1/models/{model_id}`
Retrieves metadata for a single exposed pipeline slug. Returns `403` if the API key is not authorized for that model, or `404` if not found/disabled.

---

### `POST /v1/chat/completions`
Executes the target pipeline and returns a standard OpenAI `chat.completion` JSON object (or Server-Sent Events stream when `"stream": true`).

#### Request Headers
| Header | Required | Description |
| :--- | :---: | :--- |
| `Authorization` | Yes | `Bearer op_live_...` |
| `Content-Type` | Yes | `application/json` |
| `X-Session-Id` | No | Stable conversation/session ID for Working Memory, Progression, and User Settings. Falls back to body `"user"` field, then `<model>:default`. |

#### Session Isolation
External sessions are automatically namespaced by the authenticated API key ID (`key_<key_prefix>:<session_id>`). Different API keys cannot read or modify each other's memory, progression, or Studio chat sessions—even if they send the same `X-Session-Id` or `"user"` value.

#### Example: Python OpenAI SDK (Text)
```python
from openai import OpenAI

client = OpenAI(
    base_url="http://localhost:5173/v1",
    api_key="op_live_YOUR_KEY",
)

resp = client.chat.completions.create(
    model="spanish-teacher",
    user="student-42",  # maintains memory, user settings & progression across turns
    messages=[{"role": "user", "content": "Hi! I'm a total beginner in Spanish."}],
    stream=False,
)
print(resp.choices[0].message.content)
```

#### Example: Voice-In → Voice-Out (DIY Alexa / Multimodal Audio)
When your pipeline includes **Speech-to-Text (`universal_stt`)** and **Text-to-Speech (`universal_tts`)** nodes (such as the **Voice Assistant** template), send OpenAI `input_audio` and receive both text and base64 audio in a single round-trip:

```python
import base64
from pathlib import Path
from openai import OpenAI

client = OpenAI(base_url="http://localhost:5173/v1", api_key="op_live_YOUR_KEY")

audio_b64 = base64.b64encode(Path("command.wav").read_bytes()).decode("ascii")
resp = client.chat.completions.create(
    model="voice-assistant",
    user="living-room-alexa",
    modalities=["text", "audio"],
    audio={"format": "mp3"},
    messages=[
        {
            "role": "user",
            "content": [
                {"type": "input_audio", "input_audio": {"data": audio_b64, "format": "wav"}}
            ],
        }
    ],
)

msg = resp.choices[0].message
print("Reply:", msg.content)
if msg.audio and msg.audio.data:
    Path("reply.mp3").write_bytes(base64.b64decode(msg.audio.data))
```

In streaming mode (`"stream": true`), OpenPipe streams LLM text deltas immediately without waiting for TTS, emits periodic SSE `: keepalive` heartbeats, and delivers the final `choices[0].delta.audio` chunk before `data: [DONE]`.

#### Multilingual TTS Language Tags & Markdown Sanitization
- When using a multilingual auto-stitch TTS provider (such as **AIVoice**), LLM prompts may wrap fragments in ISO language tags (`<es>Hola</es>`, `<pl>Cześć</pl>`, or `<lang:fr>Bonjour</lang>`).
- OpenPipe's Studio Chat UI automatically strips these tags when rendering Markdown bubbles and previews, while `universal_tts` preserves them when stripping Markdown tables (`| ... |`), pipes, emojis, and non-language HTML so spoken output stays clean and native.
- In Studio Chat, audio auto-play defaults to **OFF** (`Manual`) and can be toggled per session (`Manual` / `Auto (voice)` / `Auto (all)`) via the speaker button in the session header.

#### Example: `curl` with Streaming
```bash
curl -N http://localhost:5173/v1/chat/completions \
  -H "Authorization: Bearer op_live_YOUR_KEY" \
  -H "Content-Type: application/json" \
  -H "X-Session-Id: student-42" \
  -d '{
    "model": "spanish-teacher",
    "stream": true,
    "messages": [
      {"role": "user", "content": "Teach me basic greetings!"}
    ]
  }'
```

#### Interactive Exams & Quizzes over External API
When a pipeline includes a **Progression & Exam Tracker** node:
- In **OpenPipe Studio Web Chat**, exams render as interactive UI cards (fill-in-the-blank, multiple choice, matching pairs, ordering).
- Over the **External `/v1` API**, OpenPipe automatically formats pending exams as clean, numbered Markdown so any terminal, Discord bot, mobile app, or OpenAI-compatible UI can display and answer them conversationally.

---

### Standalone Audio Endpoints (Home Assistant / Open WebUI)

OpenPipe also exposes standard OpenAI Audio API endpoints that route into any enabled OpenPipe pipeline by `model` slug — giving Home Assistant, Open WebUI, or other audio clients a single URL with OpenPipe API keys, rate limits, failover, and Runs & Traces logging.

#### `POST /v1/audio/transcriptions` & `POST /v1/audio/translations`
Accepts `multipart/form-data` (`file`, `model`, optional `language`, `prompt`, `response_format`: `json` | `text` | `verbose_json`). Use with a pipeline containing a **Speech-to-Text (STT)** node (e.g. the **STT Gateway** template):

```bash
curl -X POST http://localhost:5173/v1/audio/transcriptions \
  -H "Authorization: Bearer op_live_YOUR_KEY" \
  -F "model=stt-gateway" \
  -F "language=pl" \
  -F "file=@command.wav"
```

#### `POST /v1/audio/speech`
Accepts JSON (`model`, `input`, optional `voice`, `response_format`, `speed`, `language`, `instructions`) and returns raw audio bytes (`audio/mpeg`, `audio/wav`, etc.). Use with a pipeline containing a **Text-to-Speech (TTS)** node (e.g. the **TTS Gateway** template):

```bash
curl -X POST http://localhost:5173/v1/audio/speech \
  -H "Authorization: Bearer op_live_YOUR_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"tts-gateway","input":"Dzień dobry!","response_format":"mp3"}' \
  --output reply.mp3
```

---

## Response Headers & Limits

| Header / Limit | Default | Description |
| :--- | :--- | :--- |
| `X-OpenPipe-Run-Id` | UUID | Execution trace ID (inspectable in **Runs & Traces**). |
| Rate limit (`/v1/chat/completions`, `/v1/audio/*`) | 60 req/min per key | Returns `429 Too Many Requests` with `Retry-After`. |
| Rate limit (`/v1/models`) | 120 req/min per key | Returns `429 Too Many Requests` with `Retry-After`. |
| Max JSON request body size | 15 MB | Returns `413 Payload Too Large` (sized for base64 `input_audio`). |
| Max multipart upload size | 25 MB | Returns `413 Payload Too Large` (documents & `/v1/audio/transcriptions`). |
| Max messages per request | 200 | Returns `400 Invalid Request`. |
