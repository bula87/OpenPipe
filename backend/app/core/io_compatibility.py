"""Pipeline Connection Compatibility Checker."""
from __future__ import annotations

from app.core.io_types import CompatibilityLevel, IOPort, IOType, StreamMode, ioport_from_dict


def check_compatibility(
    source_port: IOPort | dict,
    target_port: IOPort | dict,
) -> tuple[CompatibilityLevel, str | None]:
    if isinstance(source_port, dict):
        source_port = ioport_from_dict(source_port)
    if isinstance(target_port, dict):
        target_port = ioport_from_dict(target_port)

    if (
        source_port.io_type != target_port.io_type
        and source_port.io_type is not IOType.ANY
        and target_port.io_type is not IOType.ANY
    ):
        return (
            CompatibilityLevel.HARD,
            f"Type mismatch: source outputs {source_port.io_type.value}, "
            f"target expects {target_port.io_type.value}",
        )

    source_modes = {StreamMode.NONE if m is StreamMode.BATCH else m for m in source_port.stream_modes}
    target_modes = {StreamMode.NONE if m is StreamMode.BATCH else m for m in target_port.stream_modes}
    if source_modes & target_modes:
        return (CompatibilityLevel.FULL, None)

    source_desc = ", ".join(sorted(m.value for m in source_modes))
    target_desc = ", ".join(sorted(m.value for m in target_modes))
    return (
        CompatibilityLevel.SOFT,
        f"Stream mode adaptation needed: source supports [{source_desc}], "
        f"target expects [{target_desc}]. Data will be buffered automatically.",
    )
