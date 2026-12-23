# Plugins, Nodes & Built-In Templates

OpenPipe ships with a modular library of auto-discovered **drop-in nodes** (`PluginRegistry`) and **10 ready-to-use pipeline templates** contributed by plugins.

---

## Node Catalog

### OpenAI I/O (Edge Ingress & Egress)
| Node | Type ID | Description |
| :--- | :--- | :--- |
| **OpenAI API Input** | `openai_api_ingress` | Entry point exposing the pipeline under a unique Model Slug (e.g. `spanish-teacher`, `voice-assistant`). Extracts text and `input_audio`, manages history & session IDs, and exposes `{{ caller.* }}` variables. |
| **OpenAI API Output** | `openai_api_egress` | Returns the final response as live SSE chunks (`stream=true`) or standard `chat.completion` JSON, including synthesized `audio` payloads when wired after TTS. |

### AI Models (Providers with Primary + Failover)
| Node | Type ID | Description |
| :--- | :--- | :--- |
| **LLM Processor** | `universal_llm` | Calls any OpenAI-compatible `/v1/chat/completions` provider (OpenAI, OpenRouter, DeepInfra, NVIDIA NIM, Ollama, vLLM) with automatic failover, streaming, and Jinja2 prompt templating. |
| **Text Embedder** | `universal_embedding` | Generates vector embeddings via any OpenAI-compatible `/v1/embeddings` provider with primary + failover. |
| **Speech-to-Text (STT)** | `universal_stt` | Transcribes or translates incoming audio (`input_audio` or `/v1/audio/transcriptions`) via **AIVoice** (Whisper / Vosk) or OpenAI Whisper with primary + failover. Passes plain text straight through when no audio is attached and exposes `{{ stt.transcript }}` / `{{ stt.language }}`. |
| **Text-to-Speech (TTS)** | `universal_tts` | Synthesizes natural speech via **AIVoice** (Piper / Kokoro / Qwen3 CustomVoice, Clone, Design, and Multilingual Auto-Stitch) or OpenAI TTS with primary + failover, non-blocking stream-through, automatic Markdown/table/emoji/HTML stripping (while preserving `<es>`/`<pl>`/`<lang:xx>` voice tags), and conditional trigger (`always`, `when_audio_input`, `when_audio_requested`). Preserves the text transcript alongside the audio payload. |

### Context & Personalization
| Node | Type ID | Description |
| :--- | :--- | :--- |
| **Role / Persona** | `persona` | Injects system role, tone, behavioral rules, and dynamic Jinja2 placeholders (such as `{{ user_settings.* }}`). |
| **User Settings & Onboarding** | `user_settings` | Organic onboarding & per-user preferences (e.g. preferred explanation language, learning goals) auto-detected or collected conversationally and exposed via `{{ user_settings.<key> }}`. |
| **Progression & Exam Tracker** | `progression_tracker` | Stage-based progression (e.g. CEFR `A1→C2`, sales funnel stages, troubleshooting steps) with optional Welcome Placement Test, AI-generated multi-step plans, Teach → Practice → Exam phases, interactive multi-format exams, and step skip/redo navigation. |
| **Session State** | `session_state` | Structured key-value JSON state persisted per session and updated post-response in the background. |
| **Custom Variables** | `custom_variables` | Injects static or YAML-defined key-value pairs into `{{ system_variables.* }}`. |
| **Emotion & Tone Analyzer** | `emotion_analyzer` | Detects user sentiment, frustration, or urgency and exposes guidance to downstream prompts and routers. |
| **Local Data & Clock** | `local_data` | Injects current date, time, day of week, and timezone context into `{{ local.* }}`. |

### Memory & RAG
| Node | Type ID | Description |
| :--- | :--- | :--- |
| **Working Memory** | `working_memory` | Persistent sliding-window conversation history + rolling summary per session (dual-port pre-LLM read & post-LLM write). |
| **Recall Long-Term Memory** | `ltm_retrieval` | Retrieves durable user facts saved across sessions via hybrid vector + keyword search. |
| **Store Long-Term Memory** | `ltm_extractor` | Post-turn background extractor that identifies and stores durable facts about the user. |
| **Search Knowledge Base** | `rag_retrieval` | Hybrid vector + keyword retrieval over uploaded Knowledge Base documents (`.pdf`, `.md`, `.txt`, `.docx`, `.json`, `.csv`, etc.). |
| **Query Rewriter** | `query_rewriter` | Rewrites conversational follow-up turns into standalone search queries (`context['retrieval_query']`) before RAG or LTM retrieval. |
| **Context Injector** | `context_injector` | Injects static reference snippets or retrieved context blocks directly into the LLM prompt context. |

