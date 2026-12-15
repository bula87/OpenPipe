# OpenPipe

**Visual LLM Pipeline Studio & OpenAI-Compatible API Gateway**

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-F7945E.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688.svg)](https://fastapi.tiangolo.com/)
[![React 18 + Vite](https://img.shields.io/badge/React-18%20%2B%20Vite-61DAFB.svg)](https://react.dev/)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED.svg)](docker-compose.yml)

OpenPipe lets you visually build stateful, multi-step LLM pipelines—complete with **RAG**, **Short & Long-Term Memory**, **Adaptive Progression & Interactive Exams**, **User Settings**, **Guardrails**, and **Provider Failover**—and expose every pipeline as a drop-in **OpenAI-compatible model** (`/v1/models`, `/v1/chat/completions`).

Connect any OpenAI SDK, CLI tool, Open WebUI, mobile client, or use OpenPipe's built-in desktop & mobile **Studio Chat** with persistent cross-device sessions.

---

## Key Features

- **Visual DAG Pipeline Studio** — Drag-and-drop React Flow editor with typed port validation, live Jinja2 context variable chips (`{{ persona.* }}`, `{{ memory.* }}`, `{{ rag.* }}`, `{{ progression.* }}`, `{{ user_settings.* }}`), and execution trace inspection (**Runs & Traces**).
- **Drop-In OpenAI-Compatible Gateway (`/v1/*`)** — Every enabled pipeline is exposed as a model slug on `/v1/models`, `/v1/chat/completions` (streaming SSE & non-streaming, including multimodal `input_audio` + synthesized `audio`), and standalone `/v1/audio/transcriptions`, `/v1/audio/translations`, and `/v1/audio/speech` with per-key **Allowed Pipelines** scoping and automatic **API-key session isolation**.
- **Voice & Multilingual Audio Chat (AIVoice / OpenAI Audio)** — Wire **Speech-to-Text (`universal_stt`)** and **Text-to-Speech (`universal_tts`)** into any pipeline with non-blocking streaming, automatic Markdown/table/emoji stripping for clean speech, invisible `<es>`/`<pl>`/`<lang:xx>` multilingual TTS tag rendering, voice recording & replay, on-demand **Listen** playback, and a per-session audio auto-play toggle (OFF by default).
- **Provider Management with Auto-Discovery & Failover** — Connect OpenAI, Gemini, DeepSeek, Groq, NVIDIA NIM, vLLM, or Ollama; fetch available models directly from any provider's `/models` endpoint; configure **Primary + Failover** providers per node.
- **Stateful Memory & RAG** — Sliding-window **Working Memory**, vector/keyword **Long-Term Memory (LTM)** fact extraction, **Session State**, and built-in **Knowledge Bases** (`.pdf`, `.md`, `.txt`, `.docx`, `.csv`, `.json`).
- **Generic Progression Engine & Interactive Exam Toolbox** — Build structured multi-stage journeys (language tutoring `A1→C2`, consultative sales, technical support triage) featuring:
  - Optional **Welcome Placement Test**
  - AI-generated multi-step learning plans with **Teach → Practice → Exam** phases
  - Interactive exam formats (fill-in-the-blank, single/multi-choice, matching pairs, ordering, free response) in Studio Chat—and automatic Markdown formatting for external `/v1` API clients
  - Step navigation, redo, skip, and test-out
- **Dynamic User Settings** — Organic onboarding node (`user_settings`) that detects or asks for user preferences (e.g. native language for explanations) and injects them dynamically across prompts, guardrails, and exams.
- **Desktop & Mobile-Friendly Studio** — Responsive warm-editorial UI with persistent saved chat sessions, collapsible desktop sidebar, mobile immersive chat with edge-swipe menus, and live progression gauges.
- **Security Hardened for Internet Deployment** — Admin authentication for all Studio APIs (`/api/v1/*`), fail-closed Bearer API keys for `/v1/*`, Fernet encryption at rest for upstream provider keys, SSRF protection, rate limiting, and Nginx CSP/security headers.

---

## Quick Start (Docker Compose)

**Option 1 — Pull pre-built images (fastest, no build required):**
```bash
curl -O https://raw.githubusercontent.com/bula87/OpenPipe/main/docker-compose.ghcr.yml
curl -O https://raw.githubusercontent.com/bula87/OpenPipe/main/.env.example
cp .env.example .env
docker compose -f docker-compose.ghcr.yml up -d
```

**Option 2 — Build from source:**
```bash
git clone https://github.com/bula87/OpenPipe.git
cd OpenPipe
cp .env.example .env
docker compose up -d --build
```

Open **[http://localhost:5173](http://localhost:5173)** in your browser:
1. Get the one-time **setup code** (`docker compose logs backend | grep "SETUP CODE"`) and create your **Admin Password** (min. 10 characters) on the first-run screen — or pre-configure `OPENPIPE_ADMIN_PASSWORD` in `.env`.
2. Add an LLM provider under **Providers** (click **Select Model** to auto-fetch models from the provider's `/models` endpoint, or type a model name manually).
3. Create a pipeline from **Pipelines → New from Template** (e.g. **Spanish Teacher**, **Electronics Store Sales Assistant**, or **Technical Support Triage**) or build your own from scratch.
4. Chat directly in **Chat**, or generate a scoped key under **API Keys** to query your pipeline from any OpenAI-compatible tool!

---

## Using the OpenAI-Compatible API

Once you create an API key in **Studio → API Keys**, point any OpenAI client at `/v1`:

### Python (`openai` SDK)
```python
from openai import OpenAI

client = OpenAI(
    base_url="http://localhost:5173/v1",
    api_key="op_live_YOUR_KEY",
)

# List pipelines allowed for this API key
models = client.models.list()
print([m.id for m in models.data])

# Chat with a pipeline (use `user` or `X-Session-Id` to persist memory & progression)
response = client.chat.completions.create(
    model="spanish-teacher",
    user="student-1",
    messages=[{"role": "user", "content": "Hi! I want to learn Spanish from scratch."}],
)
print(response.choices[0].message.content)
```

### `curl`
```bash
curl http://localhost:5173/v1/chat/completions \
  -H "Authorization: Bearer op_live_YOUR_KEY" \
  -H "Content-Type: application/json" \
  -H "X-Session-Id: student-1" \
  -d '{
    "model": "spanish-teacher",
    "messages": [{"role": "user", "content": "Hola! Teach me basic greetings."}]
  }'
```

---

## Built-In Pipeline Templates

| Template | Default Slug | Highlights |
| :--- | :--- | :--- |
| **Spanish Teacher (Audio + CEFR Full Showcase)** | `spanish-teacher` | Full voice & text tutor (`universal_stt` + Hybrid A+B **Language Guard & Voice Tagger** + `universal_tts`), CEFR `A1→C2` Progression Engine, Welcome Placement Test, dynamic native-language User Settings, Working + Long-Term Memory, Grammar RAG |
| **Voice Assistant (DIY Alexa)** | `voice-assistant` | End-to-end voice loop (`STT → Persona + Working Memory → LLM → TTS`) accepting both `input_audio` and plain text |
| **STT & TTS Gateways** | `stt-gateway`, `tts-gateway` | Standalone `/v1/audio/transcriptions`, `/v1/audio/translations`, and `/v1/audio/speech` endpoints for Home Assistant & Open WebUI |
| **Electronics Store Buying Assistant** | `electronics-advisor` | Consultative buyer journey (Discovery → Needs → Comparison → Recommendation) with Product RAG, Session State & Progression |
| **Customer Technical Support Chatbot** | `tech-support` | Guided troubleshooting workflow with Input Guardrail, RAG Knowledge Base, Safety Critic, and Progression |

---

## Production Deployment

Before exposing OpenPipe to the public internet:
1. **Configure `.env`**: Copy [.env.example](.env.example) to `.env` and set strong random values for `OPENPIPE_SECRET_KEY` and `OPENPIPE_ENCRYPTION_KEY`.
2. **Terminate HTTPS (TLS)** in front of port `5173` using Caddy, Nginx + Let's Encrypt, Traefik, or Cloudflare Tunnel.
3. **Optional PostgreSQL**: Set `DATABASE_URL=postgresql://openpipe:<password>@postgres:5432/openpipe` and `POSTGRES_PASSWORD=<password>` in `.env`, then run:
   ```bash
   docker compose --profile postgres up -d --build
   ```
4. **Local Ollama / vLLM**: By default SSRF protection blocks private/loopback URLs. If you intentionally connect to a local Ollama/vLLM server, set `OPENPIPE_ALLOW_PRIVATE_URLS=true` in `.env` and uncomment `extra_hosts` in [docker-compose.yml](docker-compose.yml).

Pre-built multi-arch Docker images (`ghcr.io/bula87/openpipe-backend:latest` and `ghcr.io/bula87/openpipe-frontend:latest`) are published automatically via GitHub Actions.

See [SECURITY.md](SECURITY.md) for the security architecture and [docs/deployment.md](docs/deployment.md) for NAS / Docker UI, Cloudflare Tunnel, TLS, and reverse-proxy setup.

---

## Local Development & Testing

```bash
# Install backend (.venv) and frontend (npm) dependencies
make install

# Run backend (http://127.0.0.1:8000, DEBUG=true) and frontend (http://127.0.0.1:5173)
make dev-backend
make dev-frontend

# Run backend pytest (51 tests) and frontend Vitest (20 tests)
make test          # or `make test-docker` to run backend tests inside Docker

# Type-check & build frontend production bundle
make lint
```

---

## Documentation

- [Architecture Overview](docs/architecture.md) — DAG execution engine, streaming tee, Jinja2 context assembly, and plugin auto-discovery
- [OpenAI API Reference](docs/api-reference.md) — Endpoints, authentication, session isolation, streaming, and rate limits
- [Plugins, Nodes & Templates](docs/plugins-and-nodes.md) — Full node catalog and guide to writing custom drop-in plugins
- [Security Policy](SECURITY.md) — Auth boundaries, encryption at rest, SSRF protection, and deployment checklist
- [Contributing Guide](CONTRIBUTING.md) — Development setup and PR guidelines

---

## License

Released under the [Apache License 2.0](LICENSE).
