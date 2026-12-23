"""RAG Knowledge Bases REST API (CRUD, document upload/chunking, direct test search)."""
from __future__ import annotations

import io
import logging
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, ConfigDict
from pypdf import PdfReader
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.contracts import CAP_EMBEDDING
from app.core.registry import PluginRegistry
from app.core.settings import settings
from app.database import get_async_db
from app.models.provider import Provider

from .models import KnowledgeBase, RagChunk, RagDocument

logger = logging.getLogger(__name__)
_MAX_PDF_PAGES = 500
_MAX_EXTRACTED_CHARS = 5_000_000
router = APIRouter(prefix="/api/v1/knowledge-bases", tags=["knowledge-bases"])


class KBCreate(BaseModel):
    name: str
    description: str = ""
    embedding_provider_id: Optional[str] = None
    chunk_size: int = 600
    chunk_overlap: int = 80


class KBUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    embedding_provider_id: Optional[str] = None
    chunk_size: Optional[int] = None
    chunk_overlap: Optional[int] = None


class KBRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    description: str
    embedding_provider_id: Optional[str] = None
    chunk_size: int
    chunk_overlap: int
    document_count: int = 0
    chunk_count: int = 0
    system_managed: bool = False
    created_at: datetime
    updated_at: datetime


class DocRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    knowledge_base_id: str
    filename: str
    content_type: str
    file_size: int
    chunk_count: int
    status: str
    error_message: Optional[str] = None
    created_at: datetime


class SearchRequest(BaseModel):
    query: str
    top_k: int = 5
    min_score: float = 0.15


def chunk_text(text: str, chunk_size: int = 600, chunk_overlap: int = 80) -> List[str]:
    cleaned = re.sub(r"\r\n?", "\n", text or "").strip()
    if not cleaned:
        return []
    size = max(100, int(chunk_size or 600))
    overlap = max(0, min(int(chunk_overlap or 0), size // 2))
    chunks: List[str] = []
    start = 0
    n = len(cleaned)
    while start < n:
        end = min(n, start + size)
        if end < n:
            # Prefer breaking on paragraph or sentence boundary
            for sep in ("\n\n", "\n", ". ", " "):
                pos = cleaned.rfind(sep, start + size // 2, end)
                if pos != -1:
                    end = pos + len(sep)
                    break
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= n:
            break
        start = max(start + 1, end - overlap)
    return chunks


def extract_file_text(filename: str, raw_bytes: bytes) -> str:
    lower = (filename or "").lower()
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(raw_bytes))
        parts: List[str] = []
        total = 0
        for page in reader.pages[:_MAX_PDF_PAGES]:  # bound work on hostile/huge PDFs
            txt = page.extract_text() or ""
            total += len(txt)
            parts.append(txt)
            if total > _MAX_EXTRACTED_CHARS:
                break
        return "\n\n".join(parts)[:_MAX_EXTRACTED_CHARS]
    return raw_bytes.decode("utf-8", errors="replace")[:_MAX_EXTRACTED_CHARS]


def cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def keyword_overlap_score(query: str, content: str) -> float:
    q_tokens = {t for t in re.findall(r"\w+", query.lower()) if len(t) >= 2}
    if not q_tokens:
        return 0.0
    c_lower = content.lower()
    hits = sum(1 for t in q_tokens if t in c_lower)
    return hits / len(q_tokens)


async def search_knowledge_base(
    db: AsyncSession,
    *,
    kb_id: str,
    query: str,
    top_k: int = 5,
    min_score: float = 0.15,
    embedding_provider_override: Optional[str] = None,
) -> List[Dict[str, Any]]:
    kb = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.id == kb_id))).scalar_one_or_none()
    if kb is None:
        return []

    chunks = (await db.execute(select(RagChunk).where(RagChunk.knowledge_base_id == kb_id))).scalars().all()
    if not chunks:
        return []

    doc_rows = (await db.execute(select(RagDocument).where(RagDocument.knowledge_base_id == kb_id))).scalars().all()
    doc_names = {d.id: d.filename for d in doc_rows}

    query_vec: Optional[List[float]] = None
    emb_pid = (embedding_provider_override or kb.embedding_provider_id or "").strip()
    if emb_pid and any(c.embedding for c in chunks):
        prov = (await db.execute(select(Provider).where(Provider.id == emb_pid))).scalar_one_or_none()
        embed_cap = PluginRegistry.get_capability(CAP_EMBEDDING) if prov and prov.config else None
        if prov and prov.config and embed_cap is not None:
            try:
                query_vec = await embed_cap.embed_text(prov.config, query)
            except Exception as exc:
                logger.warning("RAG query embedding failed (%s); falling back to keyword search", exc)

    scored: List[tuple[float, RagChunk]] = []
    for ch in chunks:
        kw = keyword_overlap_score(query, ch.content)
        if query_vec and ch.embedding:
            vec_score = cosine_similarity(query_vec, ch.embedding)
            # Hybrid blend: 85% vector + 15% keyword match boost
            score = 0.85 * vec_score + 0.15 * kw
        else:
            score = kw
        if score >= min_score:
            scored.append((score, ch))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [
        {
            "chunk_id": ch.id,
            "content": ch.content,
            "score": round(float(score), 4),
            "source": doc_names.get(ch.document_id, ch.chunk_metadata.get("source", "")),
            "metadata": ch.chunk_metadata or {},
        }
        for score, ch in scored[: max(1, top_k)]
    ]


