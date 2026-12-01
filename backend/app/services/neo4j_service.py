from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from typing import Any

from neo4j import AsyncGraphDatabase, RoutingControl
from neo4j.exceptions import AuthError, Neo4jError, ServiceUnavailable
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent_core.neo4j_helpers import (
    NEO4J_ALLOWED_SCHEMES as _ALLOWED_SCHEMES,
)
from agent_core.neo4j_helpers import (
    normalize_relation_type,
)
from app.core.config import Settings
from app.core.exceptions import ValidationDomainError
from app.core.security import SecretCipher
from app.db.models.provider import ProviderConfiguration
from app.services.knowledge_ingestion import lexical_similarity, tokenize


@dataclass(slots=True)
class Neo4jCredentials:
    uri: str
    username: str
    password: str
    database: str = "neo4j"


@dataclass(slots=True)
class GraphNodeInput:
    entity_key: str
    entity_type: str
    name: str
    summary: str
    category: str | None = None
    price: float | None = None
    currency: str | None = None
    in_stock: bool | None = None
    action_url: str | None = None
    attributes: dict[str, Any] | None = None


@dataclass(slots=True)
class GraphEdgeInput:
    from_key: str
    relation: str
    to_key: str
    weight: float = 1.0


def validate_neo4j_credentials(
    credentials: dict[str, Any], config_json: dict[str, Any] | None = None
) -> Neo4jCredentials:
    """Validate Neo4j credential fields explicitly without supplying defaults for secrets."""
    uri = str(credentials.get("uri") or credentials.get("endpoint_url") or "").strip()
    username = str(credentials.get("username") or "").strip()
    password = str(credentials.get("password") or "").strip()
    database = str(
        (config_json or {}).get("database") or credentials.get("database") or "neo4j"
    ).strip()

    if not uri or not uri.startswith(_ALLOWED_SCHEMES):
        schemes = ", ".join(_ALLOWED_SCHEMES)
        raise ValidationDomainError(f"Neo4j URI must start with one of: {schemes}")
    if not username:
        raise ValidationDomainError("Neo4j username is required")
    if not password:
        raise ValidationDomainError("Neo4j password is required")
    if not database:
        raise ValidationDomainError("Neo4j database name is required")
    return Neo4jCredentials(uri=uri, username=username, password=password, database=database)


async def verify_neo4j_connection(creds: Neo4jCredentials) -> int:
    """Verify real connectivity and database access against Neo4j, returning latency in ms."""
    started = time.perf_counter()
    driver = AsyncGraphDatabase.driver(creds.uri, auth=(creds.username, creds.password))
    try:
        await driver.verify_connectivity()
        await driver.execute_query(
            "RETURN 1 AS ok",
            routing_=RoutingControl.READ,
            database_=creds.database,
        )
        return int((time.perf_counter() - started) * 1000)
    except AuthError as exc:
        raise ValidationDomainError(f"Neo4j authentication failed: {exc}") from exc
    except ServiceUnavailable as exc:
        raise ValidationDomainError(f"Neo4j server unreachable at {creds.uri}: {exc}") from exc
    except Neo4jError as exc:
        raise ValidationDomainError(f"Neo4j database error: {exc}") from exc
    except Exception as exc:
        raise ValidationDomainError(f"Neo4j connection failed: {exc}") from exc
    finally:
        await driver.close()


