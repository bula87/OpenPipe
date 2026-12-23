"""Plugin-contributed starter pipeline templates.

Concrete template definitions live in each plugin's ``templates.py`` module and are
aggregated by :class:`PluginRegistry`. This module is the stable import location used
by Studio routers and tests.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from app.core.registry import PluginRegistry


def _ensure_discovered() -> None:
    if not PluginRegistry._plugins:
        PluginRegistry.discover_plugins()


def get_templates() -> List[Dict[str, Any]]:
    _ensure_discovered()
    return PluginRegistry.get_templates()


def get_template(template_id: str) -> Optional[Dict[str, Any]]:
    for tpl in get_templates():
        if tpl.get("id") == template_id:
            return copy.deepcopy(tpl)
    return None


def __getattr__(name: str) -> Any:
    if name == "TEMPLATES":
        return get_templates()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
