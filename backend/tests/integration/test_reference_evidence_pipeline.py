"""Reference evidence on a small fixture repo with KNOWN exact counts.

The fixture has: internal imports, one stdlib import, one third-party import,
one unresolved relative import, an ambiguous call (same name in two files), a
call to an unknown/external method, a builtin call, recursion, and a duplicate
import. Every source reference must be represented exactly once, as an edge or
as one reference row.
"""

from __future__ import annotations

from cortex.graph.domain.entities import RelationshipType
from cortex.graph.domain.references import ReferenceKind, Resolution
from cortex.pipeline.infrastructure.ast_parser import ASTParser
from cortex.pipeline.infrastructure.coverage import compute_coverage
from cortex.pipeline.infrastructure.graph_builder import GraphBuilder

FILES = {
    "app/util.py": (
        "def helper():\n"
        "    return 1\n"
        "\n"
        "def shared():\n"
        "    return 2\n"
    ),
    "app/other.py": (
        "def shared():\n"
        "    return 3\n"
    ),
    "app/base.py": (
        "class Base:\n"
        "    pass\n"
    ),
    "app/main.py": (
        "import os\n"
        "import requests\n"
        "from app.util import helper\n"
        "from app.util import shared as s2\n"
        "from .missing import nothing\n"
        "from app.base import Base\n"
        "\n"
        "class Child(Base):\n"
        "    pass\n"
        "\n"
        "class Oops(Exception):\n"
        "    pass\n"
        "\n"
        "def run():\n"
        "    helper()\n"
        "    shared()\n"
        "    len([])\n"
        "    some_unknown_method()\n"
        "    run()\n"
    ),
}


def _build():
    parser = ASTParser()
    parsed = [parser.parse(src, path) for path, src in FILES.items()]
    result = GraphBuilder(job_id="job-evidence-0001", repo_url="https://github.com/x/fixture").build(parsed)
    return parsed, result


def _refs(result, kind=None, resolution=None):
    return [
        r for r in result.references
        if (kind is None or r.kind is kind) and (resolution is None or r.resolution is resolution)
    ]


def test_edges_carry_call_site_line_reason_and_confidence():
    _, result = _build()
    calls = [e for e in result.edges if e.relationship is RelationshipType.CALLS]
    helper_edge = next(e for e in calls if e.properties.get("source_line") == 15)
    assert helper_edge.properties["resolution_reason"] == "qualified_exact"
    assert helper_edge.properties["source_file"] == "app/main.py"
    assert helper_edge.properties["source_line"] == 15  # the helper() call site, not the def line
    assert helper_edge.properties["confidence"] == 0.95
    assert helper_edge.properties["reference_count"] == 1


def test_import_edge_uses_import_statement_line():
    _, result = _build()
    imports = [e for e in result.edges if e.relationship is RelationshipType.IMPORTS]
    util = next(e for e in imports if e.properties.get("source_line") == 3)
    # `from app.util import helper` (line 3) and `... shared as s2` (line 4) are
    # one edge standing for two resolved references.
    assert util.properties["reference_count"] == 2
    assert util.properties["resolution_reason"] == "import_resolved"


def test_ambiguous_call_is_not_guessed_and_lists_candidates():
    _, result = _build()
    amb = _refs(result, ReferenceKind.CALL, Resolution.AMBIGUOUS)
    assert len(amb) == 1
    assert amb[0].target_name == "shared"
    assert amb[0].candidates == ("app/other.py::shared", "app/util.py::shared")
    assert amb[0].source_line == 16


def test_external_and_unresolved_imports_are_classified():
    _, result = _build()
    imports = {r.target_name: r for r in _refs(result, ReferenceKind.IMPORT)}
    assert imports["os"].resolution is Resolution.RESOLVED_EXTERNAL
    assert imports["os"].reason == "stdlib"
    assert imports["requests"].resolution is Resolution.RESOLVED_EXTERNAL
    # The parser stores relative imports without the leading dot (is_relative=True).
    assert imports["missing"].resolution is Resolution.UNRESOLVED
    assert imports["missing"].reason == "relative_import_not_found"
    assert imports["os"].source_line == 1