class Neo4jGraphService:
    """Tenant-isolated Neo4j Graph DB client backed by encrypted ProviderConfiguration."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._cipher = SecretCipher(settings.encryption_key)

    async def get_org_credentials(self, organization_id: uuid.UUID) -> Neo4jCredentials:
        """Load active Neo4j credentials for the organization or raise an explicit domain error."""
        stmt = (
            select(ProviderConfiguration)
            .where(
                ProviderConfiguration.organization_id == organization_id,
                ProviderConfiguration.category == "graph",
                ProviderConfiguration.provider_key == "neo4j",
                ProviderConfiguration.is_active.is_(True),
            )
            .order_by(
                ProviderConfiguration.is_default.desc(), ProviderConfiguration.updated_at.desc()
            )
        )
        provider = (await self._session.execute(stmt)).scalars().first()
        if not provider:
            raise ValidationDomainError(
                "No active Neo4j Graph DB configured. Add your Neo4j credentials in Settings "
                "-> Providers."
            )
        decrypted = self._cipher.decrypt_dict(provider.encrypted_credentials)
        return validate_neo4j_credentials(decrypted, provider.config_json)

    async def has_org_graph_provider(self, organization_id: uuid.UUID) -> bool:
        """Check whether an active Neo4j configuration exists for the workspace."""
        stmt = (
            select(ProviderConfiguration.id)
            .where(
                ProviderConfiguration.organization_id == organization_id,
                ProviderConfiguration.category == "graph",
                ProviderConfiguration.provider_key == "neo4j",
                ProviderConfiguration.is_active.is_(True),
            )
            .limit(1)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none() is not None

    async def upsert_document_graph(
        self,
        *,
        organization_id: uuid.UUID,
        source_id: uuid.UUID,
        document_id: uuid.UUID,
        nodes: list[GraphNodeInput],
        edges: list[GraphEdgeInput],
    ) -> dict[str, int]:
        """Persist document-scoped nodes and relationships into Neo4j."""
        creds = await self.get_org_credentials(organization_id)
        org_str = str(organization_id)
        src_str = str(source_id)
        doc_str = str(document_id)

        driver = AsyncGraphDatabase.driver(creds.uri, auth=(creds.username, creds.password))
        try:
            # Ensure composite uniqueness/lookup index exists cleanly
            await driver.execute_query(
                "CREATE INDEX kb_entity_scope IF NOT EXISTS FOR (n:KBEntity) ON (n.org_id, "
                "n.source_id, n.entity_key)",
                routing_=RoutingControl.WRITE,
                database_=creds.database,
            )

            # Remove prior graph nodes created by this specific document revision
            await driver.execute_query(
                "MATCH (n:KBEntity {org_id: $org_id, source_id: $source_id, document_id: "
                "$document_id}) DETACH DELETE n",
                {"org_id": org_str, "source_id": src_str, "document_id": doc_str},
                routing_=RoutingControl.WRITE,
                database_=creds.database,
            )

            if nodes:
                node_rows = [
                    {
                        "entity_key": n.entity_key,
                        "entity_type": n.entity_type,
                        "name": n.name,
                        "summary": n.summary,
                        "category": n.category,
                        "price": n.price,
                        "currency": n.currency,
                        "in_stock": n.in_stock,
                        "action_url": n.action_url,
                        "attributes_json": json.dumps(n.attributes or {}, ensure_ascii=False),
                        "search_text": " ".join(
                            part
                            for part in (
                                n.name,
                                n.entity_type,
                                n.category or "",
                                n.summary,
                                json.dumps(n.attributes or {}, ensure_ascii=False),
                            )
                            if part
                        ).lower(),
                    }
                    for n in nodes
                ]
                await driver.execute_query(
                    """
                    UNWIND $rows AS row
                    MERGE (n:KBEntity {
                        org_id: $org_id, source_id: $source_id, entity_key: row.entity_key
                    })
                    SET n.document_id = $document_id,
                        n.entity_type = row.entity_type,
                        n.name = row.name,
                        n.summary = row.summary,
                        n.category = row.category,
                        n.price = row.price,
                        n.currency = row.currency,
                        n.in_stock = row.in_stock,
                        n.action_url = row.action_url,
                        n.attributes_json = row.attributes_json,
                        n.search_text = row.search_text
                    """,
                    {
                        "org_id": org_str,
                        "source_id": src_str,
                        "document_id": doc_str,
                        "rows": node_rows,
                    },
                    routing_=RoutingControl.WRITE,
                    database_=creds.database,
                )

            edges_written = 0
            if edges:
                by_rel: dict[str, list[dict[str, Any]]] = {}
                for edge in edges:
                    rel_name = normalize_relation_type(edge.relation)
                    by_rel.setdefault(rel_name, []).append(
                        {"from_key": edge.from_key, "to_key": edge.to_key, "weight": edge.weight}
                    )

                for rel_name, rel_rows in by_rel.items():
                    # rel_name is strictly validated against ^[A-Z][A-Z0-9_]{1,40}$
                    cypher = f"""
                    UNWIND $rows AS e
                    MATCH (a:KBEntity {{
                        org_id: $org_id, source_id: $source_id, entity_key: e.from_key
                    }})
                    MATCH (b:KBEntity {{
                        org_id: $org_id, source_id: $source_id, entity_key: e.to_key
                    }})
                    MERGE (a)-[r:{rel_name} {{org_id: $org_id, source_id: $source_id}}]->(b)
                    SET r.weight = e.weight, r.document_id = $document_id
                    """
                    await driver.execute_query(
                        cypher,
                        {
                            "org_id": org_str,
                            "source_id": src_str,
                            "document_id": doc_str,
                            "rows": rel_rows,
                        },
                        routing_=RoutingControl.WRITE,
                        database_=creds.database,
                    )
                    edges_written += len(rel_rows)

            return {"nodes": len(nodes), "edges": edges_written}
        except Neo4jError as exc:
            raise ValidationDomainError(f"Neo4j ingestion failed: {exc}") from exc
        finally:
            await driver.close()

    async def delete_source_or_document(
        self,
        *,
        organization_id: uuid.UUID,
        source_id: uuid.UUID,
        document_id: uuid.UUID | None = None,
    ) -> None:
        """Delete Neo4j nodes scoped to a knowledge source or single document if Neo4j is active."""
        if not await self.has_org_graph_provider(organization_id):
            return
        creds = await self.get_org_credentials(organization_id)
        driver = AsyncGraphDatabase.driver(creds.uri, auth=(creds.username, creds.password))
        try:
            if document_id is not None:
                await driver.execute_query(
                    "MATCH (n:KBEntity {org_id: $org_id, source_id: $source_id, document_id: "
                    "$document_id}) DETACH DELETE n",
                    {
                        "org_id": str(organization_id),
                        "source_id": str(source_id),
                        "document_id": str(document_id),
                    },
                    routing_=RoutingControl.WRITE,
                    database_=creds.database,
                )
            else:
                await driver.execute_query(
                    "MATCH (n:KBEntity {org_id: $org_id, source_id: $source_id}) DETACH DELETE n",
                    {"org_id": str(organization_id), "source_id": str(source_id)},
                    routing_=RoutingControl.WRITE,
                    database_=creds.database,
                )
        finally:
            await driver.close()

    async def query_graph(
        self,
        *,
        organization_id: uuid.UUID,
        source_ids: list[uuid.UUID],
        query: str,
        top_k: int = 5,
        max_price: float | None = None,
        min_price: float | None = None,
        category: str | None = None,
        in_stock_only: bool = False,
    ) -> list[dict[str, Any]]:
        """Query Neo4j KBEntity nodes + 1-hop relationships with structured attribute filters."""
        if not source_ids:
            return []
        creds = await self.get_org_credentials(organization_id)
        tokens = [t for t in tokenize(query) if len(t) >= 2]
        source_strs = [str(sid) for sid in source_ids]

        cypher = """
        MATCH (n:KBEntity)
        WHERE n.org_id = $org_id
          AND n.source_id IN $source_ids
          AND ($category IS NULL OR toLower(coalesce(n.category, '')) CONTAINS toLower($category))
          AND ($max_price IS NULL OR n.price IS NULL OR n.price <= $max_price)
          AND ($min_price IS NULL OR n.price IS NULL OR n.price >= $min_price)
          AND ($in_stock_only = false OR coalesce(n.in_stock, true) = true)
          AND (
              size($tokens) = 0
              OR ANY(tok IN $tokens WHERE coalesce(n.search_text, '') CONTAINS tok)
          )
        OPTIONAL MATCH (n)-[r]->(nbr:KBEntity {org_id: $org_id})
        WITH n, collect(DISTINCT CASE
            WHEN nbr IS NULL THEN NULL
            ELSE {
                relation: type(r),
                direction: 'out',
                entity_key: nbr.entity_key,
                entity_type: nbr.entity_type,
                name: nbr.name,
                price: nbr.price,
                in_stock: nbr.in_stock,
                action_url: nbr.action_url
            }
        END) AS out_rels
        OPTIONAL MATCH (in_nbr:KBEntity {org_id: $org_id})-[ir]->(n)
        WITH n, out_rels, collect(DISTINCT CASE
            WHEN in_nbr IS NULL THEN NULL
            ELSE {
                relation: type(ir),
                direction: 'in',
                entity_key: in_nbr.entity_key,
                entity_type: in_nbr.entity_type,
                name: in_nbr.name,
                price: in_nbr.price,
                in_stock: in_nbr.in_stock,
                action_url: in_nbr.action_url
            }
        END) AS in_rels
        RETURN n.entity_key AS entity_key,
               n.source_id AS source_id,
               n.document_id AS document_id,
               n.entity_type AS entity_type,
               n.name AS name,
               n.summary AS summary,
               n.category AS category,
               n.price AS price,
               n.currency AS currency,
               n.in_stock AS in_stock,
               n.action_url AS action_url,
               n.attributes_json AS attributes_json,
               [x IN out_rels + in_rels WHERE x IS NOT NULL][0..8] AS relations
        LIMIT 60
        """

        driver = AsyncGraphDatabase.driver(creds.uri, auth=(creds.username, creds.password))
        try:
            records, _, _ = await driver.execute_query(
                cypher,
                {
                    "org_id": str(organization_id),
                    "source_ids": source_strs,
                    "tokens": tokens,
                    "category": category,
                    "max_price": max_price,
                    "min_price": min_price,
                    "in_stock_only": in_stock_only,
                },
                routing_=RoutingControl.READ,
                database_=creds.database,
            )
        except Neo4jError as exc:
            raise ValidationDomainError(f"Neo4j query failed: {exc}") from exc
        finally:
            await driver.close()

        results: list[dict[str, Any]] = []
        for rec in records:
            attrs_raw = rec.get("attributes_json") or "{}"
            try:
                attrs = json.loads(attrs_raw) if isinstance(attrs_raw, str) else dict(attrs_raw)
            except Exception:
                attrs = {}
            searchable = (
                f"{rec.get('name', '')} {rec.get('category', '')} {rec.get('summary', '')} "
                f"{attrs_raw}"
            )
            score = lexical_similarity(query, searchable)
            if (
                rec.get("price") is not None
                and max_price is not None
                and float(rec["price"]) <= max_price
            ):
                score = min(1.0, score + 0.15)
            results.append(
                {
                    "entity_key": str(rec.get("entity_key") or ""),
                    "source_id": str(rec.get("source_id") or ""),
                    "document_id": str(rec.get("document_id") or ""),
                    "entity_type": str(rec.get("entity_type") or "entity"),
                    "name": str(rec.get("name") or ""),
                    "summary": str(rec.get("summary") or ""),
                    "category": rec.get("category"),
                    "price": rec.get("price"),
                    "currency": rec.get("currency"),
                    "in_stock": rec.get("in_stock"),
                    "action_url": rec.get("action_url"),
                    "attributes": attrs,
                    "relations": list(rec.get("relations") or []),
                    "score": round(score, 4),
                }
            )

        results.sort(key=lambda r: (r["score"], len(r["relations"])), reverse=True)
        return results[:top_k]
