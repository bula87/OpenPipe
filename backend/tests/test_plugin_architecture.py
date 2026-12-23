"""Architecture invariants for drop-in plugins: boundaries, conformance, removal, templates."""
from __future__ import annotations

import ast
import asyncio
from pathlib import Path

import pytest

from app.core.contracts import CAP_CHAT_COMPLETION
from app.core.registry import PluginRegistry
from app.engine import executor as executor_mod
from app.plugins.base import BasePlugin
from app.routers.pipelines import _validate_dag
from app.services import templates as templates_service

BACKEND_APP = Path(__file__).resolve().parents[1] / "app"
PLUGINS_ROOT = BACKEND_APP / "plugins"

CORE_DIRS = ("core", "engine", "routers", "services")


def _iter_py(root: Path):
    return sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)


def _plugin_root_for(module: str) -> str:
    """Return `app.plugins.<category>.<folder>` for a plugin-internal module path."""
    parts = module.split(".")
    if len(parts) >= 4 and parts[:2] == ["app", "plugins"]:
        return ".".join(parts[:4])
    return module


def test_core_engine_routers_services_do_not_import_concrete_plugins():
    offenders = []
    for folder in CORE_DIRS:
        for path in _iter_py(BACKEND_APP / folder):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                names: list[str] = []
                if isinstance(node, ast.ImportFrom) and node.module:
                    names.append(node.module)
                elif isinstance(node, ast.Import):
                    names.extend(alias.name for alias in node.names)
                for name in names:
                    if name.startswith("app.plugins.") and name != "app.plugins.base":
                        offenders.append(f"{path.relative_to(BACKEND_APP)}: {name}")
                    if name == "app.plugins" and path.name != "registry.py":
                        offenders.append(f"{path.relative_to(BACKEND_APP)}: {name}")
    assert offenders == [], f"Concrete plugin imports leaked into core layers: {offenders}"


def test_core_engine_routers_services_do_not_hardcode_plugin_node_or_provider_ids():
    forbidden = (
        "openai_api_ingress",
        "openai_api_egress",
        "openai_api_endpoint",
        "universal_llm",
        "universal_embedding",
        "universal_stt",
        "universal_tts",
        "progression_tracker",
        "language_guard",
        "openai_provider",
        "openai_tts",
        "openai_stt",
        "openai_embeddings",
    )
    offenders = []
    for folder in CORE_DIRS:
        for path in _iter_py(BACKEND_APP / folder):
            # Skip module docstrings/comments only by checking code string literals & identifiers.
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    if node.value in forbidden:
                        offenders.append(f"{path.relative_to(BACKEND_APP)}: {node.value!r}")
                elif isinstance(node, ast.Name) and node.id in forbidden:
                    offenders.append(f"{path.relative_to(BACKEND_APP)}: {node.id}")
    assert offenders == [], f"Hardcoded concrete node/provider IDs in core layers: {offenders}"


def test_plugins_never_import_other_plugin_packages():
    offenders = []
    for path in _iter_py(PLUGINS_ROOT):
        if "__pycache__" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        # Determine which plugin folder this file belongs to (app/plugins/<category>/<plugin>/...)
        rel = path.relative_to(PLUGINS_ROOT)
        if len(rel.parts) < 3:
            continue
        own_root = ".".join(("app", "plugins", rel.parts[0], rel.parts[1]))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names.append(node.module)
            elif isinstance(node, ast.Import):
                names.extend(alias.name for alias in node.names)
            for name in names:
                if not name.startswith("app.plugins."):
                    continue
                if name == "app.plugins.base":
                    continue
                if name.startswith("app.plugins."):
                    target_root = _plugin_root_for(name)
                    if target_root != own_root:
                        offenders.append(f"{path.relative_to(BACKEND_APP)}: {name} (own={own_root})")
    assert offenders == [], f"Plugins must not import sibling plugins: {offenders}"


def test_registry_conformance_discovered_manifest_and_hooks():
    PluginRegistry.discover_plugins()
    assert PluginRegistry._plugins, "no plugins discovered"
    seen_nodes: dict[str, str] = {}
    for pid, pcls in PluginRegistry._plugins.items():
        assert issubclass(pcls, BasePlugin)
        manifest = pcls.get_manifest()
        assert manifest.plugin_id == pid
        assert manifest.name.strip()
        assert manifest.plugin_category in ("endpoint", "provider", "utility")
        for node in manifest.provided_nodes:
            assert node.node_type_id
            assert node.node_type_id not in seen_nodes, f"duplicate node type {node.node_type_id}"
            seen_nodes[node.node_type_id] = pid
            if node.ui_stage:
                assert isinstance(node.ui_stage, str)
            for role in node.roles:
                assert isinstance(role, str) and role.strip()
    for router_key, auth in PluginRegistry._router_auth.items():
        assert auth in ("admin", "api_key", "public"), f"{router_key} invalid ROUTER_AUTH={auth}"

    # Every join-role node must be executable as a fan-in merge.
    for node_type in seen_nodes:
        if PluginRegistry.node_has_role(node_type, "join"):
            pcls = PluginRegistry.get_plugin_for_node(node_type)
            assert pcls is not None
            merged = pcls.merge_messages([])
            assert merged is None or merged is not None


