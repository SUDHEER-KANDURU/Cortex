"""Exact multi-language parser and graph-builder fixture contracts."""

from cortex.graph.domain.entities import RelationshipType
from cortex.graph.domain.references import ReferenceKind, Resolution
from cortex.pipeline.infrastructure.ast_parser import ASTParser
from cortex.pipeline.infrastructure.graph_builder import GraphBuilder

from tests.fixtures.multilanguage_repos import MULTILANGUAGE_REPOSITORIES

EXPECTED = {
    "javascript": (11, 2),
    "typescript": (11, 2),
    "java": (16, 2),
    "go": (13, 3),
    "csharp": (14, 2),
}


def test_language_fixtures_resolve_imports_calls_and_report_ambiguity():
    parser = ASTParser()
    for language, sources in MULTILANGUAGE_REPOSITORIES.items():
        parsed = [parser.parse(source, path) for path, source in sources.items()]
        assert all(not item.has_errors() for item in parsed), language.value
        graph = GraphBuilder(f"job-{language.value}", "https://github.com/example/fixture").build(
            parsed
        )
        expected_edges, expected_references = EXPECTED[language.value]
        assert len(graph.edges) == expected_edges, language.value
        assert len(graph.references) == expected_references, language.value

        metrics = graph.reference_metrics()
        assert (
            metrics.internal_resolved,
            metrics.internal_ambiguous,
            metrics.internal_unresolved,
            metrics.external,
        ) == (2, 1, 0, 1 if language.value != "go" else 2)
        assert metrics.internal_resolution_rate == 2 / 3
        assert any(edge.relationship is RelationshipType.CALLS for edge in graph.edges)
        assert any(edge.relationship is RelationshipType.IMPORTS for edge in graph.edges)
        assert any(node.node_type.value in {"Class", "Interface"} for node in graph.nodes)
        assert any(
            row.kind is ReferenceKind.CALL
            and row.resolution is Resolution.AMBIGUOUS
            and row.target_name.lower() == ("save" if language.value != "go" else "save")
            for row in graph.references
        )
        assert any(
            row.kind is ReferenceKind.IMPORT and row.resolution is Resolution.RESOLVED_EXTERNAL
            for row in graph.references
        )