@router.get("", response_model=List[KBRead])
async def list_kbs(
    include_system: bool = Query(default=False),
    db: AsyncSession = Depends(get_async_db),
):
    rows = (await db.execute(select(KnowledgeBase).order_by(KnowledgeBase.created_at.desc()))).scalars().all()
    out: List[KBRead] = []
    for kb in rows:
        is_sys = kb.name.startswith("__")
        if is_sys and not include_system:
            continue
        doc_count = (
            await db.execute(select(func.count()).select_from(RagDocument).where(RagDocument.knowledge_base_id == kb.id))
        ).scalar_one()
        ch_count = (
            await db.execute(select(func.count()).select_from(RagChunk).where(RagChunk.knowledge_base_id == kb.id))
        ).scalar_one()
        out.append(
            KBRead(
                id=kb.id,
                name=kb.name,
                description=kb.description,
                embedding_provider_id=kb.embedding_provider_id,
                chunk_size=kb.chunk_size,
                chunk_overlap=kb.chunk_overlap,
                document_count=int(doc_count),
                chunk_count=int(ch_count),
                system_managed=is_sys,
                created_at=kb.created_at,
                updated_at=kb.updated_at,
            )
        )
    return out


@router.post("", response_model=KBRead, status_code=status.HTTP_201_CREATED)
async def create_kb(body: KBCreate, db: AsyncSession = Depends(get_async_db)):
    kb = KnowledgeBase(
        name=body.name.strip(),
        description=body.description.strip(),
        embedding_provider_id=body.embedding_provider_id or None,
        chunk_size=body.chunk_size,
        chunk_overlap=body.chunk_overlap,
    )
    db.add(kb)
    await db.commit()
    await db.refresh(kb)
    return KBRead(
        id=kb.id,
        name=kb.name,
        description=kb.description,
        embedding_provider_id=kb.embedding_provider_id,
        chunk_size=kb.chunk_size,
        chunk_overlap=kb.chunk_overlap,
        document_count=0,
        chunk_count=0,
        system_managed=kb.name.startswith("__"),
        created_at=kb.created_at,
        updated_at=kb.updated_at,
    )


@router.get("/{kb_id}", response_model=KBRead)
async def get_kb(kb_id: str, db: AsyncSession = Depends(get_async_db)):
    kb = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.id == kb_id))).scalar_one_or_none()
    if kb is None:
        raise HTTPException(status_code=404, detail="Knowledge base not found")
    doc_count = (
        await db.execute(select(func.count()).select_from(RagDocument).where(RagDocument.knowledge_base_id == kb.id))
    ).scalar_one()
    ch_count = (
        await db.execute(select(func.count()).select_from(RagChunk).where(RagChunk.knowledge_base_id == kb.id))
    ).scalar_one()
    return KBRead(
        id=kb.id,
        name=kb.name,
        description=kb.description,
        embedding_provider_id=kb.embedding_provider_id,
        chunk_size=kb.chunk_size,
        chunk_overlap=kb.chunk_overlap,
        document_count=int(doc_count),
        chunk_count=int(ch_count),
        system_managed=kb.name.startswith("__"),
        created_at=kb.created_at,
        updated_at=kb.updated_at,
    )


@router.patch("/{kb_id}", response_model=KBRead)
async def update_kb(kb_id: str, body: KBUpdate, db: AsyncSession = Depends(get_async_db)):
    kb = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.id == kb_id))).scalar_one_or_none()
    if kb is None:
        raise HTTPException(status_code=404, detail="Knowledge base not found")
    if body.name is not None:
        kb.name = body.name.strip()
    if body.description is not None:
        kb.description = body.description.strip()
    if body.embedding_provider_id is not None:
        kb.embedding_provider_id = body.embedding_provider_id or None
    if body.chunk_size is not None:
        kb.chunk_size = body.chunk_size
    if body.chunk_overlap is not None:
        kb.chunk_overlap = body.chunk_overlap
    await db.commit()
    await db.refresh(kb)
    return await get_kb(kb_id, db)