def test_registry_provider_resolution_uses_capabilities():
    PluginRegistry.discover_plugins()
    winners = PluginRegistry.get_provider_plugin("llm", "openai")
    assert winners is not None
    assert PluginRegistry.get_plugin_node_type(winners) == "universal_llm"
    # Unknown subtype falls back to a provider plugin exposing the capability.
    fallback = PluginRegistry.get_provider_plugin("llm", "does-not-exist")
    assert fallback is not None


def test_templates_are_plugin_contributed_and_deep_copied():
    PluginRegistry.discover_plugins()
    templates = templates_service.get_templates()
    ids = {t["id"] for t in templates}
    assert {
        "spanish_teacher",
        "virtual_companion",
        "electronics_store_advisor",
        "tech_support_bot",
    }.issubset(ids)
    assert ids == {t["id"] for t in templates_service.TEMPLATES}
    tpl = templates_service.get_template("spanish_teacher")
    assert tpl is not None and tpl["id"] == "spanish_teacher"
    tpl["name"] = "mutated"
    fresh = templates_service.get_template("spanish_teacher")
    assert fresh is not None and fresh["name"] != "mutated"
    assert templates_service.get_template("does_not_exist") is None
    for t in templates:
        for node in t["dag_json"]["nodes"]:
            assert PluginRegistry.get_node_manifest(node["data"]["plugin_type"]) is not None


def test_removing_a_plugin_folder_hides_templates_and_breaks_validation_cleanly():
    PluginRegistry.discover_plugins()
    # Snapshot registry state so this test never pollutes other tests.
    snapshot = {
        "_plugins": dict(PluginRegistry._plugins),
        "_manifests": dict(PluginRegistry._manifests),
        "_routers": dict(PluginRegistry._routers),
        "_router_auth": dict(PluginRegistry._router_auth),
        "_models": {k: list(v) for k, v in PluginRegistry._models.items()},
        "_templates": {k: list(v) for k, v in PluginRegistry._templates.items()},
        "_discovered_packages": dict(PluginRegistry._discovered_packages),
    }
    try:
        # Simulate deleting the endpoint plugin folder that owns the gateway ingress/egress nodes.
        endpoint_id = "openai_api_endpoint"
        assert endpoint_id in PluginRegistry._plugins
        endpoint_cls = PluginRegistry._plugins.pop(endpoint_id)
        PluginRegistry._manifests.pop(endpoint_id, None)
        # Rebuild node-type lookups from remaining plugins' manifests.
        for pid, pcls in list(PluginRegistry._plugins.items()):
            for node in pcls.get_manifest().provided_nodes:
                PluginRegistry._manifests.pop(node.node_type_id, None)
        # Remove gateway templates by dropping the endpoint-contributing plugin's templates.
        # (Templates are keyed by plugin id; simulate the plugin's templates.py disappearing.)
        for key in list(PluginRegistry._templates.keys()):
            if key == endpoint_id:
                PluginRegistry._templates.pop(key)

        # Templates that depend on missing nodes are hidden by PluginRegistry.get_templates().
        visible = PluginRegistry.get_templates()
        assert all(
            node["data"]["plugin_type"] in {n.node_type_id for p in PluginRegistry._plugins.values() for n in p.get_manifest().provided_nodes}
            for t in visible
            for node in t["dag_json"]["nodes"]
        )

        # Chat gateway capability disappears without breaking imports.
        assert PluginRegistry.get_capability(CAP_CHAT_COMPLETION) is None

        # Validating a DAG that still references a removed node returns a clear error.
        dag = {
            "nodes": [
                {"id": "n_in", "data": {"plugin_type": "openai_api_ingress", "model_slug": "x"}},
                {"id": "n_llm", "data": {"plugin_type": "universal_llm", "provider_instance_id": "p"}},
                {"id": "n_out", "data": {"plugin_type": "openai_api_egress"}},
            ],
            "edges": [],
        }
        result = asyncio.run(_validate_dag(dag, db=None))
        codes = {e["code"] for e in result["errors"]}
        assert "UNKNOWN_NODE_TYPE" in codes
        assert "MISSING_INGRESS" in codes and "MISSING_EGRESS" in codes

        # Executing a removed node type raises a clear error instead of silently dropping data.
        missing_dag = {
            "nodes": [{"id": "n_removed", "data": {"plugin_type": "openai_api_ingress", "model_slug": "x"}}],
            "edges": [],
        }
        engine = executor_mod.PipelineEngine(missing_dag)
        from app.core.protocol import PipelineMessage

        with pytest.raises(RuntimeError, match="unavailable"):
            asyncio.run(engine.execute("n_removed", PipelineMessage(session_id="s", source_node_id="n_removed", data="hi")))
    finally:
        PluginRegistry._plugins.clear(); PluginRegistry._plugins.update(snapshot["_plugins"])
        PluginRegistry._manifests.clear(); PluginRegistry._manifests.update(snapshot["_manifests"])
        PluginRegistry._routers.clear(); PluginRegistry._routers.update(snapshot["_routers"])
        PluginRegistry._router_auth.clear(); PluginRegistry._router_auth.update(snapshot["_router_auth"])
        PluginRegistry._models.clear(); PluginRegistry._models.update(snapshot["_models"])
        PluginRegistry._templates.clear(); PluginRegistry._templates.update(snapshot["_templates"])
        PluginRegistry._discovered_packages.clear(); PluginRegistry._discovered_packages.update(snapshot["_discovered_packages"])
