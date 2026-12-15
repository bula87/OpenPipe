"""Universal Protocol for OpenPipe Nodes.

Every node communicates strictly via PipelineMessage.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Dict, Optional, Set

from pydantic import BaseModel, ConfigDict, Field


class PayloadFormat(str, Enum):
    TEXT = "text"
    IMAGE_PNG = "image/png"
    IMAGE_JPG = "image/jpg"
    AUDIO = "audio"
    JSON = "json"
    ANY = "any"


FORMAT_GROUPS: Dict[str, Set[PayloadFormat]] = {
    "text": {PayloadFormat.TEXT, PayloadFormat.JSON},
    "image": {PayloadFormat.IMAGE_PNG, PayloadFormat.IMAGE_JPG},
    "audio": {PayloadFormat.AUDIO},
    "json": {PayloadFormat.JSON},
}


def get_format_group(fmt: PayloadFormat) -> Optional[str]:
    for group, formats in FORMAT_GROUPS.items():
        if fmt in formats:
            return group
    return None


def payload_format_to_io_type(fmt: PayloadFormat) -> str:
    group = get_format_group(fmt)
    if group:
        return group
    mapping = {
        PayloadFormat.TEXT: "text",
        PayloadFormat.JSON: "text",
        PayloadFormat.IMAGE_PNG: "image",
        PayloadFormat.IMAGE_JPG: "image",
        PayloadFormat.AUDIO: "audio",
        PayloadFormat.ANY: "text",
    }
    return mapping.get(fmt, "text")


def payload_format_to_default_sub_format(fmt: PayloadFormat) -> str:
    mapping = {
        PayloadFormat.TEXT: "plain_text",
        PayloadFormat.JSON: "json",
        PayloadFormat.IMAGE_PNG: "png",
        PayloadFormat.IMAGE_JPG: "jpeg",
        PayloadFormat.AUDIO: "audio",
        PayloadFormat.ANY: "undefined",
    }
    return mapping.get(fmt, "undefined")


class StreamType(str, Enum):
    NONE = "none"
    GENERATOR = "generator"


class PipelineMessage(BaseModel):
    """Universal envelope passed between nodes during DAG execution."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    session_id: str
    source_node_id: str
    format: PayloadFormat = PayloadFormat.TEXT
    stream_type: StreamType = StreamType.NONE
    data: Any = ""
    context: Dict[str, Any] = Field(default_factory=dict)

    def enrich_context_from_format(self) -> None:
        if "io_type" not in self.context:
            self.context["io_type"] = payload_format_to_io_type(self.format)
        if "sub_format" not in self.context:
            self.context["sub_format"] = payload_format_to_default_sub_format(self.format)


def extract_text_data(message: "PipelineMessage | Any") -> str:
    """Coerce a PipelineMessage (or raw payload) cleanly to a plain string."""
    data = message.data if isinstance(message, PipelineMessage) else message
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    if isinstance(data, list):
        # OpenAI multimodal content array: [{"type": "text", "text": "..."}, {"type": "input_audio", ...}]
        parts = []
        for item in data:
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                parts.append(item["text"])
        if parts:
            return "\n".join(parts)
        # If the list only contains non-text blocks (e.g. input_audio), return empty text rather than raw base64
        if all(isinstance(item, dict) and item.get("type") in ("input_audio", "image_url") for item in data):
            return ""
    if isinstance(data, dict):
        for key in ("text", "content", "message"):
            value = data.get(key)
            if isinstance(value, str):
                return value
    return str(data)


def is_pipeline_error_text(text: Any) -> bool:
    if not isinstance(text, str):
        return False
    stripped = text.strip()
    return stripped.startswith("[Error ") or stripped.startswith("Error:") or stripped.startswith("Error connecting to ")
