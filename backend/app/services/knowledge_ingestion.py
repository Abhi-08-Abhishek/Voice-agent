from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path

import docx
from pypdf import PdfReader

from agent_core.constants import DEFAULT_EMBEDDING_MODEL
from agent_core.embeddings import (
    cosine_similarity,
    fetch_openai_embeddings,
    lexical_similarity,
    tokenize_text,
)
from app.core.exceptions import ValidationDomainError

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
    model: str = DEFAULT_EMBEDDING_MODEL,
) -> list[list[float]] | None:
    """Generate real dense embeddings via shared agent_core.embeddings."""
    try:
        return await fetch_openai_embeddings(texts, api_key=api_key, model=model)
    except ValueError as exc:
        raise ValidationDomainError(str(exc)) from exc


def tokenize(text: str) -> list[str]:
    return tokenize_text(text)


__all__ = [
    "SUPPORTED_EXTENSIONS",
    "chunk_text",
    "compute_sha256",
    "cosine_similarity",
    "extract_text_from_bytes",
    "generate_embeddings",
    "lexical_similarity",
    "tokenize",
]
