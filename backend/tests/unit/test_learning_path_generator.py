from datetime import UTC, datetime

from cortex.graph.domain.entities import GraphEdge, GraphNode, NodeType, RelationshipType
from cortex.pipeline.infrastructure.graph_builder import GraphBuildResult
from cortex.pipeline.infrastructure.learning_path_generator import LearningPathGenerator


def _file(node_id: str, path: str) -> GraphNode:
    return GraphNode(
        id=node_id,
        label=path.rsplit("/", 1)[-1],
        node_type=NodeType.FILE,
        job_id="learning-fixture",
        properties={"path": path},
        created_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_learning_path_orders_internal_dependencies_and_entrypoint_last() -> None:
    foundation = _file("foundation", "src/foundation.py")
    service = _file("service", "src/service.py")
    app = _file("app", "src/main.py")
    graph = GraphBuildResult(
        nodes=[app, service, foundation],
        edges=[
            GraphEdge(
                "service-foundation",
                "service",
                "foundation",
                RelationshipType.IMPORTS,
                "learning-fixture",
            ),
            GraphEdge(
                "app-service", "app", "service", RelationshipType.IMPORTS, "learning-fixture"
            ),
        ],
    )
    generator = LearningPathGenerator()
    first = generator.analyze(graph, "fixture")
    second = generator.analyze(graph, "fixture")
    paths = [step.files[0] for step in first.steps]
    assert paths == ["src/foundation.py", "src/service.py", "src/main.py"]
    assert [step.title for step in first.steps] == [step.title for step in second.steps]
    assert all(path in {node.properties["path"] for node in graph.nodes} for path in paths)


def test_learning_path_reports_tiny_graph_honestly() -> None:
    result = LearningPathGenerator().analyze(GraphBuildResult(), "empty")
    assert result.not_enough_structure
    assert result.steps == []
    assert "Not enough structure detected" in LearningPathGenerator().generate(
        GraphBuildResult(), "empty"
    )