def test_builtin_and_unknown_calls_are_external_with_reason():
    _, result = _build()
    calls = {r.target_name: r for r in _refs(result, ReferenceKind.CALL)}
    assert calls["len"].reason == "builtin"
    assert calls["some_unknown_method"].reason == "no_internal_definition"
    assert calls["some_unknown_method"].resolution is Resolution.RESOLVED_EXTERNAL


def test_inheritance_internal_edge_and_external_base():
    _, result = _build()
    inherits = [e for e in result.edges if e.relationship is RelationshipType.INHERITS]
    assert len(inherits) == 1
    assert inherits[0].properties["resolution_reason"] == "repo_unique_class"
    external = _refs(result, ReferenceKind.INHERIT)
    assert [(r.target_name, r.reason) for r in external] == [("Exception", "builtin")]


def test_exact_metrics_on_fixture():
    _, result = _build()
    m = result.reference_metrics()
    # internal resolved: helper call, 2 util imports (1 edge, count 2), app.base
    # import, Base inheritance, recursion = 1 + 2 + 1 + 1 + 1
    assert m.internal_resolved == 6
    assert m.internal_ambiguous == 1  # shared()
    assert m.internal_unresolved == 1  # .missing
    assert m.external == 5  # os, requests, len, some_unknown_method, Exception
    assert m.internal_total == 8
    assert m.internal_resolution_rate == 6 / 8


def test_every_reference_is_an_edge_or_a_row_never_both():
    _, result = _build()
    m = result.reference_metrics()
    seen = m.internal_resolved + m.internal_ambiguous + m.internal_unresolved + m.external
    # Known source references in the fixture: 7 imports (os, requests, 2 util,
    # .missing, app.base ... counted per statement) + 6 calls + 3 bases.
    # imports: os, requests, util(helper), util(shared), .missing, base = 6
    # calls: helper, shared, len, some_unknown_method, run = 5
    # bases: Base, Exception = 2
    assert seen == 6 + 5 + 2
    ids = [r.id for r in result.references]
    assert len(ids) == len(set(ids))


def test_repository_node_carries_flat_metrics():
    _, result = _build()
    repo = next(n for n in result.nodes if n.node_type.value == "Repository")
    assert repo.properties["ref_internal_resolved"] == 6
    assert repo.properties["ref_internal_total"] == 8
    assert repo.properties["ref_internal_resolution_rate"] == 0.75
    assert repo.properties["ref_internal_rate_defined"] is True


def test_coverage_carries_split_and_rate():
    parsed, result = _build()
    cov = compute_coverage(parsed, result, skipped_files=["big/a.py"])
    assert cov.internal_resolved == 6
    assert cov.external_references == 5
    assert cov.files_skipped == 1
    summary = cov.summary()
    assert summary["internal_resolution_rate"] == 0.75


def test_no_internal_references_gives_null_rate_not_100_percent():
    parser = ASTParser()
    parsed = [parser.parse("import os\nprint(os.getcwd())\n", "solo.py")]
    result = GraphBuilder("job-evidence-0002", "https://github.com/x/solo").build(parsed)
    m = result.reference_metrics()
    assert m.internal_total == 0
    assert m.internal_resolution_rate is None
    cov = compute_coverage(parsed, result)
    assert cov.summary()["internal_resolution_rate"] is None
    repo = next(n for n in result.nodes if n.node_type.value == "Repository")
    assert repo.properties["ref_internal_rate_defined"] is False
    assert "ref_internal_resolution_rate" not in repo.properties


def test_per_function_call_cap_is_counted_not_silent():
    calls = "\n".join(f"    f{i}()" for i in range(18))
    defs = "\n".join(f"def f{i}():\n    return {i}\n" for i in range(18))
    src_main = f"{defs}\ndef run():\n{calls}\n"
    parser = ASTParser()
    parsed = [parser.parse(src_main, "capped.py")]
    # 18 distinct targets is below the 25-edge cap, so nothing is dropped.
    result = GraphBuilder("job-evidence-0003", "https://github.com/x/c").build(parsed)
    assert result.reference_metrics().not_analyzed_cap == 0

    many = "\n".join(f"    g{i}()" for i in range(30))
    parsed = [parser.parse(f"def run():\n{many}\n", "toomany.py")]
    result = GraphBuilder("job-evidence-0004", "https://github.com/x/d").build(parsed)
    # The parser keeps 20 unique targets and reports the 10 it dropped.
    assert result.reference_metrics().not_analyzed_cap == 10
