"""SQLite graph repository — persists knowledge graph nodes and edges.
Replaces InMemoryGraphRepository with real storage.
Uses the shared SQLAlchemy async engine as jobs and artifacts."""

from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
)
from sqlalchemy import select, delete, func, text
from cortex.db import get_engine
from cortex.graph.domain.entities import (
    GraphNode,
    GraphEdge,
    NodeType,
    RelationshipType,
)
from cortex.graph.domain.interfaces import AbstractGraphRepository
from cortex.graph.domain.references import (
    GraphReference,
    ReferenceKind,
    Resolution,
)
from cortex.schema.models import GraphNodeModel, GraphEdgeModel, GraphReferenceModel
from shared.exceptions import InfrastructureError, ValidationError
import structlog
import json

logger = structlog.get_logger()


def _model_to_node(model: GraphNodeModel) -> GraphNode:
    """Convert SQLAlchemy model to domain entity."""
    try:
        props = (
            json.loads(model.properties)
            if isinstance(model.properties, str)
            else model.properties or {}
        )
    except Exception:
        props = {}

    return GraphNode(
        id=model.id,
        label=model.label,
        node_type=NodeType(model.node_type),
        job_id=model.job_id,
        properties=props,
        created_at=model.created_at,
    )


def _node_to_model(node: GraphNode) -> GraphNodeModel:
    """Convert domain entity to SQLAlchemy model."""
    return GraphNodeModel(
        id=node.id,
        label=node.label,
        node_type=node.node_type.value,
        job_id=node.job_id,
        properties=node.properties,
        created_at=node.created_at,
    )


def _model_to_edge(model: GraphEdgeModel) -> GraphEdge:
    """Convert SQLAlchemy model to domain entity."""
    try:
        props = (
            json.loads(model.properties)
            if isinstance(model.properties, str)
            else model.properties or {}
        )
    except Exception:
        props = {}

    return GraphEdge(
        id=model.id,
        source_id=model.source_id,
        target_id=model.target_id,
        relationship=RelationshipType(model.relationship),
        job_id=model.job_id,
        properties=props,
        created_at=model.created_at,
    )


def _edge_to_model(edge: GraphEdge) -> GraphEdgeModel:
    """Convert domain entity to SQLAlchemy model."""
    return GraphEdgeModel(
        id=edge.id,
        source_id=edge.source_id,
        target_id=edge.target_id,
        relationship=edge.relationship.value,
        job_id=edge.job_id,
        properties=edge.properties,
        created_at=edge.created_at,
    )


