"""Pydantic models for the Graph API."""

from datetime import datetime
from pydantic import BaseModel
from cortex.graph.domain.entities import (
    GraphNode,
    GraphEdge,
    NodeType,
    RelationshipType,
)


class GraphNodeCreate(BaseModel):
    id: str
    label: str
    node_type: NodeType
    properties: dict[str, str | int | float | bool] | None = None


class GraphEdgeCreate(BaseModel):
    id: str
    source_id: str
    target_id: str
    relationship: RelationshipType
    properties: dict[str, str | int | float | bool] | None = None


class GraphNodeResponse(BaseModel):
    id: str
    label: str
    node_type: NodeType
    job_id: str
    properties: dict[str, str | int | float | bool]
    created_at: datetime

    model_config = {"from_attributes": True}

    @classmethod
    def from_node(cls, node: GraphNode) -> "GraphNodeResponse":
        return cls(
            id=node.id,
            label=node.label,
            node_type=node.node_type,
            job_id=node.job_id,
            properties=node.properties,
            created_at=node.created_at,
        )


class GraphEdgeResponse(BaseModel):
    id: str
    source_id: str
    target_id: str
    relationship: RelationshipType
    job_id: str
    properties: dict[str, str | int | float | bool]
    created_at: datetime

    model_config = {"from_attributes": True}

    @classmethod
    def from_edge(cls, edge: GraphEdge) -> "GraphEdgeResponse":
        return cls(
            id=edge.id,
            source_id=edge.source_id,
            target_id=edge.target_id,
            relationship=edge.relationship,
            job_id=edge.job_id,
            properties=edge.properties,
            created_at=edge.created_at,
        )


class GraphResponse(BaseModel):
    nodes: list[GraphNodeResponse]
    edges: list[GraphEdgeResponse]
    node_count: int
    edge_count: int

    @classmethod
    def from_graph(
        cls,
        nodes: list[GraphNode],
        edges: list[GraphEdge],
    ) -> "GraphResponse":
        return cls(
            nodes=[GraphNodeResponse.from_node(n) for n in nodes],
            edges=[GraphEdgeResponse.from_edge(e) for e in edges],
            node_count=len(nodes),
            edge_count=len(edges),
        )


class ReferenceMetricsResponse(BaseModel):
    """Honest reference-resolution split for one analysis.

    ``internal_resolution_rate`` is ``None`` (not 100%) when the analysis has no
    internal references, and for jobs analysed before reference evidence existed
    (``available`` is False for those).
    """

    available: bool
    internal_resolved: int = 0
    internal_ambiguous: int = 0
    internal_unresolved: int = 0
    internal_total: int = 0
    external_references: int = 0
    references_not_analyzed_cap: int = 0
    coverage_gaps: int = 0
    internal_resolution_rate: float | None = None


class GraphReferenceResponse(BaseModel):
    id: str
    source_node_id: str
    source_file: str
    source_line: int | None
    kind: str
    target_name: str
    resolution: str
    reason: str
    candidates: list[str]


class GraphReferencesResponse(BaseModel):
    references: list[GraphReferenceResponse]
    limit: int
    offset: int
