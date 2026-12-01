"""Items: the list, one item and the search."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from tnl.api.deps import RuntimeDep
from tnl.api.schemas import (
    IdOut,
    ItemDetail,
    ItemPage,
    ItemSummary,
    Role,
    SearchHitOut,
    SearchOut,
    SightingOut,
)
from tnl.db.models import Embedding, Item, ItemId, ItemSource, ScreenResult, Source
from tnl.search import search

router = APIRouter(prefix="/api", tags=["items"])

MAX_ITEMS = 200
MAX_HITS = 100


def summaries(s: Session, item_ids: Sequence[int]) -> dict[int, ItemSummary]:
    """The summaries of ``item_ids`` (ids that do not exist are left out), in one pass."""
    wanted = list(dict.fromkeys(item_ids))
    if not wanted:
        return {}
    rows = s.execute(
        select(Item, Source.key, Source.role)
        .join(Source, Source.id == Item.source_id)
        .where(Item.id.in_(wanted))
    ).all()
    ids: dict[int, list[IdOut]] = {}
    for row in s.scalars(select(ItemId).where(ItemId.item_id.in_(wanted)).order_by(ItemId.id)):
        ids.setdefault(row.item_id, []).append(IdOut(scheme=row.scheme, value=row.value))
    embedded = set(s.scalars(select(Embedding.item_id).where(Embedding.item_id.in_(wanted))))
    screened = set(s.scalars(select(ScreenResult.item_id).where(ScreenResult.item_id.in_(wanted))))
    return {
        item.id: ItemSummary(
            id=item.id,
            title=item.title,
            kind=item.kind,
            role=role,
            source_key=key,
            url=item.url,
            published_at=item.published_at,
            first_seen_at=item.first_seen_at,
            ids=ids.get(item.id, []),
            embedded=item.id in embedded,
            screened=item.id in screened,
        )
        for item, key, role in rows
    }


@router.get("/items", operation_id="listItems", response_model=ItemPage)
def list_items(
    runtime: RuntimeDep,
    role: Role | None = None,
    source: str | None = None,
    kind: str | None = None,
    since: datetime | None = None,
    before_id: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_ITEMS)] = 50,
) -> ItemPage:
    """Items newest first (highest id first). A page holds ``limit`` items; when more are
    left, ``next_before_id`` is the ``before_id`` of the next page.

    Without ``role`` and ``source`` the attention sources are left out. ``source`` also
    lists the items another source delivered first (it was credited in ``item_sources``).
    A ``since`` without a time zone is read as UTC.
    """
    stmt = select(Item.id).join(Source, Source.id == Item.source_id)
    if role is not None:
        stmt = stmt.where(Source.role == role)
    elif source is None:
        stmt = stmt.where(Source.role != "attention")
    if source is not None:
        credited = (
            select(ItemSource.item_id)
            .join(Source, Source.id == ItemSource.source_id)
            .where(Source.key == source)
        )
        stmt = stmt.where(Item.id.in_(credited))
    if kind is not None:
        stmt = stmt.where(Item.kind == kind)
    if since is not None:
        floor = since if since.tzinfo is not None else since.replace(tzinfo=UTC)
        stmt = stmt.where(Item.first_seen_at >= floor)
    if before_id is not None:
        stmt = stmt.where(Item.id < before_id)
    with runtime.db.read() as s:
        found = list(s.scalars(stmt.order_by(Item.id.desc()).limit(limit + 1)))
        more = len(found) > limit
        page = found[:limit]
        by_id = summaries(s, page)
    items = [by_id[i] for i in page]
    return ItemPage(items=items, next_before_id=page[-1] if more else None)


@router.get(
    "/items/{item_id}",
    operation_id="getItem",
    response_model=ItemDetail,
    responses={404: {"description": "No such item"}},
)
def get_item(item_id: int, runtime: RuntimeDep) -> ItemDetail:
    with runtime.db.read() as s:
        item = s.get(Item, item_id)
        summary = summaries(s, [item_id]).get(item_id)
        if item is None or summary is None:
            raise HTTPException(status_code=404, detail=f"no item {item_id}")
        sightings = [
            SightingOut(source_key=str(key), first_seen_at=seen)
            for key, seen in s.execute(
                select(Source.key, ItemSource.first_seen_at)
                .join(Source, Source.id == ItemSource.source_id)
                .where(ItemSource.item_id == item_id)
                .order_by(ItemSource.first_seen_at, ItemSource.source_id)
            )
        ]
        authors = item.authors if isinstance(item.authors, list) else []
        return ItemDetail(
            **summary.model_dump(),
            body=item.body,
            authors=[str(a) for a in authors],
            sightings=sightings,
        )


@router.get("/search", operation_id="searchItems", response_model=SearchOut)
def search_items(
    runtime: RuntimeDep,
    q: Annotated[str, Query(min_length=1, max_length=500)],
    role: Role | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_HITS)] = 20,
) -> SearchOut:
    """Hybrid search. Without ``role`` it covers the roles that are embedded."""
    result = (
        search(runtime.db, runtime.embedder, q, limit=limit)
        if role is None
        else search(runtime.db, runtime.embedder, q, limit=limit, roles=[role])
    )
    with runtime.db.read() as s:
        by_id = summaries(s, [hit.item_id for hit in result.hits])
    hits = [
        SearchHitOut(
            item=by_id[hit.item_id],
            score=hit.score,
            keyword_rank=hit.keyword_rank,
            vector_rank=hit.vector_rank,
        )
        for hit in result.hits
        if hit.item_id in by_id
    ]
    return SearchOut(hits=hits, vector_used=result.vector_used, note=result.note)


__all__ = ["router", "summaries"]
