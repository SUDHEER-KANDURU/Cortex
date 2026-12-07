from cortex.graph.domain.entities import GraphNode, NodeType
from cortex.graph.presentation import router as graph_router


class _FakeRepo:
    def __init__(self, props):
        self._props = props

    async def get_nodes_by_type(self, job_id, node_type):
        assert node_type is NodeType.REPOSITORY
        if self._props is None:
            return []
        return [GraphNode(id="r", label="repo", node_type=NodeType.REPOSITORY, job_id=job_id, properties=self._props)]


async def test_metrics_endpoint_reports_split(monkeypatch):
    props = {
        "ref_internal_resolved": 6, "ref_internal_ambiguous": 1, "ref_internal_unresolved": 1,
        "ref_internal_total": 8, "ref_external_references": 5,
        "ref_references_not_analyzed_cap": 2, "ref_internal_resolution_rate": 0.75,
    }
    monkeypatch.setattr(graph_router, "_repository", _FakeRepo(props))
    out = await graph_router.get_reference_metrics("job")
    assert out.available and out.internal_resolution_rate == 0.75
    assert (out.internal_resolved, out.external_references, out.references_not_analyzed_cap) == (6, 5, 2)


async def test_metrics_endpoint_zero_references_is_null_rate(monkeypatch):
    props = {"ref_internal_total": 0, "ref_external_references": 3}
    monkeypatch.setattr(graph_router, "_repository", _FakeRepo(props))
    out = await graph_router.get_reference_metrics("job")
    assert out.available and out.internal_resolution_rate is None


async def test_legacy_job_is_not_available_instead_of_invented(monkeypatch):
    monkeypatch.setattr(graph_router, "_repository", _FakeRepo({"url": "x"}))
    assert (await graph_router.get_reference_metrics("old")).available is False
    monkeypatch.setattr(graph_router, "_repository", _FakeRepo(None))
    assert (await graph_router.get_reference_metrics("none")).available is False
