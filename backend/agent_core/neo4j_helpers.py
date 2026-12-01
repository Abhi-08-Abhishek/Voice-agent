from __future__ import annotations

import re

NEO4J_ENTITY_LABEL = "KBEntity"
NEO4J_ALLOWED_SCHEMES: tuple[str, ...] = (
    "neo4j://",
    "neo4j+s://",
    "neo4j+ssc://",
    "bolt://",
    "bolt+s://",
    "bolt+ssc://",
)
NEO4J_REL_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,40}$")
NEO4J_SAFE_REL_DEFAULT = "RELATED_TO"

VOICE_NEO4J_SEARCH_CYPHER = f"""
MATCH (n:{NEO4J_ENTITY_LABEL})
WHERE n.org_id = $org_id
  AND n.source_id IN $source_ids
  AND ($tokens_empty = true OR ANY(tok IN $tokens WHERE coalesce(n.search_text, '') CONTAINS tok))
OPTIONAL MATCH (n)-[r]->(nbr:{NEO4J_ENTITY_LABEL} {{org_id: $org_id}})
WITH n, collect(
    DISTINCT CASE WHEN nbr IS NULL THEN NULL ELSE type(r) + ': ' + nbr.name END
)[0..4] AS rels
RETURN n.source_id AS source_id, n.name AS name, n.category AS category,
       n.price AS price, n.currency AS currency, n.in_stock AS in_stock,
       n.summary AS summary, n.action_url AS action_url, rels
LIMIT 12
"""


def normalize_relation_type(raw: str) -> str:
    """Whitelist Cypher relationship names against safe uppercase identifier pattern."""
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", (raw or "").strip().upper()).strip("_")
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"REL_{cleaned}" if cleaned else NEO4J_SAFE_REL_DEFAULT
    cleaned = cleaned[:40]
    if not NEO4J_REL_NAME_RE.match(cleaned):
        return NEO4J_SAFE_REL_DEFAULT
    return cleaned
