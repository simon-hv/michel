from __future__ import annotations

import os
from functools import lru_cache

# Silence fastembed / huggingface_hub / tqdm progress bars so they don't collide
# with our own Rich Progress rendering. Set before importing fastembed.
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("TQDM_DISABLE", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from fastembed import TextEmbedding  # noqa: E402

from michel.config import load  # noqa: E402


@lru_cache(maxsize=1)
def _model() -> TextEmbedding:
    cfg = load()
    return TextEmbedding(model_name=cfg.embedding_model)


def warmup() -> None:
    """Load the model now. Call this at MCP server start-up so the first user
    query doesn't pay a 10s+ download/cold-load cost on the event loop."""
    _model().embed(["warmup"], batch_size=1)


def embed_batch(texts: list[str], batch_size: int = 32) -> list[list[float]]:
    if not texts:
        return []
    vecs = list(_model().embed(texts, batch_size=batch_size))
    return [v.tolist() for v in vecs]


def embed_one(text: str) -> list[float]:
    return embed_batch([text], batch_size=1)[0]
