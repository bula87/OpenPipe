"""Generic OpenAI-compatible provider probing helpers.

Provider plugins own their connectivity-test / model-discovery hooks; these helpers hold the
shared HTTP mechanics (SSRF-safe client, model ID extraction, WAV ping payload) so plugin
folders stay small while core does not hardcode concrete provider plugin IDs.
"""
from __future__ import annotations

import io
import wave
from typing import Any, Dict, List

import httpx

from app.core.outbound_http import make_safe_async_client
from app.core.security import validate_outbound_url


def extract_model_ids(payload: Any) -> List[str]:
    """Extract sorted, unique model IDs from OpenAI, Ollama, or plain-list payloads."""
    if payload is None:
        return []

    raw_items: Any = None
    if isinstance(payload, list):
        raw_items = payload
    elif isinstance(payload, dict):
        for key in ("data", "models", "items", "result"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                raw_items = candidate
                break

    if not isinstance(raw_items, list):
        return []

    seen: set[str] = set()
    models: List[str] = []
    for item in raw_items:
        model_id = ""
        if isinstance(item, str):
            model_id = item.strip()
        elif isinstance(item, dict):
            val = item.get("id") or item.get("name") or item.get("model")
            if isinstance(val, str):
                model_id = val.strip()
        if model_id and model_id not in seen:
            seen.add(model_id)
            models.append(model_id)

    models.sort(key=lambda s: s.lower())
    return models


def format_http_error_detail(body_json: Any) -> str:
    """Format a human-friendly error suffix from an upstream error JSON body."""
    detail = ""
    if isinstance(body_json, dict):
        err_obj = body_json.get("error")
        if isinstance(err_obj, dict) and err_obj.get("message"):
            detail = f" — {err_obj['message']}"
        elif isinstance(err_obj, str):
            detail = f" — {err_obj}"
        elif body_json.get("message"):
            detail = f" — {body_json['message']}"
        elif body_json.get("detail"):
            detail = f" — {body_json['detail']}"
    return detail


async def fetch_models_from_upstream(base_url: str, api_key: str) -> Dict[str, Any]:
    """Probe an OpenAI-compatible `<base_url>/models` endpoint."""
    base_url = (base_url or "").strip().rstrip("/")
    api_key = (api_key or "").strip()

    if not base_url or not (base_url.startswith("http://") or base_url.startswith("https://")):
        return {
            "ok": False,
            "models": [],
            "message": "Base URL must start with http:// or https://",
        }

    url = f"{base_url}/models"
    try:
        validate_outbound_url(url)
    except ValueError as exc:
        return {
            "ok": False,
            "models": [],
            "message": f"URL blocked by security policy: {exc}",
        }

    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        async with make_safe_async_client(timeout=12.0) as client:
            resp = await client.get(url, headers=headers)
            resp.raise_for_status()
            if not resp.content or not resp.content.strip():
                return {
                    "ok": True,
                    "models": [],
                    "message": "Provider returned an empty response. You can enter a model name manually.",
                }
            try:
                payload = resp.json()
            except ValueError:
                return {
                    "ok": True,
                    "models": [],
                    "message": "Provider returned non-JSON data. You can enter a model name manually.",
                }
            models = extract_model_ids(payload)
            if not models:
                return {
                    "ok": True,
                    "models": [],
                    "message": "No models were returned by this endpoint. You can enter a model name manually.",
                }
            return {
                "ok": True,
                "models": models,
                "message": f"Found {len(models)} model{'s' if len(models) != 1 else ''}",
            }
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        detail = ""
        try:
            detail = format_http_error_detail(exc.response.json())
        except Exception:
            pass
        return {
            "ok": False,
            "models": [],
            "message": f"HTTP {code} from /models{detail}. You can still enter a model name manually.",
        }
    except httpx.TimeoutException:
        return {
            "ok": False,
            "models": [],
            "message": "Request timed out while fetching models. You can still enter a model name manually.",
        }
    except Exception as exc:
        return {
            "ok": False,
            "models": [],
            "message": f"Could not fetch models ({exc}). You can still enter a model name manually.",
        }


def make_tiny_silence_wav(duration_sec: float = 0.2, sample_rate: int = 16000) -> bytes:
    """Return a small silent PCM WAV used as a connectivity probe for STT providers."""
    buf = io.BytesIO()
    n_frames = max(160, int(duration_sec * sample_rate))
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_frames)
    return buf.getvalue()
