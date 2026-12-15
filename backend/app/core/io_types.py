"""OpenPipe I/O Type System — typed ports for DAG connection validation."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class IOType(str, Enum):
    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    ANY = "any"


class StreamMode(str, Enum):
    NONE = "none"
    BATCH = "batch"
    STREAM = "stream"


@dataclass
class IOPort:
    id: str
    label: str
    io_type: IOType
    stream_modes: list[StreamMode]
    required: bool = True
    sub_formats: list[str] = field(default_factory=list)


class CompatibilityLevel(str, Enum):
    FULL = "full"
    SOFT = "soft"
    HARD = "hard"


def _safe_stream_mode(value: str) -> StreamMode:
    if value == "generator":
        return StreamMode.STREAM
    try:
        return StreamMode(value)
    except ValueError:
        return StreamMode.NONE


def ioport_to_dict(port: IOPort, include_sub_formats: bool = False) -> dict:
    d = {
        "id": port.id,
        "label": port.label,
        "io_type": port.io_type.value,
        "stream_modes": [m.value for m in port.stream_modes],
        "required": port.required,
    }
    if include_sub_formats:
        d["sub_formats"] = port.sub_formats
    return d


def ioport_from_dict(data: dict) -> IOPort:
    return IOPort(
        id=data.get("id", ""),
        label=data.get("label", data.get("id", "")),
        io_type=IOType(data.get("io_type", "text")),
        stream_modes=[_safe_stream_mode(m) for m in data.get("stream_modes", ["none"])],
        required=data.get("required", True),
        sub_formats=data.get("sub_formats", []),
    )
