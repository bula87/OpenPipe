"""User Settings & Organic Onboarding Utility Plugin.

Allows pipeline authors to define per-session user preferences (e.g. native_language,
ignore_accents, learning_goal, currency, device). Missing required fields are asked
organically by the LLM, extracted pre-LLM with zero 1-turn lag, and exposed to all
downstream nodes (Persona, Progression, Exams, Language Guard, System Prompt) as
`{{ user_settings.<key> }}`.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select

from app.core.llm_context import merge_llm_context
from app.core.protocol import PipelineMessage, StreamType, extract_text_data
from app.database import AsyncSessionLocal
from app.engine.llm_helper import call_llm_batch
from app.plugins.base import BasePlugin
from app.schemas.plugin import IOPortDecl, LlmContextContribution, NodeManifest, PluginManifest

from .models import UserSettingsRecord

logger = logging.getLogger(__name__)

DEFAULT_FIELDS_JSON = json.dumps(
    [
        {
            "key": "native_language",
            "label": "Main Language (Explanations)",
            "type": "select",
            "options": ["English", "Polish", "German", "French", "Ukrainian", "Italian", "Portuguese"],
            "default": "",
            "required": True,
            "ask_prompt": "Warmly ask what main language they prefer for explanations (e.g. English, Polish, German).",
        },
        {
            "key": "ignore_accents",
            "label": "Ignore accents & ¿? punctuation",
            "type": "boolean",
            "default": True,
            "required": False,
            "ask_prompt": "",
        },
        {
            "key": "learning_goal",
            "label": "Learning Goal",
            "type": "text",
            "default": "",
            "required": False,
            "ask_prompt": "Optionally ask what motivates them (travel, work, everyday conversation).",
        },
    ],
    indent=2,
)

# Canonical language name + ISO-639-1 code + multilingual patterns for instant deterministic extraction
_LANGUAGE_PATTERNS: List[Tuple[str, str, re.Pattern[str]]] = [
    ("Polish", "pl", re.compile(r"\b(?:polish|polsku|polski|polskim|po\s+polsku|język\s+polski|jezyk\s+polski)\b", re.I)),
    ("English", "en", re.compile(r"\b(?:english|angielsku|angielski|po\s+angielsku|inglés|ingles|englisch)\b", re.I)),
    ("German", "de", re.compile(r"\b(?:german|deutsch|niemiecku|niemiecki|alemán|aleman)\b", re.I)),
    ("French", "fr", re.compile(r"\b(?:french|français|francais|francusku|francuski|francés|frances)\b", re.I)),
    ("Ukrainian", "uk", re.compile(r"\b(?:ukrainian|українськ\w*|ukraińsku|ukraiński|ukrainsku|ukrainski)\b", re.I)),
    ("Italian", "it", re.compile(r"\b(?:italian|italiano|włosku|włoski|wlosku|wloski)\b", re.I)),
    ("Portuguese", "pt", re.compile(r"\b(?:portuguese|português|portugues|portugalsku|portugalski)\b", re.I)),
    ("Japanese", "ja", re.compile(r"\b(?:japanese|japońsku|japoński|日本語)\b", re.I)),
    ("Korean", "ko", re.compile(r"\b(?:korean|koreańsku|koreański|한국어)\b", re.I)),
    ("Chinese", "zh", re.compile(r"\b(?:chinese|mandarin|chińsku|chiński|中文)\b", re.I)),
]

_PREF_CHANGE_HINT_RE = re.compile(
    r"\b(?:switch|change|use|prefer|speak|explain|zmień|zmien|przejdź|przejdz|wolę|wole|mów|mow|tłumacz|tlumacz|"
    r"po\s+polsku|po\s+angielsku|in\s+polish|in\s+english|in\s+german|in\s+french|accents|akcent\w*|settings|ustawieni\w*)\b",
    re.I,
)


def language_name_to_code(name: str) -> str:
    low = (name or "").strip().lower()
    if not low:
        return ""
    if len(low) == 2:
        return low
    for canon, code, pat in _LANGUAGE_PATTERNS:
        if low == canon.lower() or pat.search(low):
            return code
    return ""


def parse_fields_schema(raw: Any) -> List[Dict[str, Any]]:
    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            items = parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            items = []
    else:
        items = json.loads(DEFAULT_FIELDS_JSON)

    out: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "").strip()
        if not key:
            continue
        ftype = str(item.get("type") or "text").strip().lower()
        if ftype not in ("select", "text", "boolean"):
            ftype = "text"
        out.append(
            {
                "key": key,
                "label": str(item.get("label") or key).strip(),
                "type": ftype,
                "options": [str(o).strip() for o in (item.get("options") or []) if str(o).strip()],
                "default": item.get("default", False if ftype == "boolean" else ""),
                "required": bool(item.get("required", False)),
                "ask_prompt": str(item.get("ask_prompt") or "").strip(),
            }
        )
    return out


def compute_missing_required(fields: List[Dict[str, Any]], values: Dict[str, Any]) -> List[Dict[str, Any]]:
    missing: List[Dict[str, Any]] = []
    for f in fields:
        if not f.get("required"):
            continue
        val = values.get(f["key"])
        if f["type"] == "boolean":
            if val is None:
                missing.append(f)
        else:
            if val is None or str(val).strip() == "":
                missing.append(f)
    return missing


def _deterministic_extract(user_text: str, fields: List[Dict[str, Any]], current: Dict[str, Any]) -> Dict[str, Any]:
    """Zero-latency deterministic extractor for language & accent preferences."""
    text = (user_text or "").strip()
    if not text:
        return {}
    updates: Dict[str, Any] = {}
    field_map = {f["key"]: f for f in fields}

    # 1. Language field detection (native_language / explanation_language / language)
    for lang_key in ("native_language", "explanation_language", "language"):
        if lang_key not in field_map:
            continue
        # Only match when either missing OR user explicitly mentions switching/using a language
        missing_now = not str(current.get(lang_key) or "").strip()
        explicit_lang_mention = bool(_PREF_CHANGE_HINT_RE.search(text)) or len(text.split()) <= 6
        if missing_now or explicit_lang_mention:
            for canon, _code, pat in _LANGUAGE_PATTERNS:
                if pat.search(text):
                    # Avoid false positive if user only says "learn Spanish" — Spanish isn't in _LANGUAGE_PATTERNS
                    updates[lang_key] = canon
                    break

    # 2. Ignore accents toggle
    if "ignore_accents" in field_map:
        if re.search(r"\b(?:strict(?:ly)?\s+check\s+accents|check\s+my\s+accents|sprawdzaj\s+akcenty)\b", text, re.I):
            updates["ignore_accents"] = False
        elif re.search(r"\b(?:ignore\s+accents|ignoruj\s+akcenty|no\s+accents\s+on\s+keyboard)\b", text, re.I):
            updates["ignore_accents"] = True

    return updates


def _parse_json_object(raw: str) -> Dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        return {}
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


async def _llm_extract_settings(
    *,
    provider_id: str,
    failover_provider_id: Optional[str],
    user_text: str,
    fields: List[Dict[str, Any]],
    current: Dict[str, Any],
    custom_instructions: str,
) -> Dict[str, Any]:
    schema_lines = []
    for f in fields:
        opts = f" options={f['options']}" if f["options"] else ""
        schema_lines.append(f"- {f['key']} ({f['type']}{opts}): {f['label']}")

    sys_prompt = (
        "You extract explicit user preference/setting values from a single user message.\n"
        "Return STRICT JSON ONLY containing ONLY keys clearly stated or requested by the user (or {} if none).\n"
        "Rules:\n"
        "- Never invent or guess values the user did not state.\n"
        "- For language fields, normalize to the canonical English language name (e.g. 'Polish', 'English', 'German', 'French').\n"
        "- Do NOT confuse the language the user wants to LEARN (e.g. Spanish) with their native/explanation language!\n"
        + (f"- Additional instructions: {custom_instructions}\n" if custom_instructions else "")
    )
    payload = (
        f"FIELDS SCHEMA:\n" + "\n".join(schema_lines) + "\n\n"
        f"CURRENT VALUES:\n{json.dumps(current, ensure_ascii=False)}\n\n"
        f"USER MESSAGE:\n{user_text}"
    )
    try:
        raw = (
            await call_llm_batch(
                primary_provider_id=provider_id,
                failover_provider_id=failover_provider_id,
                system_prompt=sys_prompt,
                user_text=payload,
                temperature=0.0,
                max_tokens=220,
                response_format_mode="json_object",
            )
            or ""
        )
        parsed = _parse_json_object(raw)
        valid_keys = {f["key"]: f for f in fields}
        cleaned: Dict[str, Any] = {}
        for k, v in parsed.items():
            if k not in valid_keys or v is None:
                continue
            f = valid_keys[k]
            if f["type"] == "boolean":
                if isinstance(v, bool):
                    cleaned[k] = v
                elif isinstance(v, str) and v.strip().lower() in ("true", "yes", "1"):
                    cleaned[k] = True
                elif isinstance(v, str) and v.strip().lower() in ("false", "no", "0"):
                    cleaned[k] = False
            else:
                s = str(v).strip()
                if s:
                    cleaned[k] = s
        return cleaned
    except Exception as exc:
        logger.warning("UserSettings LLM extraction failed: %s", exc)
        return {}


class UserSettingsPlugin(BasePlugin):
    @classmethod
    def get_manifest(cls) -> PluginManifest:
        return PluginManifest(
            plugin_id="user_settings_utility",
            name="User Settings & Onboarding",
            plugin_category="utility",
            icon="user-cog",
            description=(
                "Collects per-session user preferences (e.g. main explanation language, accent tolerance, goals) "
                "organically in conversation or via UI, and exposes {{ user_settings.<key> }} to downstream nodes."
            ),
            provided_nodes=[
                NodeManifest(
                    node_type_id="user_settings",
                    name="User Settings & Onboarding",
                    description=(
                        "Wire before Role/Persona and Progression to collect user preferences organically "
                        "and dynamically populate {{ user_settings.<key> }} across Persona, Progression, Exams, and Guards."
                    ),
                    node_class="native",
                    placement="middle",
                    ui_category="Context",
                    icon="user-cog",
                    color="violet",
                    config_schema={
                        "type": "object",
                        "properties": {
                            "fields_json": {
                                "type": "string",
                                "title": "User Settings Schema (JSON)",
                                "ui:widget": "textarea",
                                "ui:options": {"rows": 10, "monospace": True},
                                "default": DEFAULT_FIELDS_JSON,
                                "description": "Array of field definitions: key, label, type (select|text|boolean), options, default, required, ask_prompt.",
                            },
                            "extractor_provider_id": {
                                "type": "string",
                                "title": "Preference Extractor LLM Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                                "description": "Optional fast LLM to extract custom fields organically. Common languages (Polish, English, German, etc.) are also detected instantly without an LLM.",
                            },
                            "failover_provider_id": {
                                "type": "string",
                                "title": "Extractor Failover Provider (optional)",
                                "ui:widget": "capability_instance_selector",
                                "target_capability": "llm",
                            },
                            "extraction_instructions": {
                                "type": "string",
                                "title": "Custom Extraction Hint (optional)",
                                "default": "",
                            },
                            "reset_settings": {
                                "type": "null",
                                "title": "Reset All User Settings for Pipeline",
                                "ui:widget": "action_button",
                                "ui:options": {
                                    "icon": "Trash2",
                                    "variant": "danger",
                                    "confirm": True,
                                    "request": {
                                        "method": "POST",
                                        "url": "/api/v1/user-settings/reset",
                                        "body_from_context": ["pipeline_id"],
                                    },
                                },
                            },
                        },
                    },
                    io_inputs=[
                        IOPortDecl(id="read_input", label="Input", io_type="text", stream_modes=["batch"], required=True),
                    ],
                    io_outputs=[
                        IOPortDecl(id="read_output", label="With Settings", io_type="text", stream_modes=["batch"], required=True),
                    ],
                    provides_llm_context_vars=[
                        LlmContextContribution(
                            namespace="user_settings",
                            tag="{{ user_settings.native_language }}",
                            hint="User's chosen main explanation language (e.g. Polish, English).",
                        ),
                        LlmContextContribution(
                            namespace="user_settings",
                            tag="{{ user_settings.ignore_accents }}",
                            hint="Boolean flag indicating whether to ignore missing accents/¿? punctuation.",
                        ),
                        LlmContextContribution(
                            namespace="user_settings",
                            tag="{{ user_settings.summary_block }}",
                            hint="Formatted Markdown summary of all collected user settings and any onboarding prompt.",
                        ),
                        LlmContextContribution(
                            namespace="user_settings",
                            tag="{{ user_settings.directive }}",
                            hint="High-priority organic onboarding prompt when required settings are still missing.",
                        ),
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
        if node_type_id != "user_settings":
            return input_data

        msg = (
            input_data
            if isinstance(input_data, PipelineMessage)
            else PipelineMessage(session_id="default", source_node_id="user_settings", data=str(input_data))
        )
        ctx = dict(msg.context or {})
        pid = str(ctx.get("pipeline_id") or config.get("pipeline_id") or "default")
        sid = str(ctx.get("session_id") or msg.session_id or "default")
        user_text = extract_text_data(msg).strip()

        fields = parse_fields_schema(config.get("fields_json"))
        defaults = {f["key"]: f["default"] for f in fields}

        async with AsyncSessionLocal() as db:
            row = (
                await db.execute(
                    select(UserSettingsRecord).where(
                        UserSettingsRecord.pipeline_id == pid,
                        UserSettingsRecord.session_key == sid,
                    )
                )
            ).scalar_one_or_none()

            stored = dict(row.settings_json or {}) if row else {}
            merged = {**defaults, **stored}

            missing_before = compute_missing_required(fields, merged)
            changed = False

            # Pre-LLM extraction so downstream Persona/Progression get updated values on the SAME turn
            if user_text:
                det_updates = _deterministic_extract(user_text, fields, merged)
                if det_updates:
                    merged.update(det_updates)
                    changed = True

                # Run optional LLM extraction if required fields are still missing or user signaled preference change
                extractor_pid = str(config.get("extractor_provider_id") or "").strip()
                still_missing = compute_missing_required(fields, merged)
                should_call_llm = bool(extractor_pid) and (
                    bool(still_missing) or bool(_PREF_CHANGE_HINT_RE.search(user_text))
                )
                if should_call_llm:
                    llm_updates = await _llm_extract_settings(
                        provider_id=extractor_pid,
                        failover_provider_id=str(config.get("failover_provider_id") or "").strip() or None,
                        user_text=user_text,
                        fields=fields,
                        current=merged,
                        custom_instructions=str(config.get("extraction_instructions") or ""),
                    )
                    if llm_updates:
                        # Do not let LLM overwrite a deterministic language match on the same turn
                        for k, v in llm_updates.items():
                            if k not in det_updates:
                                merged[k] = v
                                changed = True

            missing_after = compute_missing_required(fields, merged)
            onboarding_complete = len(missing_after) == 0

            if row is None:
                row = UserSettingsRecord(
                    pipeline_id=pid,
                    session_key=sid,
                    settings_json=merged,
                    onboarding_complete=onboarding_complete,
                )
                db.add(row)
                await db.commit()
            elif changed or row.onboarding_complete != onboarding_complete:
                row.settings_json = merged
                row.onboarding_complete = onboarding_complete
                await db.commit()

        # Build llm_context.user_settings payload
        directive = ""
        if missing_after:
            ask_items = []
            for f in missing_after:
                hint = f["ask_prompt"] or f"Ask the user for their {f['label']}."
                opts = f" (options: {', '.join(f['options'])})" if f["options"] else ""
                ask_items.append(f"- {f['label']}{opts}: {hint}")
            directive = (
                "ORGANIC USER SETTINGS ONBOARDING (REQUIRED BEFORE STARTING LESSON/TESTS): "
                "Greet the user warmly in the language they wrote to you and ask naturally for:\n"
                + "\n".join(ask_items)
                + "\nKeep it brief and friendly!"
            )

        summary_lines = ["# USER SETTINGS & PREFERENCES"]
        for f in fields:
            val = merged.get(f["key"])
            if val is not None and str(val).strip() != "":
                summary_lines.append(f"- {f['label']} (`{f['key']}`): {val}")
        if directive:
            summary_lines.append("")
            summary_lines.append(directive)

        us_ctx: Dict[str, Any] = dict(merged)
        if merged.get("native_language"):
            us_ctx["native_language_code"] = language_name_to_code(str(merged["native_language"]))
        us_ctx["onboarding_pending"] = not onboarding_complete
        us_ctx["missing_required"] = [f["key"] for f in missing_after]
        us_ctx["directive"] = directive
        us_ctx["summary_block"] = "\n".join(summary_lines) if len(summary_lines) > 1 else ""

        new_ctx = merge_llm_context(msg, user_settings=us_ctx)
        status_note = (
            f"onboarding pending ({', '.join(f['key'] for f in missing_after)})"
            if missing_after
            else ", ".join(f"{k}={v}" for k, v in merged.items() if v not in ("", None))
        )
        new_ctx["trace_summary"] = status_note or "ready"

        out = PipelineMessage(
            session_id=msg.session_id,
            source_node_id=config.get("node_id", "user_settings"),
            format=msg.format,
            stream_type=StreamType.NONE,
            data=msg.data,
            context=new_ctx,
        )
        return {"read_output": out}

    @classmethod
    async def on_session_cleared(cls, db: Any, session_id: str, pipeline_id: Optional[str] = None) -> None:
        from sqlalchemy import delete

        stmt = delete(UserSettingsRecord).where(UserSettingsRecord.session_key == session_id)
        if pipeline_id:
            stmt = stmt.where(UserSettingsRecord.pipeline_id == pipeline_id)
        await db.execute(stmt)
