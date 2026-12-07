"""Shared guards for deterministic graph-backed report generators."""

from __future__ import annotations

from cortex.graph.domain.entities import NodeType
from cortex.pipeline.infrastructure.graph_builder import GraphBuildResult


def graph_is_tiny(graph: GraphBuildResult) -> bool:
    """Return true when fewer than two source-file nodes exist."""
    return len(graph.nodes_by_type(NodeType.FILE)) < 2


def insufficient_structure_report(title: str, repo_name: str) -> str:
    """Render the shared honest result for empty and one-file graphs."""
    return (
        f"# {title} - {repo_name}\n\n"
        "Not enough structure detected in the graph (fewer than two file nodes).\n"
    )
