# Architecture Overview

OpenPipe separates **Visual Pipeline Authoring (Studio)** from the **OpenAI-Compatible Runtime Gateway (`/v1/*`)**, powered by a port-aware DAG execution engine and a drop-in plugin registry.

## High-Level Topology

```mermaid
flowchart LR
    Ext["External Apps / SDKs / CLI<br/>(OpenAI SDK, curl, Open WebUI)"]
    Admin["Admin Browser<br/>(Desktop & Mobile)"]

    subgraph Docker["Docker Compose Stack"]
        Nginx["Nginx Reverse Proxy<br/>:5173 (TLS terminated upstream)<br/>CSP + Security Headers + Rate Limits"]

        subgraph Backend["FastAPI Backend (internal :8000)"]
            GW["OpenAI Gateway (/v1/*)<br/>Bearer API Key + Model Scope + Session Isolation"]
            Studio["Studio API (/api/v1/*)<br/>Admin Cookie / Token Auth"]
            Engine["Port-Aware DAG Pipeline Engine<br/>Streaming Tee + Fan-In Join + Failover"]
            Plugins["Plugin Registry<br/>Providers, Memory, RAG, Progression, Guardrails"]
        end

        DB[("SQLite / PostgreSQL<br/>Encrypted Provider Keys<br/>Sessions, KBs, Progression")]
    end

    LLM["Upstream LLM / Embedding APIs<br/>(OpenAI, Gemini, Anthropic-compat, Ollama, NIM)"]

    Ext -->|"POST /v1/chat/completions<br/>GET /v1/models"| Nginx
    Admin -->|"Studio UI & /api/v1/*"| Nginx
    Nginx -->|"/v1/*"| GW
    Nginx -->|"/api/*"| Studio
    GW --> Engine
    Studio --> DB
    Studio --> Engine
    Engine --> Plugins
    Plugins --> DB
    Plugins -->|"SSRF-validated HTTPS"| LLM
```

## Core Subsystems

### 1. Port-Aware DAG Execution Engine (`backend/app/engine/executor.py`)
- **Dual-Port Cycles**: Tracks visited edges by `(node_id, input_port_id)`, allowing stateful nodes like **Working Memory**, **Session State**, and **Progression Engine** to sit both *before* (context injection) and *after* (post-response update) an LLM node.
- **Stream-Aware Tee**: When an LLM node emits an async token generator, streaming consumers (like **OpenAI API Output**) receive live tokens with zero buffering while parallel batch sinks (Working Memory updater, Session State updater, LTM Extractor, Progression evaluator) consume the completed response concurrently.
- **Fan-In Joins**: **Context Merger** waits for all upstream branches keyed by edge ID before forwarding merged `llm_context`.
- **Primary + Failover**: `universal_llm` and `universal_embedding` nodes automatically fall back to a secondary configured provider on timeout or HTTP error.

### 2. Sandboxed LLM Context & Prompt Assembly (`backend/app/core/llm_prompt.py`)
Nodes contribute structured data into `message.context["llm_context"]`, which is rendered inside Jinja2's `SandboxedEnvironment`:
- `{{ persona.* }}` — Role, tone, and behavioral rules from **Persona**.
- `{{ memory.* }}` — Short-term conversation history (**Working Memory**) and long-term facts (**Long-Term Memory**).
- `{{ rag.* }}` — Retrieved document chunks (**RAG Retriever**).
- `{{ state.* }}` — Key-value session variables (**Session State**).
- `{{ user_settings.* }}` — Organic user profile preferences (**User Settings**, e.g. native language, learning goals).
- `{{ progression.* }}` — Current stage, learning plan step, phase (`teach` / `practice` / `exam`), and active exam directives (**Progression Engine**).
- `{{ custom.* }}` — Output from **External API Caller** or **Prompt Builder**.

### 3. Plugin Auto-Discovery (`backend/app/core/registry.py`)
At startup, `PluginRegistry.discover_plugins()` walks `backend/app/plugins/`:
- Registers every `BasePlugin` subclass and builds the node/plugin manifest catalog served to the React Flow DAG editor.
- Auto-mounts plugin FastAPI routers (automatically wrapping all non-`/v1` routers with `Depends(require_admin_auth)`).
- Auto-registers SQLAlchemy tables onto `Base.metadata`.

### 4. Storage Layer (`backend/app/database.py`)
- **Default**: Embedded SQLite (`sqlite:////app/data/openpipe.db`) with `aiosqlite` — zero external services required.
- **Optional**: PostgreSQL 16 via `DATABASE_URL=postgresql://...` (`docker compose --profile postgres up -d`).
