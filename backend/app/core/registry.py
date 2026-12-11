"""Drop-in Plugin Registry with auto-discovery and blueprint deduplication."""
from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import logging
import pkgutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Type

from fastapi import FastAPI

from app.plugins.base import BasePlugin, PluginStartupContext
from app.schemas.plugin import (
    ManifestsResponse,
    NodeManifest,
    NodeTranslation,
    PluginManifest,
    PluginTranslation,
)

logger = logging.getLogger(__name__)


class PluginRegistry:
    _plugins: Dict[str, Type[BasePlugin]] = {}
    _manifests: Dict[str, PluginManifest] = {}
    _routers: Dict[str, Any] = {}
    _models: Dict[str, List[type]] = {}
    _discovered_packages: Dict[str, str] = {}

    @classmethod
    def reset(cls) -> None:
        cls._plugins.clear()
        cls._manifests.clear()
        cls._routers.clear()
        cls._models.clear()
        cls._discovered_packages.clear()

    @classmethod
    def discover_plugins(cls) -> None:
        import app.plugins

        def walk_packages(path, prefix):
            for _, modname, ispkg in pkgutil.iter_modules(path, prefix):
                try:
                    module = importlib.import_module(modname)
                    if ispkg:
                        cls._discover_package_artifacts(modname)
                        walk_packages(module.__path__, modname + ".")
                    else:
                        cls._register_module_classes(module)
                except Exception as exc:
                    logger.warning("Failed to load plugin module %s: %s", modname, exc, exc_info=True)

        walk_packages(app.plugins.__path__, "app.plugins.")
        cls._collect_manifests()
        logger.info(
            "OpenPipe PluginRegistry discovered %d plugin(s), %d router(s), %d model(s)",
            len(cls._plugins),
            len(cls._routers),
            sum(len(m) for m in cls._models.values()),
        )

    @classmethod
    def _discover_package_artifacts(cls, package_name: str) -> None:
        try:
            plugin_mod = importlib.import_module(f"{package_name}.plugin")
            cls._register_module_classes(plugin_mod)
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("Error loading plugin.py from %s: %s", package_name, exc, exc_info=True)

        try:
            router_mod = importlib.import_module(f"{package_name}.router")
            router = getattr(router_mod, "router", None)
            if router is not None:
                key = cls._infer_plugin_id(package_name) or package_name.split(".")[-1]
                cls._routers[key] = router
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("Error loading router.py from %s: %s", package_name, exc, exc_info=True)

        try:
            models_mod = importlib.import_module(f"{package_name}.models")
            from app.models.base import Base

            found = []
            for _, obj in inspect.getmembers(models_mod, inspect.isclass):
                if issubclass(obj, Base) and obj is not Base and hasattr(obj, "__tablename__"):
                    found.append(obj)
            if found:
                key = cls._infer_plugin_id(package_name) or package_name.split(".")[-1]
                cls._models[key] = found
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("Error loading models.py from %s: %s", package_name, exc, exc_info=True)

    @classmethod
    def _register_module_classes(cls, module) -> None:
        mod_name = getattr(module, "__name__", "")
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if obj is BasePlugin or getattr(obj, "__module__", None) != mod_name:
                continue
            if issubclass(obj, BasePlugin):
                try:
                    manifest = obj.get_manifest()
                except Exception as exc:
                    logger.error("get_manifest() failed for %s: %s", obj.__name__, exc)
                    continue
                cls._plugins[manifest.plugin_id] = obj
                cls._discovered_packages[mod_name] = manifest.plugin_id

    @classmethod
    def _infer_plugin_id(cls, package_name: str) -> Optional[str]:
        if package_name in cls._discovered_packages:
            return cls._discovered_packages[package_name]
        for mod_path, pid in cls._discovered_packages.items():
            if mod_path.startswith(package_name + ".") or package_name.startswith(mod_path):
                return pid
        return None

    @classmethod
    def _attach_plugin_locales(cls, pcls: Type[BasePlugin], manifest: PluginManifest) -> None:
        """Auto-load optional `<plugin_dir>/locales/<lang>.json` files into manifest.i18n."""
        try:
            src_file = inspect.getfile(pcls)
        except (TypeError, OSError):
            return
        locales_dir = Path(src_file).resolve().parent / "locales"
        if not locales_dir.is_dir():
            return

        for json_path in sorted(locales_dir.glob("*.json")):
            locale_code = json_path.stem.strip().lower()
            if not locale_code:
                continue
            try:
                raw = json.loads(json_path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    continue
            except Exception as exc:
                logger.warning("Skipping invalid plugin locale file %s: %s", json_path, exc)
                continue

            plug_data = raw.get("plugin")
            if isinstance(plug_data, dict):
                try:
                    manifest.i18n[locale_code] = PluginTranslation(**plug_data)
                except Exception as exc:
                    logger.warning("Invalid plugin translation in %s: %s", json_path, exc)

            nodes_data = raw.get("nodes")
            if isinstance(nodes_data, dict):
                targets: List[NodeManifest] = list(manifest.provided_nodes)
                if manifest.capability_node_blueprint is not None:
                    targets.append(manifest.capability_node_blueprint)
                for node in targets:
                    n_raw = nodes_data.get(node.node_type_id)
                    if isinstance(n_raw, dict):
                        try:
                            node.i18n[locale_code] = NodeTranslation(**n_raw)
                        except Exception as exc:
                            logger.warning(
                                "Invalid node translation for %s in %s: %s",
                                node.node_type_id,
                                json_path,
                                exc,
                            )

    @classmethod
    def _collect_manifests(cls) -> None:
        for pid, pcls in cls._plugins.items():
            try:
                manifest = pcls.get_manifest()
                cls._attach_plugin_locales(pcls, manifest)
                cls._manifests[pid] = manifest
            except Exception as exc:
                logger.error("Failed to collect manifest for %s: %s", pid, exc)

    @classmethod
    def get_manifests_response(cls) -> ManifestsResponse:
        all_plugins: List[PluginManifest] = []
        all_nodes: List[NodeManifest] = []
        seen_capabilities: set[str] = set()
        for manifest in cls._manifests.values():
            all_plugins.append(manifest)
            all_nodes.extend(manifest.provided_nodes)
            if manifest.capability and manifest.capability_node_blueprint:
                if manifest.capability not in seen_capabilities:
                    all_nodes.append(manifest.capability_node_blueprint)
                    seen_capabilities.add(manifest.capability)
        return ManifestsResponse(plugins=all_plugins, nodes=all_nodes)

    @classmethod
    def register_routers(cls, app: FastAPI, admin_dependencies: Optional[List[Any]] = None) -> None:
        for pid, router in cls._routers.items():
            prefix = getattr(router, "prefix", "") or ""
            # Only the OpenAI-compatible /v1/* gateway uses API key auth; all /api/v1/* plugin routers require admin auth
            if admin_dependencies and not prefix.startswith("/v1"):
                app.include_router(router, dependencies=admin_dependencies)
            else:
                app.include_router(router)
            logger.info("Auto-registered router for plugin: %s (prefix=%s)", pid, prefix or "/")

    @classmethod
    def get_plugin(cls, plugin_id: str) -> Optional[Type[BasePlugin]]:
        return cls._plugins.get(plugin_id)

    @classmethod
    def get_manifest(cls, plugin_id: str) -> Optional[PluginManifest]:
        return cls._manifests.get(plugin_id)

    @classmethod
    def get_plugins_by_category(cls, category: str) -> Dict[str, Type[BasePlugin]]:
        return {
            pid: pcls
            for pid, pcls in cls._plugins.items()
            if cls._manifests.get(pid) and cls._manifests[pid].plugin_category == category
        }

    @classmethod
    def get_plugin_for_node(cls, node_type_id: str) -> Optional[Type[BasePlugin]]:
        for pid, manifest in cls._manifests.items():
            for node in manifest.provided_nodes:
                if node.node_type_id == node_type_id:
                    return cls._plugins[pid]
            if manifest.capability_node_blueprint and manifest.capability_node_blueprint.node_type_id == node_type_id:
                return cls._plugins[pid]
        return None

    @classmethod
    def get_plugin_by_subtype(cls, plugin_type: str, plugin_subtype: str) -> Optional[Type[BasePlugin]]:
        for pid, pcls in cls.get_plugins_by_category("provider").items():
            manifest = cls._manifests.get(pid)
            if manifest and manifest.capability == plugin_type:
                if plugin_subtype == pid or plugin_subtype in pid or pid.startswith(plugin_subtype):
                    return pcls
        return None

    @classmethod
    def get_node_manifest(cls, node_type_id: str) -> Optional[NodeManifest]:
        for manifest in cls._manifests.values():
            for node in manifest.provided_nodes:
                if node.node_type_id == node_type_id:
                    return node
            if manifest.capability_node_blueprint and manifest.capability_node_blueprint.node_type_id == node_type_id:
                return manifest.capability_node_blueprint
        return None

    @classmethod
    async def run_app_startup_hooks(cls, ctx: PluginStartupContext) -> None:
        async def _one(pid: str, pcls: Type[BasePlugin]):
            try:
                await pcls.on_app_startup(ctx)
            except Exception as exc:
                logger.warning("Plugin %s startup hook failed (non-fatal): %s", pid, exc)

        if cls._plugins:
            await asyncio.gather(*(_one(pid, pcls) for pid, pcls in cls._plugins.items()))

    @classmethod
    async def run_app_shutdown_hooks(cls) -> None:
        async def _one(pid: str, pcls: Type[BasePlugin]):
            try:
                await pcls.on_app_shutdown()
            except Exception as exc:
                logger.warning("Plugin %s shutdown hook failed: %s", pid, exc)

        if cls._plugins:
            await asyncio.gather(*(_one(pid, pcls) for pid, pcls in cls._plugins.items()))

    @classmethod
    async def run_session_cleared_hooks(
        cls,
        db: Any,
        session_id: str,
        pipeline_id: Optional[str] = None,
    ) -> None:
        """Notify all plugins to clean up per-session state without coupling routers to plugin models."""
        for pid, pcls in cls._plugins.items():
            try:
                await pcls.on_session_cleared(db, session_id, pipeline_id)
            except Exception as exc:
                logger.warning("Plugin %s on_session_cleared failed (non-fatal): %s", pid, exc)

    @classmethod
    async def collect_session_metadata(
        cls,
        db: Any,
        sessions: List[Dict[str, Any]],
    ) -> Dict[str, Dict[str, Any]]:
        """Collect optional per-session enrichment metadata (e.g. progression stage) from plugins."""
        merged: Dict[str, Dict[str, Any]] = {}
        if not sessions:
            return merged
        for pid, pcls in cls._plugins.items():
            try:
                meta = await pcls.get_session_metadata(db, sessions)
                for sid, fields in (meta or {}).items():
                    merged.setdefault(sid, {}).update(fields)
            except Exception as exc:
                logger.warning("Plugin %s get_session_metadata failed (non-fatal): %s", pid, exc)
        return merged
