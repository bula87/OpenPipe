# Plugins, Nodes & Built-In Templates

OpenPipe ships with a modular library of **29 drag-and-drop nodes** (auto-discovered via `PluginRegistry`) and **9 ready-to-use pipeline templates**.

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
2. **Electronics Store Buying Assistant (`electronics-advisor`)** — Consultative retail sales advisor with Product Catalog RAG, stage-routed LLMs, Shopping Requirements Session State, Emotion Analyzer, and Role Drift Guard.
3. **Customer Technical Support Chatbot (`tech-support`)** — Guided troubleshooting workflow with Help Center RAG, skippable diagnostic steps, Verification Check, Safety Output Critic, Local Clock, and Support Ticket Session State.
4. **RAG Knowledge Specialist (`knowledge-specialist`)** — Working Memory + Query Rewriter + Knowledge Base Search + Primary/Failover LLM.
5. **Simple Role Assistant (`role-assistant`)** — Minimal Role/Persona + LLM + OpenAI API Input/Output.
6. **Voice Assistant — DIY Alexa (`voice-assistant`)** — End-to-end audio pipeline: `OpenAI API Input` → `Speech-to-Text (STT)` → `Persona` + `Working Memory` → `LLM` → `Text-to-Speech (TTS)` → `OpenAI API Output`. Works seamlessly with both voice (`input_audio`) and plain text.
7. **Speech-to-Text Gateway (`stt-gateway`)** — Standalone STT pipeline exposed on `/v1/audio/transcriptions` (and `/v1/audio/translations`) for Home Assistant / Open WebUI with API key auth, rate limits, Runs & Traces, and failover.
8. **Text-to-Speech Gateway (`tts-gateway`)** — Standalone TTS pipeline exposed on `/v1/audio/speech` for Home Assistant / Open WebUI with Markdown stripping, API key auth, Runs & Traces, and failover.
9. **Blank OpenAI Pipeline (`custom-model`)** — Minimal `OpenAI API Input` → `LLM Processor` → `OpenAI API Output`.

---

## Authoring a Custom Plugin

### 1. Create the Plugin Package
Create a new folder under `backend/app/plugins/utilities/my_plugin/` (or `backend/app/plugins/providers/my_provider/` for a provider plugin):

```python
# backend/app/plugins/utilities/my_plugin/plugin.py
from app.core.protocol import PipelineMessage
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, NodeManifest, PluginManifest


class MyPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="my_plugin_utility",
            name="My Plugin",
            plugin_category="utility",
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
                    config_schema={
                        "type": "object",
                        "properties": {
                            "prefix": {
                                "type": "string",
                                "title": "Prefix",
                                "default": "",
                            }
                        },
                    },
                    io_inputs=[
                        IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch"], required=True)
                    ],
                    io_outputs=[
                        IOPortDecl(id="text_output", label="Output", io_type="text", stream_modes=["batch"], required=True)
                    ],
                )
            ],
        )

    async def execute_node(self, node_type_id: str, config: dict, input_port_id: str | None, input_data):
        return input_data
```

### 2. Optional Plugin Translations (`locales/<lang>.json`)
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

### 3. Optional Router & Models
If your plugin needs custom REST endpoints or SQLite/Postgres tables, drop `router.py` (exporting `router = APIRouter(...)`) and/or `models.py` (inheriting from `app.models.base.Base`) in the same folder. Restart the backend and `PluginRegistry` will auto-register the node, routes, tables, and translations.
