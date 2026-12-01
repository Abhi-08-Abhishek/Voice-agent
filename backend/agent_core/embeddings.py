from __future__ import annotations

import math
import re
from typing import Any

import httpx

from agent_core.constants import DEFAULT_EMBEDDING_MODEL, OPENAI_EMBEDDINGS_URL

_TOKEN_RE = re.compile(r"[A-Za-z0-9\u0900-\u097F]+")


def tokenize_text(text: str) -> list[str]:
    """Extract lowercase alphanumeric + Devanagari word tokens."""
    return [tok.lower() for tok in _TOKEN_RE.findall(text)]


def lexical_similarity(query: str, content: str) -> float:
    """Compute normalized token overlap + substring phrase bonus in [0.0, 1.0]."""
    q_tokens = set(tokenize_text(query))
    if not q_tokens:
        return 0.0
    c_tokens = set(tokenize_text(content))
    if not c_tokens:
        return 0.0
    overlap = len(q_tokens & c_tokens) / len(q_tokens)
    phrase_bonus = 0.2 if query.strip().lower() in content.lower() else 0.0
    return min(1.0, overlap * 0.85 + phrase_bonus)


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity clamped to [0.0, 1.0]."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=False))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))


async def fetch_openai_embeddings(
    texts: list[str],
    *,
    api_key: str,
    model: str = DEFAULT_EMBEDDING_MODEL,
    timeout_sec: float = 20.0,
) -> list[list[float]]:
    """Fetch dense embeddings from OpenAI-compatible embeddings API."""
    if not texts:
        return []
    if not api_key:
        raise ValueError("An active OpenAI embedding credential is required")
    body = {"input": texts, "model": model}
    if model.startswith("text-embedding-3-"):
        body["dimensions"] = 1536

    async with httpx.AsyncClient(timeout=timeout_sec) as client:
        resp = await client.post(
            OPENAI_EMBEDDINGS_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=body,
        )
    if resp.status_code != 200:
        raise ValueError(f"Embedding provider returned HTTP {resp.status_code}: {resp.text[:300]}")
    payload: dict[str, Any] = resp.json()
    items = sorted(payload.get("data", []), key=lambda item: int(item.get("index", 0)))
    if len(items) != len(texts):
        raise ValueError("Embedding response count mismatch")
    vectors = [list(map(float, item["embedding"])) for item in items]
    if any(
        len(vector) != 1536 or not all(math.isfinite(value) for value in vector)
        for vector in vectors
    ):
        raise ValueError("Embedding dimensions must match the database vector size (1536)")
    return vectors
