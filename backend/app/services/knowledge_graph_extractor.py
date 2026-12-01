from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any

from app.core.exceptions import ValidationDomainError
from app.services.knowledge_ingestion import extract_text_from_bytes
from app.services.neo4j_service import GraphEdgeInput, GraphNodeInput, normalize_relation_type

_NAME_KEYS = (
    "name",
    "title",
    "product_name",
    "item_name",
    "service_name",
    "doctor_name",
    "listing_name",
    "plan_name",
)
_PRICE_KEYS = ("price", "cost", "fee", "rate", "rent", "amount", "mrp")
_STOCK_KEYS = ("in_stock", "available", "availability", "stock", "status")
_CATEGORY_KEYS = ("category", "type", "segment", "department", "specialty")
_BRAND_KEYS = ("brand", "manufacturer", "vendor", "maker", "provider")
_DESC_KEYS = ("description", "summary", "details", "notes", "specs", "overview")
_URL_KEYS = ("buy_url", "booking_url", "checkout_url", "url", "link", "product_url")
_RELATION_KEYS = (
    "compatible_with",
    "recommended_with",
    "upsell",
    "accessories",
    "related_to",
    "alternative_to",
    "requires",
    "treats",
    "located_at",
    "branch",
    "location",
)


def _slug_key(prefix: str, label: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "_", label.strip().lower()).strip("_")
    return f"{prefix}:{clean or 'item'}"


def _pick_field(row: dict[str, Any], candidates: tuple[str, ...]) -> tuple[str | None, Any]:
    lowered = {str(k).strip().lower(): (k, v) for k, v in row.items()}
    for cand in candidates:
        if cand in lowered:
            orig_key, val = lowered[cand]
            if val is not None and str(val).strip() != "":
                return str(orig_key), val
    return None, None