### Guardrails & Quality
| Node | Type ID | Description |
| :--- | :--- | :--- |
| **Input Guardrail** | `input_guardrail` | Zero-LLM-cost max-length, prompt-injection, and regex/keyword blocker with `allowed` and `blocked` output ports. |
| **Language Guard & Voice Tagger** | `language_guard` | Hybrid A+B multilingual voice tagger (`tag_for_tts`: non-blocking stream passthrough + fast local bold/quote/table detector + optional small-LLM tagger with automatic fallback) and/or output-language guard/translator (`guard_only`, `guard_and_tag`). Keeps chat Markdown 100% clean while sending precise `<pl>`/`<es>` tags to `universal_tts` and on-demand Listen. |
| **Output Critic / Refiner** | `output_critic` | Evaluates and refines LLM drafts against teaching, safety, or formatting rubrics before returning to the user. |
| **Role Drift Guard** | `role_drift_guard` | Periodically reinforces persona instructions to prevent smaller or long-context models from drifting out of character. |

### Routing & Flow
| Node | Type ID | Description |
| :--- | :--- | :--- |
| **Intent Extractor** | `intent_extractor` | Classifies the user's intent (e.g. `grammar`, `quiz`, `conversation`) for downstream branching. |
| **Condition / Intent Router** | `condition_router` | Evaluates Route 1 → Route 2 → Route 3 in order and emits only on the first matching port (or `Default`). |
| **Context Merge** | `context_merge` | Synchronizes and merges parallel upstream DAG branches (RAG, Memory, State, Persona, Intent) before the LLM. |
| **Prompt / Text Transform** | `prompt_template` | Transforms `message.data` or computes derived `system_variables.<key>` values using Jinja2. |
| **Text Inject** | `text_inject` | Replaces the message payload with fixed or randomly selected text variants (ideal for canned replies or drills). |

### Integrations
| Node | Type ID | Description |
| :--- | :--- | :--- |
| **External API Caller** | `external_api_caller` | Calls external REST/GraphQL endpoints with Jinja2 URL/header/body templating and SSRF protection. |

---

## Built-In Templates

Create any of these in one click from **Pipelines → Add new**:

1. **Spanish Teacher — Audio + CEFR Full Showcase (`spanish-teacher`)** — Adaptive audio-capable CEFR (`A1`–`C2`) tutor with Universal STT (`passthrough_text=True`), **Language Guard & Voice Tagger** (`tag_for_tts` Hybrid A+B between LLM and TTS), Universal TTS (`when_audio_input`), User Settings, Progression & Exam Tracker, Working Memory, Long-Term Memory, Grammar RAG, and `max_tokens=4096` LLM headroom.
2. **Advanced Virtual Companion (`virtual-companion`)** — Lifelike companion with STT/TTS voice, input guardrail, persona canon RAG, emotion awareness, relationship bond progression, working memory and isolated user long-term memory.
3. **Electronics Store Buying Assistant (`electronics-advisor`)** — Consultative retail sales advisor with Product Catalog RAG, stage-routed LLMs, Shopping Requirements Session State, Emotion Analyzer, and Role Drift Guard.
4. **Customer Technical Support Chatbot (`tech-support`)** — Guided troubleshooting workflow with Help Center RAG, skippable diagnostic steps, Verification Check, Safety Output Critic, Local Clock, and Support Ticket Session State.
5. **RAG Knowledge Specialist (`knowledge-specialist`)** — Working Memory + Query Rewriter + Knowledge Base Search + Primary/Failover LLM.
6. **Simple Role Assistant (`role-assistant`)** — Minimal Role/Persona + LLM + OpenAI API Input/Output.
7. **Voice Assistant — DIY Alexa (`voice-assistant`)** — End-to-end audio pipeline: `OpenAI API Input` → `Speech-to-Text (STT)` → `Persona` + `Working Memory` → `LLM` → `Text-to-Speech (TTS)` → `OpenAI API Output`. Works seamlessly with both voice (`input_audio`) and plain text.
8. **Speech-to-Text Gateway (`stt-gateway`)** — Standalone STT pipeline exposed on `/v1/audio/transcriptions` (and `/v1/audio/translations`) for Home Assistant / Open WebUI with API key auth, rate limits, Runs & Traces, and failover.
9. **Text-to-Speech Gateway (`tts-gateway`)** — Standalone TTS pipeline exposed on `/v1/audio/speech` for Home Assistant / Open WebUI with Markdown stripping, API key auth, rate limits, Runs & Traces, and failover.
10. **Blank OpenAI Pipeline (`custom-model`)** — Minimal `OpenAI API Input` → `LLM Processor` → `OpenAI API Output`.

