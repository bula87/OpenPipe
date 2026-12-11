"""Tests for self-contained plugin locales/*.json auto-discovery and completeness."""
from __future__ import annotations

from app.core.registry import PluginRegistry


def test_all_builtin_plugins_have_complete_pl_and_es_locales():
    resp = PluginRegistry.get_manifests_response()
    assert len(resp.plugins) >= 23
    assert len(resp.nodes) >= 27

    for node in resp.nodes:
        # English defaults remain intact on the manifest itself
        assert node.name
        assert node.ui_category

        for lang in ("pl", "es"):
            assert lang in node.i18n, f"Node '{node.node_type_id}' missing '{lang}' locale"
            tr = node.i18n[lang]
            assert tr.name, f"Node '{node.node_type_id}' missing '{lang}' name"
            assert tr.description, f"Node '{node.node_type_id}' missing '{lang}' description"
            assert tr.ui_category, f"Node '{node.node_type_id}' missing '{lang}' ui_category"

            for port in list(node.io_inputs) + list(node.io_outputs):
                assert tr.ports.get(port.id), f"Node '{node.node_type_id}' missing '{lang}' port '{port.id}'"

            props = (node.config_schema or {}).get("properties") or {}
            for field_key in props:
                ft = tr.fields.get(field_key)
                assert ft is not None and ft.title, (
                    f"Node '{node.node_type_id}' missing '{lang}' field title for '{field_key}'"
                )


def test_manifests_api_includes_plugin_i18n(client):
    r = client.get("/api/plugins/manifests")
    assert r.status_code == 200
    data = r.json()
    wm = next(n for n in data["nodes"] if n["node_type_id"] == "working_memory")
    assert wm["name"] == "Working Memory"
    assert wm["i18n"]["pl"]["name"] == "Pamięć robocza"
    assert wm["i18n"]["es"]["name"] == "Memoria de trabajo"
    assert wm["i18n"]["pl"]["ports"]["updater_input"] == "Zapis (po LLM)"