def _parse_float(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    cleaned = re.sub(r"[^0-9.\-]", "", str(raw))
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_bool(raw: Any) -> bool | None:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return raw > 0
    val = str(raw).strip().lower()
    if val in {"true", "yes", "1", "in_stock", "in stock", "available", "active"}:
        return True
    if val in {"false", "no", "0", "out_of_stock", "out of stock", "unavailable", "sold_out"}:
        return False
    return None


def _parse_structured_rows(filename: str, data: bytes) -> list[dict[str, Any]] | None:
    """Parse CSV or JSON array/records into flat dicts if structured, otherwise return None."""
    ext = Path(filename).suffix.lower()
    if ext == ".csv":
        try:
            text = data.decode("utf-8-sig")
            reader = csv.DictReader(io.StringIO(text))
            return [dict(row) for row in reader if any(str(v or "").strip() for v in row.values())]
        except Exception as exc:
            raise ValidationDomainError(f"Invalid CSV file: {exc}") from exc

    if ext == ".json":
        try:
            parsed = json.loads(data.decode("utf-8"))
        except Exception as exc:
            raise ValidationDomainError(f"Invalid JSON file: {exc}") from exc

        if isinstance(parsed, list) and parsed and all(isinstance(x, dict) for x in parsed):
            return parsed
        if isinstance(parsed, dict):
            for key in ("items", "products", "records", "catalog", "data", "listings", "services"):
                val = parsed.get(key)
                if isinstance(val, list) and val and all(isinstance(x, dict) for x in val):
                    return val
            return [parsed]
    return None


def recommend_storage_mode(filename: str, data: bytes) -> dict[str, Any]:
    """Inspect uploaded data and recommend vector, neo4j_graph, or hybrid storage."""
    if not data:
        raise ValidationDomainError("Uploaded file is empty")

    rows = _parse_structured_rows(filename, data)
    if rows is not None and len(rows) > 0:
        columns = [str(k) for k in rows[0]]
        lower_cols = {c.strip().lower() for c in columns}
        has_structured = bool(
            lower_cols & set(_PRICE_KEYS + _STOCK_KEYS + _CATEGORY_KEYS + _RELATION_KEYS)
        )
        avg_desc_len = 0.0
        _, sample_desc = _pick_field(rows[0], _DESC_KEYS)
        if sample_desc is not None:
            desc_lengths = [len(str(_pick_field(r, _DESC_KEYS)[1] or "")) for r in rows[:25]]
            avg_desc_len = sum(desc_lengths) / max(1, len(desc_lengths))

        if has_structured and avg_desc_len >= 120:
            return {
                "recommended_mode": "hybrid",
                "reason": "Structured attributes/relations paired with rich descriptions suit "
                "Hybrid (Neo4j Graph + Vector RAG).",
                "detected_columns": columns[:20],
                "record_count": len(rows),
            }
        if has_structured or len(rows) >= 2:
            return {
                "recommended_mode": "neo4j_graph",
                "reason": "Tabular attributes, prices, categories, or relationships are best "
                "stored in Neo4j Graph DB for exact filtering and traversal.",
                "detected_columns": columns[:20],
                "record_count": len(rows),
            }

    return {
        "recommended_mode": "vector",
        "reason": "Unstructured documents, policies, and FAQs work best in the Vector Store "
        "(pgvector + lexical hybrid search).",
        "detected_columns": [],
        "record_count": 1,
    }


def extract_graph_entities_and_edges(
    filename: str, data: bytes
) -> tuple[list[GraphNodeInput], list[GraphEdgeInput]]:
    """Extract typed nodes and relationships from structured or unstructured files."""
    rows = _parse_structured_rows(filename, data)
    if rows is not None:
        return _extract_from_structured_rows(rows)

    text = extract_text_from_bytes(filename, data)
    return _extract_from_prose(filename, text)


def _extract_from_structured_rows(
    rows: list[dict[str, Any]],
) -> tuple[list[GraphNodeInput], list[GraphEdgeInput]]:
    nodes_by_key: dict[str, GraphNodeInput] = {}
    edges: list[GraphEdgeInput] = []

    for idx, row in enumerate(rows, start=1):
        name_col, raw_name = _pick_field(row, _NAME_KEYS)
        if raw_name is None:
            # Fall back to first non-empty column value cleanly
            for k, v in row.items():
                if v is not None and str(v).strip():
                    name_col, raw_name = str(k), str(v).strip()
                    break
        if raw_name is None:
            continue

        item_name = str(raw_name).strip()
        raw_id = row.get("id") or row.get("sku") or row.get("code")
        entity_key = _slug_key("item", str(raw_id) if raw_id else f"{item_name}_{idx}")

        _, raw_price = _pick_field(row, _PRICE_KEYS)
        _, raw_stock = _pick_field(row, _STOCK_KEYS)
        _, raw_cat = _pick_field(row, _CATEGORY_KEYS)
        _, raw_brand = _pick_field(row, _BRAND_KEYS)
        _, raw_desc = _pick_field(row, _DESC_KEYS)
        _, raw_url = _pick_field(row, _URL_KEYS)

        price = _parse_float(raw_price)
        in_stock = _parse_bool(raw_stock)
        category = str(raw_cat).strip() if raw_cat is not None else None
        brand = str(raw_brand).strip() if raw_brand is not None else None
        action_url = str(raw_url).strip() if raw_url is not None else None
        summary = (
            str(raw_desc).strip()
            if raw_desc is not None
            else f"{item_name} ({category or 'Catalog Item'})"
        )
        entity_type = "product" if price is not None else "entity"

        used_lower = {k.lower() for k in (name_col,) if k}
        attrs: dict[str, Any] = {}
        for k, v in row.items():
            kl = str(k).strip().lower()
            if kl in used_lower or kl in _RELATION_KEYS:
                continue
            if v is not None and str(v).strip() != "":
                attrs[str(k).strip()] = v

        nodes_by_key[entity_key] = GraphNodeInput(
            entity_key=entity_key,
            entity_type=entity_type,
            name=item_name,
            summary=summary[:1200],
            category=category,
            price=price,
            currency=str(row.get("currency")).strip() if row.get("currency") else None,
            in_stock=in_stock,
            action_url=action_url,
            attributes=attrs,
        )

        if category:
            cat_key = _slug_key("category", category)
            nodes_by_key.setdefault(
                cat_key,
                GraphNodeInput(
                    entity_key=cat_key,
                    entity_type="category",
                    name=category,
                    summary=f"Category: {category}",
                    category=category,
                ),
            )
            edges.append(GraphEdgeInput(from_key=entity_key, relation="BELONGS_TO", to_key=cat_key))

        if brand:
            brand_key = _slug_key("brand", brand)
            nodes_by_key.setdefault(
                brand_key,
                GraphNodeInput(
                    entity_key=brand_key,
                    entity_type="brand",
                    name=brand,
                    summary=f"Brand: {brand}",
                ),
            )
            edges.append(GraphEdgeInput(from_key=entity_key, relation="MADE_BY", to_key=brand_key))

        for rel_col in _RELATION_KEYS:
            _, rel_val = _pick_field(row, (rel_col,))
            if not rel_val:
                continue
            targets = [t.strip() for t in re.split(r"[|;,]", str(rel_val)) if t.strip()]
            rel_type = normalize_relation_type(rel_col)
            for target_label in targets:
                target_key = _slug_key("item", target_label)
                nodes_by_key.setdefault(
                    target_key,
                    GraphNodeInput(
                        entity_key=target_key,
                        entity_type="related",
                        name=target_label,
                        summary=f"Referenced entity: {target_label}",
                    ),
                )
                edges.append(
                    GraphEdgeInput(from_key=entity_key, relation=rel_type, to_key=target_key)
                )

    if not nodes_by_key:
        raise ValidationDomainError("No graph entities could be extracted from the uploaded rows")

    return list(nodes_by_key.values()), edges


def _extract_from_prose(
    filename: str, text: str
) -> tuple[list[GraphNodeInput], list[GraphEdgeInput]]:
    """Extract document & section/FAQ nodes cleanly from unstructured text."""
    doc_title = Path(filename).stem.replace("_", " ").strip() or filename
    doc_key = _slug_key("doc", filename)
    nodes: list[GraphNodeInput] = [
        GraphNodeInput(
            entity_key=doc_key,
            entity_type="document",
            name=doc_title,
            summary=text[:600],
        )
    ]
    edges: list[GraphEdgeInput] = []

    blocks = [b.strip() for b in re.split(r"\n{2,}", text) if b.strip()]
    for idx, block in enumerate(blocks[:60], start=1):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        heading = re.sub(r"^#+\s*", "", lines[0])[:120]
        sec_key = _slug_key("section", f"{filename}_{idx}")
        nodes.append(
            GraphNodeInput(
                entity_key=sec_key,
                entity_type="section",
                name=heading,
                summary=block[:1200],
            )
        )
        edges.append(GraphEdgeInput(from_key=doc_key, relation="HAS_SECTION", to_key=sec_key))

    return nodes, edges