---

## Authoring a Custom Plugin

### 0. Scaffold a Plugin (Optional)
Use the generator to create a self-contained plugin folder with manifest, node, optional router and English locale:

```bash
python backend/scripts/scaffold_plugin.py --name my_plugin --node my_node
python backend/scripts/scaffold_plugin.py --category providers --name my_provider --provider
python backend/scripts/scaffold_plugin.py --category endpoints --name my_gateway --router --api-key-router
```

The backend discovers plugins by walking `backend/app/plugins/` on boot. **Adding a plugin = dropping in a folder; removing a plugin = deleting its folder.** There is no runtime enable/disable toggle and no migration framework to update.

### 1. Plugin Folder Layout
Each plugin is a self-contained Python package under one of `backend/app/plugins/{utilities,providers,endpoints}/<plugin_name>/`:

```text
backend/app/plugins/utilities/my_plugin/
├── __init__.py
├── plugin.py          # required: BasePlugin subclass + manifest + execute_node()
├── models.py          # optional: SQLAlchemy models (Base.metadata.create_all creates tables)
├── router.py          # optional: FastAPI router + ROUTER_AUTH = "admin" | "api_key" | "public"
├── templates.py       # optional: TEMPLATES = [...] starter pipelines contributed by this plugin
└── locales/           # optional: en.json / pl.json / es.json manifest + node translations
```

Rules enforced by CI (`tests/test_plugin_architecture.py`):

- Core (`app/core`, `app/engine`, `app/routers`, `app/services`) **never imports a concrete plugin** and never hardcodes plugin/node/provider IDs. It talks only to `PluginRegistry`, `app.plugins.base.BasePlugin`, and capability protocols in `app/core/contracts.py`.
- Plugins **never import sibling plugins**. Plugin-local helper modules (e.g. `plugin.py` → `.models`, `.evaluator`) are fine. Cross-plugin needs are expressed as optional capabilities or event bus hooks in core.
- Deleting any plugin folder must not break boot. Templates that reference missing node types are hidden automatically; validating a DAG that still uses a removed node type returns a clear `UNKNOWN_NODE_TYPE` error; execution raises a clear "node type unavailable" pipeline error. Optional capabilities degrade gracefully (e.g. missing Studio TTS returns a clear 503).

### 2. Plugin Class & Manifest
```python
# backend/app/plugins/utilities/my_plugin/plugin.py
from typing import Any, Dict, List

from app.core.protocol import PipelineMessage, StreamType
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, NodeManifest, PluginManifest


class MyPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="my_plugin_utility",
            name="My Plugin",
            plugin_category="utility",          # "utility" | "provider" | "endpoint"
            icon="sparkles",
            description="Transforms or enriches pipeline messages.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="my_node",
                    name="My Node",
                    description="Example custom node.",
                    node_class="native",
                    placement="middle",
                    ui_category="Custom",
                    icon="sparkles",
                    color="indigo",
                    # Optional: Studio live status key while this node is executing (see ui_stage list below)
                    ui_stage="preparing",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "prefix": {"type": "string", "title": "Prefix", "default": ""}
                        },
                    },
                    io_inputs=[IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Output", io_type="text", stream_modes=["batch"], required=True)],
                )
            ],
        )

    @classmethod
    def validate_node_config(cls, node_type_id: str, config: Dict[str, Any], context: Dict[str, Any]) -> List[Dict[str, Any]]:
        # Return [{"code": "MISSING_X", "severity": "warning"|"error", "message": "..."}].
        # context = {"node_id", "dag_json", "raw_edges", "existing_slugs"}.
        return []

    async def execute_node(self, node_type_id: str, config: dict, input_port_id: str | None, input_data: Any):
        return input_data
```

#### Node Roles & Generic Hooks
Core discovers special node behavior through **roles** on `NodeManifest.roles` instead of hardcoding node type IDs:

