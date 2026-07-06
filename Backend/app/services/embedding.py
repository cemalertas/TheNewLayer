"""
Vector embedding service — powers semantic search and trend clustering.

Backends (settings.embedding_backend):
    auto   → OpenAI when OPENAI_API_KEY is set, else local
    local  → sentence-transformers (all-MiniLM-L6-v2, 384 dims) on CPU —
             completely free, used with Groq-only setups since Groq has
             no embeddings endpoint
    openai → OpenAI embeddings, requested at settings.embedding_dim
    none   → embeddings disabled

The articles.embedding column is Vector(settings.embedding_dim) — pick the
dimension before the first DB init and don't change it afterwards without
migrating the column.

Returns None on any failure — callers treat that as "unavailable" and
fall back (keyword search, skipped trends).
"""

import asyncio
import logging
from typing import Optional

from app.core.config import settings

logger = logging.getLogger(__name__)

MAX_INPUT_CHARS = 8000  # stay well under token limits

_local_model = None  # cached SentenceTransformer instance


def resolve_backend() -> Optional[str]:
    backend = (settings.embedding_backend or "auto").strip().lower()
    if backend == "none":
        return None
    if backend == "openai":
        return "openai" if settings.openai_api_key else None
    if backend == "local":
        return "local"
    # auto
    return "openai" if settings.openai_api_key else "local"


def embedding_available() -> bool:
    return resolve_backend() is not None


async def embed_text(text: str) -> Optional[list[float]]:
    """Embed one text. Returns None if unavailable or the call fails."""
    if not text or not text.strip():
        return None

    backend = resolve_backend()
    try:
        if backend == "openai":
            vector = await _openai_embed(text)
        elif backend == "local":
            vector = await _local_embed(text)
        else:
            return None
    except Exception as exc:
        logger.warning(f"embedding failed ({backend}): {exc}")
        return None

    if vector is not None and len(vector) != settings.embedding_dim:
        logger.error(
            f"embedding dimension mismatch: backend {backend} returned "
            f"{len(vector)} dims but EMBEDDING_DIM={settings.embedding_dim} — "
            "fix EMBEDDING_DIM (and re-init the DB) to use this backend"
        )
        return None
    return vector


async def _openai_embed(text: str) -> list[float]:
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=settings.openai_api_key)
    response = await client.embeddings.create(
        model=settings.embedding_model,
        input=text[:MAX_INPUT_CHARS],
        # text-embedding-3-* support shortening; keeps one column dim
        # working for both OpenAI and local backends
        dimensions=settings.embedding_dim,
    )
    return response.data[0].embedding


async def _local_embed(text: str) -> list[float]:
    model = _get_local_model()
    # encode() is CPU-bound sync work — keep the event loop free
    vector = await asyncio.to_thread(
        model.encode, text[:MAX_INPUT_CHARS], show_progress_bar=False
    )
    return vector.tolist()


def _get_local_model():
    global _local_model
    if _local_model is None:
        from sentence_transformers import SentenceTransformer

        logger.info(
            f"loading local embedding model {settings.local_embedding_model!r} "
            "(first call downloads it)"
        )
        _local_model = SentenceTransformer(settings.local_embedding_model)
    return _local_model
