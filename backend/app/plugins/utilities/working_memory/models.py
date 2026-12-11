"""Working Memory SQLAlchemy models."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, Index, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class WorkingMemorySummary(Base):
    __tablename__ = "working_memory_summaries"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    session_key: Mapped[str] = mapped_column(String, nullable=False, unique=True, index=True)
    summary_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    summary_status: Mapped[str] = mapped_column(String, nullable=False, default="idle")
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    last_summary_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WorkingMemoryMessage(Base):
    __tablename__ = "working_memory_messages"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    session_key: Mapped[str] = mapped_column(String, nullable=False, index=True)
    role: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    summarised_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


Index(
    "ix_wm_session_unsummarised",
    WorkingMemoryMessage.session_key,
    WorkingMemoryMessage.summarised_at,
    WorkingMemoryMessage.created_at,
)
