"""BasePlugin — universal base class for all OpenPipe drop-in plugins."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.schemas.plugin import PluginManifest


@dataclass
class PluginStartupContext:
    db_session_factory: Any | None = None
    extras: Dict[str, Any] = field(default_factory=dict)


class BasePlugin(ABC):
    """All Endpoint, Provider, and Utility plugins inherit from BasePlugin."""

    @classmethod
    @abstractmethod
    def get_manifest(cls) -> PluginManifest:
        ...

    @abstractmethod
    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        ...

    # ── Optional lifecycle hooks ────────────────────────────────────────────

    @classmethod
    async def on_app_startup(cls, ctx: PluginStartupContext) -> None:
        return None

    @classmethod
    async def on_app_shutdown(cls) -> None:
        return None

    @classmethod
    async def on_session_cleared(
        cls,
        db: Any,
        session_id: str,
        pipeline_id: Optional[str] = None,
    ) -> None:
        """Optional hook called when a Studio chat session is cleared or deleted."""
        return None

    @classmethod
    async def get_session_metadata(
        cls,
        db: Any,
        sessions: List[Dict[str, Any]],
    ) -> Dict[str, Dict[str, Any]]:
        """Optional hook returning per-session metadata keyed by session_id for Studio listings."""
        return {}

    # ── Optional capability/hook contract ───────────────────────────────────

    @classmethod
    def get_capability(cls, name: str) -> Any:
        """Return a capability object/callable for `name`, or None if not provided.

        Capability identifiers live in `app.core.contracts`. Core looks up capabilities
        through `PluginRegistry.get_capability(name)` and degrades gracefully when the
        providing plugin is absent.
        """
        return None

    @classmethod
    def validate_node_config(
        cls,
        node_type_id: str,
        config: Dict[str, Any],
        context: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Optional plugin-local config validation.

        Return a list of `{"code": str, "severity": "error"|"warning", "message": str}`
        entries. `context` contains `node_id`, `dag_json`, `raw_edges`, and helpers.
        """
        return []

    @classmethod
    async def collect_chat_turn_metadata(
        cls,
        db: Any,
        *,
        pipeline_id: str,
        session_id: str,
        raw_user_text: str,
    ) -> Dict[str, Any]:
        """Optional hook contributing metadata for a persisted Studio assistant message."""
        return {}

    @classmethod
    async def test_provider_connection(cls, config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Provider plugins implement connectivity testing; core calls this hook generically."""
        return None

    @classmethod
    async def fetch_provider_models(cls, base_url: str, api_key: str) -> Optional[Dict[str, Any]]:
        """Provider plugins may implement upstream /models discovery; core calls this hook generically."""
        return None

    @classmethod
    def get_exposed_model_slugs(cls, config: Dict[str, Any]) -> List[str]:
        """Return model slugs exposed by a gateway ingress node (role `gateway_ingress`)."""
        slug = str((config or {}).get("model_slug") or "").strip()
        return [slug] if slug else []

    @classmethod
    def merge_messages(cls, messages: List[Any]) -> Any:
        """Optional join-node hook (should be implemented by nodes declaring role `join`)."""
        return messages[0] if messages else None

    @classmethod
    def get_static_context(cls, config: Dict[str, Any]) -> Dict[str, Any]:
        """Optional static llm_context contribution for on-demand Studio actions.

        Example: a node that always defines pipeline constants can return
        `{"system_variables": {...}}` without executing the pipeline.
        """
        return {}
