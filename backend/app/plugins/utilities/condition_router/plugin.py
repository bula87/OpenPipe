"""Condition / Intent Router Utility Plugin — multi-port selective branching."""
from __future__ import annotations

import re
from typing import Any

from app.core.llm_context import read_llm_context
from app.core.llm_prompt import eval_jinja_condition
from app.core.protocol import PipelineMessage, extract_text_data
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, NodeManifest, PluginManifest


def _rule_matches(rule: str, match_mode: str, msg: PipelineMessage) -> bool:
    expr = (rule or "").strip()
    if not expr:
        return False
    ctx = msg.context or {}
    ns = read_llm_context(msg)
    if match_mode == "intent":
        intent = str(ctx.get("intent") or (ns.get("routing") or {}).get("intent") or "").strip().lower()
        targets = {x.strip().lower() for x in expr.split(",") if x.strip()}
        return intent in targets
    if match_mode == "mood":
        mood = str(ctx.get("mood") or (ns.get("affective") or {}).get("user_mood") or "").strip().lower()
        targets = {x.strip().lower() for x in expr.split(",") if x.strip()}
        return mood in targets
    if match_mode == "progression_stage":
        stage_id = str(ctx.get("progression_stage") or (ns.get("progression") or {}).get("stage_id") or "").strip().lower()
        targets = {x.strip().lower() for x in expr.split(",") if x.strip()}
        return stage_id in targets
    if match_mode == "progression_phase":
        phase = str(ctx.get("progression_phase") or (ns.get("progression") or {}).get("phase") or "").strip().lower()
        targets = {x.strip().lower() for x in expr.split(",") if x.strip()}
        return phase in targets
    if match_mode == "progression_step_mode":
        smode = str(ctx.get("progression_step_mode") or (ns.get("progression") or {}).get("active_step_mode") or "").strip().lower()
        targets = {x.strip().lower() for x in expr.split(",") if x.strip()}
        return smode in targets
    if match_mode == "regex":
        text = extract_text_data(msg)
        try:
            return re.search(expr, text, re.IGNORECASE) is not None
        except re.error:
            return False
    if match_mode == "jinja":
        return eval_jinja_condition(expr, msg)
    return False


class ConditionRouterPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="condition_router_utility",
            name="Condition / Intent Router",
            plugin_category="utility",
            icon="git-branch",
            description="Routes messages selectively to route_1, route_2, route_3, or default based on intent, mood, regex, or Jinja expression.",
            provided_nodes=[
                NodeManifest(
                    node_type_id="condition_router",
                    name="Condition / Intent Router",
                    description=(
                        "Evaluates Route 1 → Route 2 → Route 3 in order and emits ONLY on the first matching output port "
                        "(falling back to Default). Pair with Intent Extractor to send grammar questions, quizzes, and chat down different branches."
                    ),
                    node_class="native",
                    placement="middle",
                    ui_category="Routing & Flow",
                    icon="git-branch",
                    color="orange",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "match_mode": {
                                "type": "string",
                                "title": "Match Mode",
                                "enum": ["intent", "mood", "progression_stage", "progression_phase", "progression_step_mode", "regex", "jinja"],
                                "enumNames": [
                                    "Intent label (comma-separated, e.g. grammar,vocabulary)",
                                    "Mood label (comma-separated)",
                                    "Progression stage ID (comma-separated, e.g. A1,A2)",
                                    "Progression phase (active, test_ready, test_proposed, test_in_progress)",
                                    "Progression step mode (teaching vs checking)",
                                    "Regex against user text",
                                    "Jinja2 boolean expression (e.g. progression.readiness_score >= 80)",
                                ],
                                "default": "intent",
                            },
                            "route_1_rule": {
                                "type": "string",
                                "title": "Route 1 Condition",
                                "default": "grammar",
                                "placeholder": "grammar,explanation",
                            },
                            "route_2_rule": {
                                "type": "string",
                                "title": "Route 2 Condition",
                                "default": "quiz",
                                "placeholder": "quiz,exercise",
                            },
                            "route_3_rule": {
                                "type": "string",
                                "title": "Route 3 Condition",
                                "default": "",
                                "placeholder": "optional",
                            },
                        },
                    },
                    io_inputs=[
                        IOPortDecl(id="text_input", label="Input", io_type="text", stream_modes=["batch"], required=True),
                    ],
                    io_outputs=[
                        IOPortDecl(id="route_1", label="Route 1", io_type="text", stream_modes=["batch"], required=False),
                        IOPortDecl(id="route_2", label="Route 2", io_type="text", stream_modes=["batch"], required=False),
                        IOPortDecl(id="route_3", label="Route 3", io_type="text", stream_modes=["batch"], required=False),
                        IOPortDecl(id="default", label="Default", io_type="text", stream_modes=["batch"], required=False),
                    ],
                ),
            ],
        )

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "condition_router":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="condition_router", data=str(input_data)
        )
        mode = str(config.get("match_mode") or "intent")
        chosen = "default"
        for port_id, key in (("route_1", "route_1_rule"), ("route_2", "route_2_rule"), ("route_3", "route_3_rule")):
            if _rule_matches(str(config.get(key) or ""), mode, msg):
                chosen = port_id
                break

        out_ctx = {**(msg.context or {}), "routed_port": chosen, "trace_summary": f"routed → {chosen} (mode={mode})"}
        out = PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "condition_router"),
            format=msg.format,
            stream_type=msg.stream_type,
            data=msg.data,
            context=out_ctx,
        )
        return {chosen: out}
