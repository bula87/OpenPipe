"""Drop-in Plugin Registry with auto-discovery and capability routing."""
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

VALID_ROUTER_AUTH = ("admin", "api_key", "public")


class PluginRegistry:
    _plugins: Dict[str, Type[BasePlugin]] = {}
    _manifests: Dict[str, PluginManifest] = {}
    _routers: Dict[str, Any] = {}
    _router_auth: Dict[str, str] = {}
    _models: Dict[str, List[type]] = {}
    _templates: Dict[str, List[Dict[str, Any]]] = {}
    _discovered_packages: Dict[str, str] = {}

    @classmethod
    def reset(cls) -> None:
        cls._plugins.clear()
        cls._manifests.clear()
        cls._routers.clear()
        cls._router_auth.clear()
        cls._models.clear()
        cls._templates.clear()
        cls._discovered_packages.clear()

    @classmethod
    def discover_plugins(cls) -> None:
        import app.plugins

        # Discovery is idempotent: repeated calls rebuild clean state instead of duplicating entries.
        cls.reset()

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
            "OpenPipe PluginRegistry discovered %d plugin(s), %d router(s), %d model(s), %d template(s)",
            len(cls._plugins),
            len(cls._routers),
            sum(len(m) for m in cls._models.values()),
            sum(len(t) for t in cls._templates.values()),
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
                auth = str(getattr(router_mod, "ROUTER_AUTH", "admin") or "admin").strip().lower()
                if auth not in VALID_ROUTER_AUTH:
                    logger.warning(
                        "Router in %s declared invalid ROUTER_AUTH=%r; defaulting to admin",
                        package_name,
                        auth,
                    )
                    auth = "admin"
                cls._router_auth[key] = auth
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

        try:
            templates_mod = importlib.import_module(f"{package_name}.templates")
            templates = getattr(templates_mod, "TEMPLATES", None)
            if isinstance(templates, list) and templates:
                key = cls._infer_plugin_id(package_name) or package_name.split(".")[-1]
                cls._templates[key] = list(cls._templates.get(key, [])) + templates
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("Error loading templates.py from %s: %s", package_name, exc, exc_info=True)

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
            auth = cls._router_auth.get(pid, "admin")
            if auth == "public":
                app.include_router(router)
            elif auth == "api_key":
                # Gateway routers enforce their own API key auth internally.
                app.include_router(router)
            elif admin_dependencies:
                app.include_router(router, dependencies=admin_dependencies)
            else:
                app.include_router(router)
            logger.info("Auto-registered router for plugin %s (prefix=%s, auth=%s)", pid, prefix or "/", auth)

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
    def get_default_provider_subtype(cls, plugin_type: str) -> Optional[str]:
        """Return a provider plugin_id whose manifest capability matches `plugin_type`."""
        for pid, manifest in cls._manifests.items():
            if manifest.plugin_category == "provider" and manifest.capability == plugin_type:
                return pid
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
    def nodes_with_role(cls, role: str) -> List[str]:
        out: List[str] = []
        for manifest in cls._manifests.values():
            for node in manifest.provided_nodes:
                if role in node.roles and node.node_type_id not in out:
                    out.append(node.node_type_id)
            bp = manifest.capability_node_blueprint
            if bp is not None and role in bp.roles and bp.node_type_id not in out:
                out.append(bp.node_type_id)
        return out

    @classmethod
    def node_has_role(cls, node_type_id: str, role: str) -> bool:
        manifest = cls.get_node_manifest(node_type_id)
        return bool(manifest and role in manifest.roles)

    @classmethod
    def find_dag_nodes_by_role(cls, dag_json: Optional[Dict[str, Any]], role: str) -> List[Dict[str, Any]]:
        nodes = (dag_json or {}).get("nodes") or [] if isinstance(dag_json, dict) else []
        return [
            n
            for n in nodes
            if isinstance(n, dict) and cls.node_has_role(str((n.get("data") or {}).get("plugin_type") or ""), role)
        ]

    @classmethod
    def get_capability(cls, name: str) -> Any:
        """Return the first capability object provided by any discovered plugin."""
        for pcls in cls._plugins.values():
            try:
                cap = pcls.get_capability(name)
            except Exception as exc:
                logger.warning("Plugin %s get_capability(%s) failed: %s", pcls.__name__, name, exc)
                continue
            if cap is not None:
                return cap
        return None

    @classmethod
    def get_provider_plugin(cls, plugin_type: str, plugin_subtype: Optional[str] = None) -> Optional[Type[BasePlugin]]:
        """Resolve the provider plugin class for a stored provider instance.

        Prefers the subtype match, then falls back to the first provider plugin declaring
        the requested capability type (so removing a concrete provider plugin does not
        break unrelated provider instances using a compatible implementation).
        """
        pcls = cls.get_plugin_by_subtype(plugin_type, plugin_subtype) if plugin_subtype else None
        if pcls is not None:
            return pcls
        for pid, manifest in cls._manifests.items():
            if manifest.plugin_category == "provider" and manifest.capability == plugin_type:
                candidate = cls._plugins.get(pid)
                if candidate is not None:
                    return candidate
        return None

    @classmethod
    def get_plugin_node_type(cls, pcls: Type[BasePlugin]) -> Optional[str]:
        """Return the primary node type id provided by a plugin class (capability blueprint first)."""
        for pid, manifest in cls._manifests.items():
            if cls._plugins.get(pid) is not pcls:
                continue
            if manifest.capability_node_blueprint is not None:
                return manifest.capability_node_blueprint.node_type_id
            if manifest.provided_nodes:
                return manifest.provided_nodes[0].node_type_id
            return None
        return None

    @classmethod
    def get_provider_capability(cls, plugin_type: str, plugin_subtype: str, name: str) -> Any:
        """Resolve a capability from the provider plugin matching a stored provider instance."""
        pcls = cls.get_provider_plugin(plugin_type, plugin_subtype)
        if pcls is None:
            return None
        try:
            return pcls.get_capability(name)
        except Exception as exc:
            logger.warning("Provider %s get_capability(%s) failed: %s", pcls.__name__, name, exc)
            return None

    @classmethod
    def role_label(cls, role: str, fallback: str = "") -> str:
        """Human-readable name of the node type declaring `role` (or fallback label)."""
        for manifest in cls._manifests.values():
            for node in manifest.provided_nodes:
                if role in node.roles:
                    return node.name
            bp = manifest.capability_node_blueprint
            if bp is not None and role in bp.roles:
                return bp.name
        return fallback

    @classmethod
    def collect_dag_static_context(cls, dag_json: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Merge static llm_context contributions from nodes present in a pipeline DAG.

        Used for on-demand Studio actions (e.g. Listen) that need pipeline constants without
        executing the pipeline. Plugins contribute via `BasePlugin.get_static_context(config)`.
        """
        out: Dict[str, Any] = {}
        nodes = (dag_json or {}).get("nodes") or [] if isinstance(dag_json, dict) else []
        for node in nodes:
            if not isinstance(node, dict):
                continue
            data = node.get("data") or {}
            node_type = str(data.get("plugin_type") or "")
            if not node_type:
                continue
            pcls = cls.get_plugin_for_node(node_type)
            if pcls is None:
                continue
            try:
                contrib = pcls.get_static_context(data) or {}
            except Exception as exc:
                logger.debug("Static context hook failed for node %s: %s", node_type, exc)
                continue
            if not isinstance(contrib, dict):
                continue
            for key, val in contrib.items():
                if key == "system_variables" and isinstance(val, dict) and isinstance(out.get(key), dict):
                    out[key].update(val)
                elif key not in out or out[key] in (None, "", {}, []):
                    out[key] = val
        return out

    @classmethod
    def get_capabilities(cls, name: str) -> List[Any]:
        out: List[Any] = []
        for pcls in cls._plugins.values():
            try:
                cap = pcls.get_capability(name)
            except Exception as exc:
                logger.warning("Plugin %s get_capability(%s) failed: %s", pcls.__name__, name, exc)
                continue
            if cap is not None:
                out.append(cap)
        return out

    @classmethod
    def get_templates(cls) -> List[Dict[str, Any]]:
        """Aggregate plugin-contributed starter templates, hiding ones with missing node types."""
        import copy

        out: List[Dict[str, Any]] = []
        seen: set[str] = set()
        for pid in sorted(cls._templates.keys()):
            for tpl in cls._templates[pid]:
                if not isinstance(tpl, dict) or not tpl.get("id"):
                    continue
                tid = str(tpl["id"])
                if tid in seen:
                    continue
                dag = tpl.get("dag_json") or {}
                node_types = {
                    str((n.get("data") or {}).get("plugin_type") or "")
                    for n in (dag.get("nodes") or [])
                    if isinstance(n, dict)
                }
                missing = sorted(nt for nt in node_types if nt and cls.get_node_manifest(nt) is None)
                if missing:
                    logger.info("Hiding template '%s' (missing node types: %s)", tid, ", ".join(missing))
                    continue
                seen.add(tid)
                out.append(copy.deepcopy(tpl))
        return out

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

    @classmethod
    async def collect_chat_turn_metadata(
        cls,
        db: Any,
        *,
        pipeline_id: str,
        session_id: str,
        raw_user_text: str,
    ) -> Dict[str, Any]:
        """Collect optional metadata (e.g. exam_result) for a persisted Studio assistant message."""
        merged: Dict[str, Any] = {}
        for pid, pcls in cls._plugins.items():
            try:
                extra = await pcls.collect_chat_turn_metadata(
                    db,
                    pipeline_id=pipeline_id,
                    session_id=session_id,
                    raw_user_text=raw_user_text,
                )
                if extra:
                    merged.update(extra)
            except Exception as exc:
                logger.debug("Plugin %s collect_chat_turn_metadata failed (non-fatal): %s", pid, exc)
        return merged

    @classmethod
    def validate_node_config(
        cls,
        node_type_id: str,
        config: Dict[str, Any],
        context: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        pcls = cls.get_plugin_for_node(node_type_id)
        if pcls is None:
            return []
        try:
            return list(pcls.validate_node_config(node_type_id, config, context) or [])
        except Exception as exc:
            logger.warning("Plugin %s validate_node_config failed: %s", pcls.__name__, exc)
            return []