| Role | Meaning |
| :--- | :--- |
| `gateway_ingress` / `gateway_egress` | OpenAI-compatible API entry/exit nodes. Ingress declares `model_slug`; implement `get_exposed_model_slugs(config)` if slugs are computed differently. |
| `provider_capability` | Provider node whose `provider_instance_id` is resolved through `PluginRegistry.get_provider_plugin()`. |
| `join` | Fan-in merge node (e.g. Context Merge). Implement `merge_messages(messages)`. |
| `media_stt` / `media_tts` | Audio input/output nodes; TTS/STT providers emit stage events through `app.core.events.stream_event_bus`. |
| `media_language_guard` | Output language guard/tagger node; exposes `CAP_LANGUAGE_TAGGER`. |

`ui_stage` is the stage label emitted to Studio while the node runs (e.g. `preparing`, `thinking`, `transcribing`, `synthesizing`, `planning`, `generating_exam`, `grading`). Endpoint plugins bind request events with `stream_event_bus.bind(request_id, ...)`; nodes only call `emit_*`.

#### Capabilities (`app/core/contracts.py`)
Optional features are looked up via `BasePlugin.get_capability(name)` and `PluginRegistry.get_capability(...)`; missing capabilities degrade gracefully. Built-in names:

- `CAP_CHAT_COMPLETION` — endpoint plugin runs Studio chat via the pipeline engine
- `CAP_STUDIO_TTS` — Studio `/speak` / `/speak-phrase` endpoints
- `CAP_LANGUAGE_TAGGER` — multilingual `<lang>` tagging for TTS
- `CAP_USER_SETTINGS_LOOKUP` — read per-session user settings
- `CAP_EMBEDDING` — provider plugin embedding API used by RAG/LTM
- `CAP_KNOWLEDGE_STORE` — RAG store presence check

#### Provider Hooks
Provider plugins (`plugin_category="provider"`, `capability="llm"|"embedding"|"stt"|"tts"`) implement:

- `fetch_provider_models(base_url, api_key)` using helpers from `app.core.provider_http`
- `test_provider_connection(config)` (receives decrypted `api_key`) using `app.core.outbound_http.make_safe_async_client`

#### Other Hooks
- `on_app_startup(ctx)` — startup self-checks. Keep `Base.metadata.create_all()` for new tables and call `app.core.schema_checks.ensure_columns` / `ensure_index` for additive schema evolution on existing databases. No Alembic/scaffold migrations.
- `on_app_shutdown()` — close shared HTTP clients.
- `collect_chat_turn_metadata(...)` — attach custom metadata to persisted Studio assistant turns.
- `get_session_metadata(db, sessions)` — enrich Studio chat session listings.
- `on_session_cleared(db, session_id, pipeline_id)` — clean up plugin-owned per-session state.
- `get_static_context(config)` — static `llm_context` contribution for on-demand actions (e.g. Custom Variables).

### 3. Optional Router (`ROUTER_AUTH`)
Add `router.py` exporting `router = APIRouter(...)` and an explicit auth plane:

```python
ROUTER_AUTH = "admin"  # default: "admin" | "api_key" (for /v1 gateway routes) | "public"
```

Core no longer sniffs URL prefixes to choose auth. Admin routers (`/api/v1/...`) receive the global admin dependency; `api_key` routers enforce API-key auth internally (OpenAI `/v1` contract); `public` routers are mounted without auth (only for intentional public endpoints).

### 4. Optional Plugin-Contributed Templates
Add `templates.py` in the plugin folder with `TEMPLATES: List[Dict[str, Any]]` (same schema as `/api/v1/pipelines/templates`). `PluginRegistry` aggregates templates from all installed plugins, deduplicates by template `id`, and hides templates whose DAG references any unavailable node type. Existing template IDs (`spanish_teacher`, `virtual_companion`, `electronics_store_advisor`, `tech_support_bot`, etc.) and Studio URLs stay unchanged.

### 5. Optional Plugin Translations (`locales/<lang>.json`)
Keep the manifest itself in English and optionally place JSON translation files in `backend/app/plugins/.../my_plugin/locales/pl.json`, `es.json`, etc. `PluginRegistry` automatically loads and attaches them to `manifest.i18n` and `node.i18n`:

```json
{
  "plugin": {
    "name": "Mój plugin",
    "description": "Przekształca lub wzbogaca wiadomości w pipeline."
  },
  "nodes": {
    "my_node": {
      "name": "Mój węzeł",
      "description": "Przykładowy własny węzeł.",
      "ui_category": "Własne",
      "ports": {
        "text_input": "Wejście",
        "text_output": "Wyjście"
      },
      "fields": {
        "prefix": {
          "title": "Prefiks"
        }
      }
    }
  }
}
```