@router.delete("/{kb_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_kb(kb_id: str, db: AsyncSession = Depends(get_async_db)):
    kb = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.id == kb_id))).scalar_one_or_none()
    if kb is None:
        raise HTTPException(status_code=404, detail="Knowledge base not found")
    await db.delete(kb)
    await db.commit()


@router.get("/{kb_id}/documents", response_model=List[DocRead])
async def list_documents(kb_id: str, db: AsyncSession = Depends(get_async_db)):
    rows = (
        await db.execute(
            select(RagDocument).where(RagDocument.knowledge_base_id == kb_id).order_by(RagDocument.created_at.desc())
        )
    ).scalars().all()
    return list(rows)


_ALLOWED_UPLOAD_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".csv", ".json", ".pdf",
    ".docx", ".html", ".htm", ".xml", ".yaml", ".yml", ".rst", ".log",
}


@router.post("/{kb_id}/documents", response_model=DocRead, status_code=status.HTTP_201_CREATED)
async def upload_document(
    kb_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_async_db),
):
    kb = (await db.execute(select(KnowledgeBase).where(KnowledgeBase.id == kb_id))).scalar_one_or_none()
    if kb is None:
        raise HTTPException(status_code=404, detail="Knowledge base not found")

    raw_name = Path(file.filename or "document.txt").name.strip() or "document.txt"
    ext = Path(raw_name).suffix.lower()
    if ext and ext not in _ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(_ALLOWED_UPLOAD_EXTENSIONS))}",
        )

    chunks: List[bytes] = []
    total_size = 0
    while True:
        part = await file.read(65536)
        if not part:
            break
        total_size += len(part)
        if total_size > settings.max_upload_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File exceeds maximum allowed size of {settings.max_upload_bytes // (1024 * 1024)} MB.",
            )
        chunks.append(part)
    raw_bytes = b"".join(chunks)
    filename = raw_name
    doc = RagDocument(
        knowledge_base_id=kb.id,
        filename=filename,
        content_type=file.content_type or "text/plain",
        file_size=len(raw_bytes),
        status="indexing",
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    try:
        text = extract_file_text(filename, raw_bytes)
        pieces = chunk_text(text, chunk_size=kb.chunk_size, chunk_overlap=kb.chunk_overlap)
        embeddings: List[Optional[List[float]]] = [None] * len(pieces)
        if pieces and kb.embedding_provider_id:
            prov = (
                await db.execute(select(Provider).where(Provider.id == kb.embedding_provider_id))
            ).scalar_one_or_none()
            embed_cap = PluginRegistry.get_capability(CAP_EMBEDDING) if prov and prov.config else None
            if prov and prov.config and embed_cap is not None:
                try:
                    embeddings = await embed_cap.embed_batch(prov.config, pieces)
                except Exception as exc:
                    logger.warning("KB %s embedding batch failed (%s); storing keyword-only chunks", kb.id, exc)

        for idx, piece in enumerate(pieces):
            db.add(
                RagChunk(
                    document_id=doc.id,
                    knowledge_base_id=kb.id,
                    chunk_index=idx,
                    content=piece,
                    embedding=embeddings[idx] if idx < len(embeddings) else None,
                    chunk_metadata={"source": filename},
                )
            )
        doc.chunk_count = len(pieces)
        doc.status = "ready"
        await db.commit()
        await db.refresh(doc)
    except Exception as exc:
        doc.status = "error"
        doc.error_message = str(exc)
        await db.commit()
        await db.refresh(doc)

    return doc


@router.delete("/{kb_id}/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(kb_id: str, doc_id: str, db: AsyncSession = Depends(get_async_db)):
    doc = (
        await db.execute(
            select(RagDocument).where(RagDocument.id == doc_id, RagDocument.knowledge_base_id == kb_id)
        )
    ).scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    await db.delete(doc)
    await db.commit()


@router.post("/{kb_id}/search")
async def test_search(kb_id: str, body: SearchRequest, db: AsyncSession = Depends(get_async_db)):
    hits = await search_knowledge_base(db, kb_id=kb_id, query=body.query, top_k=body.top_k, min_score=body.min_score)
    return {"query": body.query, "results": hits}
