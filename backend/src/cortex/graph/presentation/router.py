"""Graph API router — complete and production-ready."""

from fastapi import APIRouter, HTTPException, Query, Depends
from cortex.graph.application.use_cases import GraphService
from cortex.graph.infrastructure.sqlite_repository import SQLiteGraphRepository
from cortex.config import get_settings
from cortex.graph.domain.entities import NodeType, RelationshipType
from cortex.graph.presentation.models import (
    GraphNodeCreate,
    GraphEdgeCreate,
    GraphNodeResponse,
    GraphEdgeResponse,
    GraphResponse,
    GraphReferenceResponse,
    GraphReferencesResponse,
    ReferenceMetricsResponse,
)
from cortex.graph.domain.references import Resolution
from shared.exceptions import NotFoundError, ValidationError

from cortex.jobs.presentation.ownership import require_job_owner

router = APIRouter(prefix="/graph", tags=["graph"], dependencies=[Depends(require_job_owner)])

_repository = SQLiteGraphRepository(get_settings().database_url)


def get_graph_service() -> GraphService:
    return GraphService(_repository)


@router.post(
    "/jobs/{job_id}/nodes",
    response_model=GraphNodeResponse,
    status_code=201,
    summary="Add a node to the knowledge graph",
)
async def add_node(
    job_id: str,
    request: GraphNodeCreate,
    service: GraphService = Depends(get_graph_service),
) -> GraphNodeResponse:
    try:
        node = await service.add_node(
            job_id=job_id,
            node_id=request.id,
            label=request.label,
            node_type=request.node_type,
            properties=request.properties or {},
        )
        return GraphNodeResponse.from_node(node)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.post(
    "/jobs/{job_id}/edges",
    response_model=GraphEdgeResponse,
    status_code=201,
    summary="Add an edge to the knowledge graph",
)
async def add_edge(
    job_id: str,
    request: GraphEdgeCreate,
    service: GraphService = Depends(get_graph_service),
) -> GraphEdgeResponse:
    try:
        edge = await service.add_edge(
            job_id=job_id,
            edge_id=request.id,
            source_id=request.source_id,
            target_id=request.target_id,
            relationship=request.relationship,
            properties=request.properties or {},
        )
        return GraphEdgeResponse.from_edge(edge)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get(
    "/jobs/{job_id}",
    response_model=GraphResponse,
    summary="Get full graph for a job",
    description="Returns all nodes and edges for a job.",
)
async def get_graph(
    job_id: str,
    service: GraphService = Depends(get_graph_service),
) -> GraphResponse:
    nodes, edges = await service.get_graph_for_job(job_id)
    return GraphResponse.from_graph(nodes, edges)


@router.get(
    "/jobs/{job_id}/reference-metrics",
    response_model=ReferenceMetricsResponse,
    summary="Honest reference-resolution metrics",
    description=(
        "Internal resolved/ambiguous/unresolved vs. external reference counts "
        "for an analysis. Jobs analysed before this evidence existed report "
        "available=false instead of a made-up rate."
    ),
)
async def get_reference_metrics(job_id: str) -> ReferenceMetricsResponse:
    repos = await _repository.get_nodes_by_type(job_id, NodeType.REPOSITORY)
    props = repos[0].properties if repos else {}
    if "ref_internal_total" not in props:
        return ReferenceMetricsResponse(available=False)
    rate = props.get("ref_internal_resolution_rate")
    return ReferenceMetricsResponse(
        available=True,
        internal_resolved=int(props.get("ref_internal_resolved", 0)),
        internal_ambiguous=int(props.get("ref_internal_ambiguous", 0)),
        internal_unresolved=int(props.get("ref_internal_unresolved", 0)),
        internal_total=int(props.get("ref_internal_total", 0)),
        external_references=int(props.get("ref_external_references", 0)),
        references_not_analyzed_cap=int(props.get("ref_references_not_analyzed_cap", 0)),
        coverage_gaps=int(props.get("ref_coverage_gaps", 0)),
        internal_resolution_rate=float(rate) if rate is not None else None,
    )


@router.get(
    "/jobs/{job_id}/references",
    response_model=GraphReferencesResponse,
    summary="References that are not internal graph edges",
    description="External, ambiguous or unresolved references, with file and line.",
)
async def get_references(
    job_id: str,
    resolution: Resolution | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> GraphReferencesResponse:
    rows = await _repository.get_references_by_job(
        job_id, resolution=resolution, limit=limit, offset=offset
    )
    return GraphReferencesResponse(
        references=[
            GraphReferenceResponse(
                id=r.id,
                source_node_id=r.source_node_id,
                source_file=r.source_file,
                source_line=r.source_line,
                kind=r.kind.value,
                target_name=r.target_name,
                resolution=r.resolution.value,
                reason=r.reason,
                candidates=list(r.candidates),
            )
            for r in rows
        ],
        limit=limit,
        offset=offset,
    )


@router.get(
    "/nodes",
    response_model=list[GraphNodeResponse],
    summary="Query graph nodes",
    description="Returns nodes filtered by job_id and optionally node_type.",
)
async def get_nodes(
    job_id: str = Query(...),
    node_type: NodeType | None = Query(default=None),
    service: GraphService = Depends(get_graph_service),
) -> list[GraphNodeResponse]:
    nodes = await service.get_nodes(job_id=job_id, node_type=node_type)
    return [GraphNodeResponse.from_node(n) for n in nodes]


@router.get(
    "/relationships",
    response_model=list[GraphEdgeResponse],
    summary="Query graph relationships",
    description="Returns edges filtered by job_id and optionally relationship type.",
)
async def get_edges(
    job_id: str = Query(...),
    relationship: RelationshipType | None = Query(default=None),
    service: GraphService = Depends(get_graph_service),
) -> list[GraphEdgeResponse]:
    edges = await service.get_edges(
        job_id=job_id, relationship=relationship
    )
    return [GraphEdgeResponse.from_edge(e) for e in edges]


@router.delete(
    "/jobs/{job_id}",
    summary="Delete graph for a job",
    description="Permanently deletes all nodes and edges for a job.",
)
async def delete_graph(
    job_id: str,
    service: GraphService = Depends(get_graph_service),
) -> dict:
    return await service.delete_graph(job_id)
