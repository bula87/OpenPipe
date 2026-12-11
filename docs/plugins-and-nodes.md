# Plugins, Nodes & Built-In Templates

OpenPipe ships with a modular library of drag-and-drop nodes and 3 ready-to-use pipeline templates.

## Node Catalog

### Endpoints (Edge Ingress & Egress)
| Node | Type ID | Description |
| :--- | :--- | :--- |
| **OpenAI API Input** | `openai_api_input` | Exposes the pipeline under a model slug (e.g. `spanish-teacher`), extracts user messages & session ID. |
| **OpenAI API Output** | `openai_api_output` | Streams or returns the final response in OpenAI `chat.completion` format. |

### AI Models (Providers with Primary + Failover)
| Node | Type ID | Description |
| :--- | :--- | :--- |
| **LLM Chat** | `universal_llm` | Calls any OpenAI-compatible `/chat/completions` provider (OpenAI, Gemini, DeepSeek, Groq, Ollama, vLLM, NVIDIA NIM) with automatic failover and Jinja2 prompt templating. |
| **Text Embedder** | `universal_embedding` | Generates vector embeddings via any OpenAI-compatible `/embeddings` provider with primary + failover. |

### Memory, State & Personalization
| Node | Type ID | Description |
| :--- | :--- | :--- |
| **Persona** | `persona` | Injects system role, tone, behavioral rules, and dynamic `{{ user_settings.* }}` placeholders. |
| **Working Memory** | `working_memory` | Persistent short-term sliding-window conversation history per session (supports dual-port pre-LLM read & post-LLM write). |
| **Long-Term Memory (LTM)** | `ltm_retriever` / `ltm_extractor` | Extracts durable user facts after each turn and retrieves relevant facts via vector/keyword search. |
| **Session State** | `session_state` | Structured key-value JSON state persisted per session and updated post-response. |
| **User Settings** | `user_settings` | Organic onboarding & profile preferences (e.g. preferred explanation language, learning goals) auto-detected or collected conversationally and exposed via `{{ user_settings.* }}`. |

### Knowledge & Progression
| Node | Type ID | Description |
| :--- | :--- | :--- |
| **RAG Retriever** | `rag_retriever` | Hybrid vector + keyword retrieval over uploaded Knowledge Base documents (`.pdf`, `.md`, `.txt`, `.docx`, `.json`, `.csv`, etc.). |
| **Progression Engine** | `progression` | Generic stage-based progression (e.g. CEFR `A1→C2`, sales funnel stages, troubleshooting steps) with optional Welcome Placement Test, AI-generated multi-step learning plans, Teach → Practice → Exam phases, interactive multi-format exams, and step navigation/skip/redo. |

### Guardrails, Routing & Integrations
| Node | Type ID | Description |
| :--- | :--- | :--- |
| **Input Guardrail** | `input_guardrail` | Zero-LLM-cost max-length, prompt-injection, and custom regex/keyword blocker with `allowed` / `blocked` output ports. |
| **Intent / Keyword Router** | `router` | Routes messages to different branches based on regex, keywords, or LLM classification. |
| **Prompt Builder** | `prompt_builder` | Composes custom Jinja2 templates into `llm_context.custom.*` or replaces the message payload. |
| **Context Merger** | `context_merge` | Synchronizes and merges parallel DAG branches before downstream nodes. |
| **External API Caller** | `external_api_caller` | Calls external REST/GraphQL endpoints with Jinja2 URL/header/body templating and SSRF protection. |

---

## Built-In Templates

Create any of these in one click from **Pipelines → New from Template**:

1. **Spanish Teacher (`spanish-teacher`)** — Adaptive CEFR (`A1`–`C2`) tutor with **User Settings** (supports learning Spanish in English, Polish, or any user-chosen language), **Progression Engine** (Welcome Placement Test, step-by-step Teach & Practice plans, interactive exams), **Working Memory**, **Long-Term Memory**, and **Persona**.
2. **Electronics Store Sales Assistant (`tech-sales-assistant`)** — Consultative buyer assistant that progresses through discovery, needs matching, comparison, and closing using **Progression Engine**, **Session State**, and **Working Memory**.
3. **Technical Support Triage (`tech-support-triage`)** — Guided troubleshooting assistant that walks users through symptom intake, root-cause diagnosis, resolution steps, and verification with **RAG**, **Input Guardrail**, and **Progression Engine**.

---

## Authoring a Custom Plugin

Create a new directory under `backend/app/plugins/utilities/my_plugin/`:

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
                    config_schema={"type": "object", "properties": {}},
                    io_inputs=[IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch"], required=True)],
                    io_outputs=[IOPortDecl(id="text_output", label="Output", io_type="text", stream_modes=["batch"], required=True)],
                )
            ],
        )

    async def execute_node(self, node_type_id: str, config: dict, input_port_id: str | None, input_data):
        return input_data
```

Restart the backend — `PluginRegistry` will automatically discover the plugin and render it in the visual DAG editor palette.
