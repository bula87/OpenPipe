"""Core capability contracts between core and drop-in plugins.

Core knows only these interfaces and looks them up through `PluginRegistry.get_capability()` /
`PluginRegistry.get_provider_capability()` (and plugin hooks on `BasePlugin`). Plugins never
import each other; optional capabilities degrade gracefully when the providing plugin is removed.
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict, List, Optional, Protocol, runtime_checkable

# Capability identifiers registered via `BasePlugin.get_capability(name)`.
CAP_CHAT_COMPLETION = "chat_completion"
CAP_STUDIO_TTS = "studio_tts"
CAP_LANGUAGE_TAGGER = "language_tagger"
CAP_USER_SETTINGS_LOOKUP = "user_settings_lookup"
CAP_EMBEDDING = "embedding"
CAP_KNOWLEDGE_STORE = "knowledge_store"


@runtime_checkable
class ChatCompletionService(Protocol):
    """Implemented by an endpoint/gateway plugin that runs a pipeline for Studio chat."""

    def __call__(
        self,
        *,
        request: Any,
        db: Any,
        x_session_id: Optional[str] = None,
        x_openpipe_trace: Optional[str] = None,
        x_openpipe_client: Optional[str] = None,
        require_api_key: bool = False,
        persist_chat_session: bool = False,
    ) -> Awaitable[Any]: ...

    def is_session_generating(self, session_id: str) -> bool: ...

    def get_generating_content(self, session_id: str) -> str: ...


@runtime_checkable
class StudioTtsService(Protocol):
    """Optional TTS capability used by Studio 'Listen' endpoints."""

    async def speak_message(self, db: Any, session_id: str, message_id: str) -> Dict[str, Any]: ...

    async def speak_phrase(self, db: Any, session_id: str, text: str, lang: str) -> Dict[str, Any]: ...


@runtime_checkable
class LanguageTaggerService(Protocol):
    """Optional capability that tags pipeline output for multilingual TTS."""

    def normalize_lang_code(self, raw: Optional[str]) -> str: ...

    async def tag_for_session(
        self,
        db: Any,
        *,
        pipeline_id: str,
        session_id: str,
        dag_json: Optional[Dict[str, Any]],
        lang_cfg: Dict[str, Any],
        text: str,
    ) -> Optional[str]: ...


@runtime_checkable
class UserSettingsLookupService(Protocol):
    async def get_session_settings(self, db: Any, pipeline_id: str, session_key: str) -> Dict[str, Any]: ...


@runtime_checkable
class EmbeddingProviderService(Protocol):
    """Provider plugin capability that embeds text via configured provider instances."""

    async def embed_text(self, config: Dict[str, Any], text: str) -> List[float]: ...

    async def embed_batch(self, config: Dict[str, Any], texts: List[str]) -> List[List[float]]: ...


@runtime_checkable
class KnowledgeStoreService(Protocol):
    """Optional RAG store indicator used by features that fast-skip when no knowledge exists."""

    async def has_any_chunks(self, db: Any) -> bool: ...


@runtime_checkable
class StageEventPublisher(Protocol):
    """Transport-agnostic per-request event publisher (bound by endpoint plugins)."""

    async def emit_stage(self, request_id: str, stage: str) -> None: ...

    async def emit_user_transcript(self, request_id: str, text: str, language: str = "auto") -> None: ...


@runtime_checkable
class ChatTurnHook(Protocol):
    """Optional plugin hook contributing metadata for a persisted Studio assistant turn."""

    async def collect_chat_turn_metadata(
        self,
        db: Any,
        *,
        pipeline_id: str,
        session_id: str,
        raw_user_text: str,
    ) -> Dict[str, Any]: ...


@runtime_checkable
class ExposedModelProvider(Protocol):
    """Ingress nodes declaring the `gateway_ingress` role expose models via their `model_slug` config."""

    def exposed_model_slugs(self, config: Dict[str, Any]) -> List[str]: ...


# Signature for callables stored in plugin-defined capability maps.
CapabilityFactory = Callable[[], Any]
