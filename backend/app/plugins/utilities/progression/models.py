"""SQLAlchemy model for per-session progression and exam state."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ProgressionRecord(Base):
    __tablename__ = "progression_states"
    __table_args__ = (UniqueConstraint("pipeline_id", "session_key", name="uq_progression_pipe_session"),)

    id: Mapped[str] = mapped_column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    pipeline_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    session_key: Mapped[str] = mapped_column(String, nullable=False, index=True)

    current_stage_id: Mapped[str] = mapped_column(String, nullable=False, default="")
    readiness_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_milestones: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    # welcome_proposed | welcome_test_in_progress | active | step_test_in_progress | test_ready | test_proposed | test_in_progress
    phase: Mapped[str] = mapped_column(String, nullable=False, default="active")
    welcome_handled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    turns_in_stage: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_turns: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cooldown_remaining: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    stage_entered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_evaluated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Dynamic step-by-step progression plan for the current stage -> next stage
    plan_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, default=None)
    # Cumulative unlocked achievements across stages (words mastered, verb builders, skills)
    unlocked_achievements_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # Legacy single-exam slot kept in sync with active_tests_json[0] for backward compatibility.
    # Holds full server-side exam payload including answer_key (never leaked to client raw).
    active_test_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, default=None)
    # Multiple concurrent interactive tests/quizzes (gated exams, step checks, practice quizzes).
    active_tests_json: Mapped[Optional[list]] = mapped_column(JSON, nullable=True, default=None)
    # Latest continuous evaluation or exam verdict summary
    last_evaluation_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, default=None)
    # Chronological list of transitions & graded exams
    assessment_history_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
