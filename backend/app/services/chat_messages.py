"""Shared helpers for persisted Studio chat message history."""
from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.settings import settings
from app.models.chat_session import ChatMessage


async def prune_session_messages(
    db: AsyncSession,
    session_id: str,
    *,
    keep: int | None = None,
) -> int:
    """Keep only the newest `keep` messages for a session; returns number pruned."""
    limit = int(keep if keep is not None else settings.max_messages_per_session)
    if limit <= 0:
        return 0
    overflow_ids = (
        await db.execute(
            select(ChatMessage.id)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
            .offset(limit)
        )
    ).scalars().all()
    if not overflow_ids:
        return 0
    await db.execute(delete(ChatMessage).where(ChatMessage.id.in_(list(overflow_ids))))
    return len(overflow_ids)