class SQLiteGraphRepository(AbstractGraphRepository):
    """SQLite implementation of AbstractGraphRepository.

    Stores graph nodes and edges in the same cortex.db file
    as jobs and artifacts. No Neo4j or Docker required.

    When you're ready for Neo4j later, swap this for
    Neo4jGraphRepository — the interface is identical.
    """

    def __init__(self, database_url: str) -> None:
        self._engine = get_engine(database_url)
        self._session_factory = async_sessionmaker(
            self._engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

    async def save_nodes_bulk(self, nodes: list[GraphNode]) -> None:
        """Persist all nodes for a job using ON CONFLICT DO UPDATE.

        Uses raw SQL ON CONFLICT DO UPDATE (SQLite upsert) so the ORM identity
        map never interferes. Safe to call multiple times — retries just
        overwrite the previous attempt.
        """
        if not nodes:
            return
        job_id = nodes[0].job_id
        async with self._session_factory() as session:
            try:
                # Build batch of dicts for bulk insert
                rows = [
                    {
                        "id":         node.id,
                        "label":      node.label,
                        "node_type":  node.node_type.value,
                        "job_id":     node.job_id,
                        "properties": json.dumps(node.properties or {}),
                        "created_at": node.created_at.isoformat()
                        if hasattr(node.created_at, "isoformat")
                        else str(node.created_at),
                    }
                    for node in nodes
                ]
                # ON CONFLICT DO UPDATE — atomically upserts every row
                await session.execute(
                    text(
                        "INSERT INTO graph_nodes "
                        "(id, label, node_type, job_id, properties, created_at) "
                        "VALUES (:id, :label, :node_type, :job_id, :properties, :created_at) "
                        "ON CONFLICT(id) DO UPDATE SET label=excluded.label, "
                        "node_type=excluded.node_type, properties=excluded.properties "
                        "WHERE graph_nodes.job_id=excluded.job_id"
                    ),
                    rows,
                )
                await session.commit()
                logger.info(
                    "nodes_bulk_saved",
                    job_id=job_id,
                    count=len(nodes),
                )
            except Exception as e:
                await session.rollback()
                raise InfrastructureError(
                    f"Failed to bulk-save {len(nodes)} nodes: {e}"
                )

    async def save_edges_bulk(self, edges: list[GraphEdge]) -> None:
        """Persist all edges for a job using ON CONFLICT DO UPDATE.

        Same approach as save_nodes_bulk — raw SQL upsert, ORM-safe.
        """
        if not edges:
            return
        job_id = edges[0].job_id
        async with self._session_factory() as session:
            try:
                rows = [
                    {
                        "id":           edge.id,
                        "source_id":    edge.source_id,
                        "target_id":    edge.target_id,
                        "relationship": edge.relationship.value,
                        "job_id":       edge.job_id,
                        "properties":   json.dumps(edge.properties or {}),
                        "created_at":   edge.created_at.isoformat()
                        if hasattr(edge.created_at, "isoformat")
                        else str(edge.created_at),
                    }
                    for edge in edges
                ]
                await session.execute(
                    text(
                        "INSERT INTO graph_edges "
                        "(id, source_id, target_id, relationship, job_id, properties, created_at) "
                        "VALUES (:id, :source_id, :target_id, :relationship, :job_id, :properties, :created_at) "
                        "ON CONFLICT(id) DO UPDATE SET source_id=excluded.source_id, "
                        "target_id=excluded.target_id, relationship=excluded.relationship, "
                        "properties=excluded.properties WHERE graph_edges.job_id=excluded.job_id"
                    ),
                    rows,
                )
                await session.commit()
                logger.info(
                    "edges_bulk_saved",
                    job_id=job_id,
                    count=len(edges),
                )
            except Exception as e:
                await session.rollback()
                raise InfrastructureError(
                    f"Failed to bulk-save {len(edges)} edges: {e}"
                )

    async def save_references_bulk(self, references: list[GraphReference]) -> None:
        """Persist non-edge references for a job (idempotent upsert by id)."""
        if not references:
            return
        async with self._session_factory() as session:
            try:
                rows = [
                    {
                        "id": r.id,
                        "job_id": r.job_id,
                        "source_node_id": r.source_node_id,
                        "source_file": r.source_file,
                        "source_line": r.source_line,
                        "kind": r.kind.value,
                        "target_name": r.target_name[:300],
                        "resolution": r.resolution.value,
                        "reason": r.reason,
                        "candidates": json.dumps(list(r.candidates)),
                    }
                    for r in references
                ]
                await session.execute(
                    text(
                        "INSERT INTO graph_references "
                        "(id, job_id, source_node_id, source_file, source_line, kind, "
                        "target_name, resolution, reason, candidates) "
                        "VALUES (:id, :job_id, :source_node_id, :source_file, :source_line, "
                        ":kind, :target_name, :resolution, :reason, :candidates) "
                        "ON CONFLICT(id) DO UPDATE SET resolution=excluded.resolution, "
                        "reason=excluded.reason, candidates=excluded.candidates "
                        "WHERE graph_references.job_id=excluded.job_id"
                    ),
                    rows,
                )
                await session.commit()
                logger.info(
                    "references_bulk_saved",
                    job_id=references[0].job_id,
                    count=len(references),
                )
            except Exception as e:
                await session.rollback()
                raise InfrastructureError(
                    f"Failed to bulk-save {len(references)} references: {e}"
                )

    async def get_references_by_job(
        self,
        job_id: str,
        resolution: Resolution | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[GraphReference]:
        """Return stored references for a job (newest schema; legacy jobs: [])."""
        async with self._session_factory() as session:
            query = select(GraphReferenceModel).where(GraphReferenceModel.job_id == job_id)
            if resolution is not None:
                query = query.where(GraphReferenceModel.resolution == resolution.value)
            query = query.order_by(
                GraphReferenceModel.source_file,
                GraphReferenceModel.source_line,
                GraphReferenceModel.id,
            ).limit(max(1, min(limit, 1000))).offset(max(0, offset))
            result = await session.execute(query)
            out: list[GraphReference] = []
            for m in result.scalars().all():
                cands = m.candidates
                if isinstance(cands, str):
                    try:
                        cands = json.loads(cands)
                    except Exception:
                        cands = []
                out.append(GraphReference(
                    id=m.id,
                    job_id=m.job_id,
                    source_node_id=m.source_node_id,
                    source_file=m.source_file or "",
                    source_line=m.source_line,
                    kind=ReferenceKind(m.kind),
                    target_name=m.target_name,
                    resolution=Resolution(m.resolution),
                    reason=m.reason,
                    candidates=tuple(cands or ()),
                ))
            return out

    async def save_node(self, node: GraphNode) -> GraphNode:
        async with self._session_factory() as session:
            try:
                table = GraphNodeModel.__table__
                statement = insert(table).values(
                    id=node.id, label=node.label, node_type=node.node_type.value,
                    job_id=node.job_id, properties=node.properties, created_at=node.created_at,
                )
                result = await session.execute(statement.on_conflict_do_update(
                    index_elements=[table.c.id],
                    set_={
                        "label": statement.excluded.label,
                        "node_type": statement.excluded.node_type,
                        "properties": statement.excluded.properties,
                    },
                    where=table.c.job_id == node.job_id,
                ))
                if result.rowcount != 1:
                    raise ValidationError("Node ID is already assigned to another job")
                await session.commit()
                return node
            except ValidationError:
                raise
            except Exception as e:
                await session.rollback()
                raise InfrastructureError(
                    f"Failed to save node {node.id}: {e}"
                ) from e

    async def save_edge(self, edge: GraphEdge) -> GraphEdge:
        async with self._session_factory() as session:
            try:
                result = await session.execute(
                    select(GraphEdgeModel).where(
                        GraphEdgeModel.id == edge.id
                    )
                )
                existing = result.scalar_one_or_none()

                if existing and existing.job_id != edge.job_id:
                    raise ValidationError("Edge ID is already assigned to another job")
                if not existing:
                    model = _edge_to_model(edge)
                    session.add(model)
                    await session.commit()

                return edge
            except ValidationError:
                raise
            except Exception as e:
                await session.rollback()
                raise InfrastructureError(
                    f"Failed to save edge {edge.id}: {e}"
                )

    async def get_node_by_id(
        self, node_id: str
    ) -> GraphNode | None:
        async with self._session_factory() as session:
            result = await session.execute(
                select(GraphNodeModel).where(
                    GraphNodeModel.id == node_id
                )
            )
            model = result.scalar_one_or_none()
            return _model_to_node(model) if model else None

    async def get_nodes_by_job(
        self, job_id: str
    ) -> list[GraphNode]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(GraphNodeModel).where(
                    GraphNodeModel.job_id == job_id
                )
            )
            return [
                _model_to_node(m)
                for m in result.scalars().all()
            ]

    async def get_nodes_by_type(
        self,
        job_id: str,
        node_type: NodeType,
    ) -> list[GraphNode]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(GraphNodeModel).where(
                    GraphNodeModel.job_id == job_id,
                    GraphNodeModel.node_type == node_type.value,
                )
            )
            return [
                _model_to_node(m)
                for m in result.scalars().all()
            ]

    async def get_edges_by_job(
        self, job_id: str
    ) -> list[GraphEdge]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(GraphEdgeModel).where(
                    GraphEdgeModel.job_id == job_id
                )
            )
            return [
                _model_to_edge(m)
                for m in result.scalars().all()
            ]

    async def get_edges_by_relationship(
        self,
        job_id: str,
        relationship: RelationshipType,
    ) -> list[GraphEdge]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(GraphEdgeModel).where(
                    GraphEdgeModel.job_id == job_id,
                    GraphEdgeModel.relationship == relationship.value,
                )
            )
            return [
                _model_to_edge(m)
                for m in result.scalars().all()
            ]

    async def get_edges_for_node(
        self, node_id: str
    ) -> list[GraphEdge]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(GraphEdgeModel).where(
                    (GraphEdgeModel.source_id == node_id) |
                    (GraphEdgeModel.target_id == node_id)
                )
            )
            return [
                _model_to_edge(m)
                for m in result.scalars().all()
            ]

    async def delete_by_job(
        self, job_id: str
    ) -> tuple[int, int]:
        async with self._session_factory() as session:
            try:
                # Count before deleting using scalar COUNT queries — avoids
                # loading full ORM rows (including JSON properties) just to
                # call len() on them. Same pattern as count_by_job().
                node_count_result = await session.execute(
                    select(func.count())
                    .select_from(GraphNodeModel)
                    .where(GraphNodeModel.job_id == job_id)
                )
                node_count = node_count_result.scalar_one()

                edge_count_result = await session.execute(
                    select(func.count())
                    .select_from(GraphEdgeModel)
                    .where(GraphEdgeModel.job_id == job_id)
                )
                edge_count = edge_count_result.scalar_one()

                await session.execute(
                    delete(GraphReferenceModel).where(
                        GraphReferenceModel.job_id == job_id
                    )
                )
                # Delete edges first (foreign key constraint)
                await session.execute(
                    delete(GraphEdgeModel).where(
                        GraphEdgeModel.job_id == job_id
                    )
                )
                await session.execute(
                    delete(GraphNodeModel).where(
                        GraphNodeModel.job_id == job_id
                    )
                )
                await session.commit()

                logger.info(
                    "graph_deleted_from_sqlite",
                    job_id=job_id,
                    nodes=node_count,
                    edges=edge_count,
                )
                return node_count, edge_count

            except Exception as e:
                await session.rollback()
                raise InfrastructureError(
                    f"Failed to delete graph for job {job_id}: {e}"
                )

    async def count_by_job(self, job_id: str) -> dict[str, int]:
        async with self._session_factory() as session:
            node_result = await session.execute(
                select(func.count())
                .select_from(GraphNodeModel)
                .where(GraphNodeModel.job_id == job_id)
            )
            edge_result = await session.execute(
                select(func.count())
                .select_from(GraphEdgeModel)
                .where(GraphEdgeModel.job_id == job_id)
            )
            return {
                "nodes": node_result.scalar_one(),
                "edges": edge_result.scalar_one(),
            }