from cortex.graph.domain.reference_metrics import compute_reference_metrics
from cortex.graph.domain.references import GraphReference, ReferenceKind, Resolution


def _r(i, resolution, candidates=()):
    return GraphReference(
        id=f"r{i}", job_id="j", source_node_id="n", source_file="f.py", source_line=1,
        kind=ReferenceKind.CALL, target_name=f"t{i}", resolution=resolution,
        reason="x", candidates=candidates,
    )


def test_external_never_inflates_internal_rate():
    refs = [_r(i, Resolution.RESOLVED_EXTERNAL) for i in range(100)]
    m = compute_reference_metrics(resolved_internal=3, references=refs)
    assert m.internal_total == 3
    assert m.internal_resolution_rate == 1.0
    assert m.external == 100


def test_zero_internal_references_is_none_not_100_percent():
    m = compute_reference_metrics(0, [_r(1, Resolution.RESOLVED_EXTERNAL)])
    assert m.internal_resolution_rate is None
    assert m.as_dict()["internal_resolution_rate"] is None


def test_split_and_rate():
    refs = [_r(1, Resolution.UNRESOLVED), _r(2, Resolution.AMBIGUOUS, ("a", "b"))]
    m = compute_reference_metrics(6, refs, not_analyzed_cap=4)
    assert (m.internal_resolved, m.internal_ambiguous, m.internal_unresolved) == (6, 1, 1)
    assert m.internal_resolution_rate == 0.75
    assert m.as_dict()["references_not_analyzed_cap"] == 4
