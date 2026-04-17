from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.http.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PayloadSchemaType,
    PointIdsList,
    PointStruct,
    VectorParams,
)

from michel.config import load


@lru_cache(maxsize=1)
def client() -> QdrantClient:
    cfg = load()
    return QdrantClient(host=cfg.qdrant_host, port=cfg.qdrant_port, prefer_grpc=False)


@dataclass
class Hit:
    id: str
    score: float
    payload: dict[str, Any]


def ensure_collection(name: str, dim: int, payload_indexes: Iterable[str] = ()) -> None:
    c = client()
    try:
        c.get_collection(name)
        return
    except (UnexpectedResponse, ValueError):
        pass
    c.create_collection(
        collection_name=name,
        vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
    )
    for field in payload_indexes:
        with contextlib.suppress(UnexpectedResponse):
            c.create_payload_index(
                collection_name=name, field_name=field, field_schema=PayloadSchemaType.KEYWORD
            )


def drop_collection(name: str) -> None:
    with contextlib.suppress(UnexpectedResponse, ValueError):
        client().delete_collection(collection_name=name)


def upsert_points(
    collection: str,
    vectors: list[list[float]],
    payloads: list[dict[str, Any]],
    ids: list[str] | None = None,
) -> list[str]:
    if not vectors:
        return []
    if ids is None:
        ids = [str(uuid.uuid4()) for _ in vectors]
    points = [
        PointStruct(id=i, vector=v, payload=p) for i, v, p in zip(ids, vectors, payloads, strict=True)
    ]
    client().upsert(collection_name=collection, points=points, wait=True)
    return ids


def delete_by_filter(collection: str, field: str, value: Any) -> bool:
    c = client()
    flt = Filter(must=[FieldCondition(key=field, match=MatchValue(value=value))])
    try:
        r = c.delete(collection_name=collection, points_selector=flt, wait=True)
        return r.status == "completed"
    except UnexpectedResponse:
        return False


def delete_points(collection: str, ids: list[str]) -> None:
    if not ids:
        return
    client().delete(collection_name=collection, points_selector=PointIdsList(points=ids), wait=True)


def search(
    collection: str,
    vector: list[float],
    k: int = 10,
    filter_eq: dict[str, Any] | None = None,
) -> list[Hit]:
    flt = None
    if filter_eq:
        flt = Filter(
            must=[FieldCondition(key=k2, match=MatchValue(value=v)) for k2, v in filter_eq.items()]
        )
    res = client().query_points(
        collection_name=collection,
        query=vector,
        limit=k,
        query_filter=flt,
        with_payload=True,
    ).points
    return [Hit(id=str(p.id), score=p.score, payload=p.payload or {}) for p in res]


def scroll_all(
    collection: str,
    filter_eq: dict[str, Any] | None = None,
    limit: int = 256,
    max_items: int = 10_000,
) -> list[Hit]:
    flt = None
    if filter_eq:
        flt = Filter(
            must=[FieldCondition(key=k, match=MatchValue(value=v)) for k, v in filter_eq.items()]
        )
    out: list[Hit] = []
    offset = None
    while True:
        points, offset = client().scroll(
            collection_name=collection,
            scroll_filter=flt,
            with_payload=True,
            with_vectors=False,
            limit=limit,
            offset=offset,
        )
        out.extend(
            Hit(id=str(p.id), score=0.0, payload=p.payload or {}) for p in points
        )
        if offset is None or len(out) >= max_items:
            break
    return out[:max_items]


def collection_exists(name: str) -> bool:
    try:
        client().get_collection(name)
        return True
    except (UnexpectedResponse, ValueError):
        return False
