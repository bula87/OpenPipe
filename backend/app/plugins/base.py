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
