"""User Settings SQLAlchemy model."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class UserSettingsRecord(Base):
    __tablename__ = "user_settings_states"
    __table_args__ = (UniqueConstraint("pipeline_id", "session_key", name="uq_user_settings_pipe_key"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    pipeline_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    session_key: Mapped[str] = mapped_column(String, nullable=False, index=True)
    settings_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    onboarding_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
