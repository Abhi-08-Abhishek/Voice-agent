from __future__ import annotations

import hashlib
import io
import json
import math
import re
from pathlib import Path
from typing import Any

import docx
import httpx
from pypdf import PdfReader

from app.core.exceptions import ValidationDomainError

_TOKEN_RE = re.compile(r"[A-Za-z0-9\u0900-\u097F]+")
SUPPORTED_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".pdf", ".docx"}


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def extract_text_from_bytes(filename: str, data: bytes) -> str:
    """Extract clean plain text from supported document formats."""
    if not data:
        raise ValidationDomainError("Uploaded document is empty")

    ext = Path(filename).suffix.lower() or ".txt"
    if ext not in SUPPORTED_EXTENSIONS:
        supported = ", ".join(sorted(SUPPORTED_EXTENSIONS))
        raise ValidationDomainError(f"Unsupported file format '{ext}'. Supported: {supported}")

    if ext == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(data))
            pages = [(page.extract_text() or "").strip() for page in reader.pages]
            text = "\n\n".join(p for p in pages if p)
        except Exception as exc:
            raise ValidationDomainError(f"Failed to parse PDF document: {exc}") from exc
    elif ext == ".docx":
        try:
            document = docx.Document(io.BytesIO(data))
            paragraphs = [p.text.strip() for p in document.paragraphs if p.text.strip()]
            text = "\n\n".join(paragraphs)
        except Exception as exc:
            raise ValidationDomainError(f"Failed to parse DOCX document: {exc}") from exc
    elif ext == ".json":
        try:
            parsed = json.loads(data.decode("utf-8"))
            text = json.dumps(parsed, indent=2, ensure_ascii=False)
        except Exception as exc:
            raise ValidationDomainError(f"Invalid UTF-8 JSON document: {exc}") from exc
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValidationDomainError("Text documents must be UTF-8 encoded") from exc

    cleaned = text.strip()
    if not cleaned:
        raise ValidationDomainError("No extractable text found in document")
    return cleaned


def chunk_text(text: str, *, chunk_size: int = 800, overlap: int = 120) -> list[str]:
    """Split text into overlapping chunks while respecting paragraph/sentence boundaries."""
    normalized = re.sub(r"\n{3,}", "\n\n", text.strip())
    if not normalized:
        return []
    if len(normalized) <= chunk_size:
        return [normalized]

    chunks: list[str] = []
    start = 0
    total_len = len(normalized)

    while start < total_len:
        end = min(start + chunk_size, total_len)
        if end < total_len:
            # Prefer breaking near paragraph, sentence, or space boundary in the last 35%
            floor = start + int(chunk_size * 0.65)
            split_at = -1
            for sep in ("\n\n", "\n", ". ", "? ", "! ", " "):
                candidate = normalized.rfind(sep, floor, end)
                if candidate != -1:
                    split_at = candidate + len(sep)
                    break
            if split_at > start:
                end = split_at

        piece = normalized[start:end].strip()
        if piece:
            chunks.append(piece)

        if end >= total_len:
            break
        next_start = max(end - overlap, start + 1)
        start = next_start

    return chunks


async def generate_embeddings(
    texts: list[str],
    *,
    api_key: str,
    model: str = "text-embedding-3-small",
) -> list[list[float]] | None:
    """Generate real dense embeddings when an OpenAI-compatible key is configured."""
    if not api_key or not texts:
        return None

    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            "https://api.openai.com/v1/embeddings",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={"input": texts, "model": model},
        )
    if response.status_code != 200:
        raise ValidationDomainError(
            f"Embedding provider returned HTTP {response.status_code}: {response.text[:300]}"
        )
    payload: dict[str, Any] = response.json()
    items = sorted(payload.get("data", []), key=lambda item: int(item.get("index", 0)))
    if len(items) != len(texts):
        raise ValidationDomainError("Embedding response count mismatch")
    return [list(map(float, item["embedding"])) for item in items]


def tokenize(text: str) -> list[str]:
    return [tok.lower() for tok in _TOKEN_RE.findall(text)]


def lexical_similarity(query: str, content: str) -> float:
    """Compute normalized token overlap + substring phrase bonus in [0.0, 1.0]."""
    q_tokens = set(tokenize(query))
    if not q_tokens:
        return 0.0
    c_tokens = set(tokenize(content))
    if not c_tokens:
        return 0.0
    overlap = len(q_tokens & c_tokens) / len(q_tokens)
    phrase_bonus = 0.2 if query.strip().lower() in content.lower() else 0.0
    return min(1.0, overlap * 0.85 + phrase_bonus)


def cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=False))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    # Clamp cosine similarity to [0.0, 1.0]
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))
