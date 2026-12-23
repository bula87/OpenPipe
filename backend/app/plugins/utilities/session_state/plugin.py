"""Session State Utility Plugin — dual-port structured JSON profile/state store.

- `read_input` → `read_output`: Loads persisted JSON merged over `default_state_json`
  and stamps `llm_context.state` (`{{ state.<key> }}`, `{{ state | tojson }}`).
- `update_input` (terminal sink): Runs a lightweight LLM JSON-patch call after the
  primary LLM reply to update structured state (e.g. Spanish learner CEFR level,
  weak grammar topics, words mastered) without delaying streaming output.
"""
from __future__ import annotations

import json
import logging
import re
from copy import deepcopy
from typing import Any, Dict, Optional

from sqlalchemy import select

from app.core.llm_context import merge_llm_context
from app.core.protocol import PipelineMessage, StreamType, extract_text_data, is_pipeline_error_text
from app.database import AsyncSessionLocal
from app.engine.llm_helper import call_llm_batch
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest

from .models import SessionStateRecord

logger = logging.getLogger(__name__)

_DEFAULT_STATE_JSON = """{
  "level": "beginner",
  "topics_covered": [],
  "weak_areas": [],
  "notes": ""
}"""

_DEFAULT_UPDATE_INSTRUCTIONS = """\
You are a structured JSON state updater.
Given the Current State JSON and the latest USER + ASSISTANT turn, return ONLY a valid JSON object
containing the fields that should be updated or added (or `{}` if nothing changed).
Rules:
- Keep lists concise and deduplicated (max 15 items).
- Only record facts clearly evidenced in the conversation.
- Output strictly valid JSON with no markdown code fences or commentary.
"""

_pending_user_turn: Dict[str, str] = {}


def _deep_merge(dst: Dict[str, Any], src: Dict[str, Any]) -> Dict[str, Any]:
    out = deepcopy(dst)
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = deepcopy(v)
    return out


def _parse_json_object(raw: str) -> Dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        return {}
    # Strip accidental markdown fences
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                parsed = json.loads(m.group(0))
                return parsed if isinstance(parsed, dict) else {}
            except json.JSONDecodeError:
                pass
    return {}


class SessionStatePlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="session_state_utility",
            name="Session State",
            plugin_category="utility",
            icon="sliders",
            description="Dual-port structured JSON state per user/session (e.g. learner profile, mastery level, open tasks).",
            provided_nodes=[
                NodeManifest(
                    node_type_id="session_state",
                    name="Session State",
                    description=(
                        "Wire read_input → read_output before the LLM to expose {{ state.<key> }}, "
                        "and wire the LLM reply into update_input to automatically patch the JSON state after each turn."
                    ),
                    node_class="native",
                    placement="middle",
                    ui_stage="preparing",
                    ui_category="Context",
                    icon="sliders",
                    color="indigo",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "default_state_json": {
                                "type": "string",
                                "title": "Initial Default State (JSON)",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 6, "monospace": True},
                                "default": _DEFAULT_STATE_JSON,
                            },
                            "updater_provider_id": {
                                "type": "string",
                                "title": "State Updater LLM Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                                "description": "Fast/cheap LLM used on update_input to merge new information into the JSON state.",
                            },
                            "failover_provider_id": {
                                "type": "string",
                                "title": "Failover LLM Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "update_instructions": {
                                "type": "string",
                                "title": "State Update Instructions",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 6},
                                "default": _DEFAULT_UPDATE_INSTRUCTIONS,
                            },
                            "reset_state": {
                                "type": "null",
                                "title": "Reset All Session States for Pipeline",
                                "ui:widget": "action_button",
                                "ui:options": {
                                    "icon": "Trash2",
                                    "variant": "danger",
                                    "confirm": True,
                                    "request": {
                                        "method": "POST",
                                        "url": "/api/v1/session-state/reset",
                                        "body_from_context": ["pipeline_id"],
                                    },
                                },
                            },
                        },
                    },
                    io_inputs=[
                        IOPortDecl(id="read_input", label="Read (Pre-LLM)", io_type="text", stream_modes=["batch"], required=False),
                        IOPortDecl(id="update_input", label="Patch (Post-LLM)", io_type="text", stream_modes=["batch"], required=False),
                    ],
                    io_outputs=[
                        IOPortDecl(id="read_output", label="With State", io_type="text", stream_modes=["batch"], required=False),
                    ],
                    provides_llm_context_vars=[
                        LlmContextContribution(
                            namespace="state",
                            tag="{{ state | tojson(indent=2) }}",
                            hint="Full structured Session State JSON.",
                        ),
                        LlmContextContribution(
                            namespace="state",
                            tag="{{ state.level | default('beginner') }}",
                            hint="Access any individual field inside Session State.",
                        ),
                    ],
                ),
            ],
        )

    @classmethod
    def validate_node_config(
        cls,
        node_type_id: str,
        config: dict,
        context: dict,
    ) -> list:
        if node_type_id != "session_state":
            return []
        nid = context.get("node_id")
        raw_edges = context.get("raw_edges") or []
        has_update_wire = any(
            e.get("target") == nid and e.get("targetHandle") == "update_input"
            for e in raw_edges
        )
        if has_update_wire and not str((config or {}).get("updater_provider_id") or "").strip():
            return [{
                "code": "MISSING_AUX_PROVIDER",
                "severity": "warning",
                "message": "Session State has update_input wired — select a State Updater LLM Provider so state updates after each turn.",
            }]
        return []

    async def execute_node(
        self,
        node_type_id: str,
        config: dict,
        input_port_id: str | None,
        input_data: Any,
    ) -> Any:
        if node_type_id != "session_state":
            return input_data
        msg = input_data if isinstance(input_data, PipelineMessage) else PipelineMessage(
            session_id="default", source_node_id="session_state", data=str(input_data)
        )
        if input_port_id == "update_input":
            await self._execute_update(config, msg)
            return {}
        return await self._execute_read(config, msg)

    async def _execute_read(self, config: dict, msg: PipelineMessage) -> dict:
        ctx = dict(msg.context or {})
        pid = str(ctx.get("pipeline_id") or config.get("pipeline_id") or "default")
        sid = str(ctx.get("session_id") or msg.session_id or "default")
        default_state = _parse_json_object(str(config.get("default_state_json") or "{}"))

        user_text = extract_text_data(msg).strip()
        if user_text:
            _pending_user_turn[f"{pid}:{sid}"] = user_text

        stored: Dict[str, Any] = {}
        async with AsyncSessionLocal() as db:
            row = (
                await db.execute(
                    select(SessionStateRecord).where(
                        SessionStateRecord.pipeline_id == pid,
                        SessionStateRecord.session_key == sid,
                    )
                )
            ).scalar_one_or_none()
            if row and isinstance(row.state_json, dict):
                stored = dict(row.state_json)

        merged_state = _deep_merge(default_state, stored)
        new_ctx = merge_llm_context(msg, state=merged_state)
        new_ctx["session_state_user_text"] = user_text
        new_ctx["trace_summary"] = f"keys={list(merged_state.keys())}"
        new_ctx["trace_details"] = {"state": merged_state}
        out = PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "session_state"),
            format=msg.format,
            stream_type=StreamType.NONE,
            data=msg.data,
            context=new_ctx,
        )
        return {"read_output": out}

    async def _execute_update(self, config: dict, msg: PipelineMessage) -> None:
        updater_pid = str(config.get("updater_provider_id") or "").strip()
        if not updater_pid:
            return
        ctx = dict(msg.context or {})
        pid = str(ctx.get("pipeline_id") or config.get("pipeline_id") or "default")
        sid = str(ctx.get("session_id") or msg.session_id or "default")
        assistant_text = extract_text_data(msg).strip()
        if not assistant_text or is_pipeline_error_text(assistant_text):
            return
        user_text = str(
            ctx.get("session_state_user_text")
            or ctx.get("working_memory_user_text")
            or _pending_user_turn.pop(f"{pid}:{sid}", "")
            or ""
        ).strip()

        default_state = _parse_json_object(str(config.get("default_state_json") or "{}"))
        async with AsyncSessionLocal() as db:
            row = (
                await db.execute(
                    select(SessionStateRecord).where(
                        SessionStateRecord.pipeline_id == pid,
                        SessionStateRecord.session_key == sid,
                    )
                )
            ).scalar_one_or_none()
            current_state = _deep_merge(default_state, dict(row.state_json) if row and row.state_json else {})

        instructions = str(config.get("update_instructions") or _DEFAULT_UPDATE_INSTRUCTIONS)
        prompt_input = (
            f"Current State JSON:\n{json.dumps(current_state, ensure_ascii=False, indent=2)}\n\n"
            f"USER: {user_text}\nASSISTANT: {assistant_text}"
        )
        raw_patch = await call_llm_batch(
            primary_provider_id=updater_pid,
            failover_provider_id=config.get("failover_provider_id"),
            system_prompt=instructions,
            user_text=prompt_input,
            temperature=0.0,
            max_tokens=512,
            response_format_mode="json_object",
            session_id=sid,
        )
        patch = _parse_json_object(raw_patch or "")
        if not patch:
            return

        new_state = _deep_merge(current_state, patch)
        async with AsyncSessionLocal() as db:
            row = (
                await db.execute(
                    select(SessionStateRecord).where(
                        SessionStateRecord.pipeline_id == pid,
                        SessionStateRecord.session_key == sid,
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                db.add(SessionStateRecord(pipeline_id=pid, session_key=sid, state_json=new_state))
            else:
                row.state_json = new_state
            await db.commit()

    @classmethod
    async def on_session_cleared(cls, db: Any, session_id: str, pipeline_id: Optional[str] = None) -> None:
        from sqlalchemy import delete

        stmt = delete(SessionStateRecord).where(SessionStateRecord.session_key == session_id)
        if pipeline_id:
            stmt = stmt.where(SessionStateRecord.pipeline_id == pipeline_id)
        await db.execute(stmt)
