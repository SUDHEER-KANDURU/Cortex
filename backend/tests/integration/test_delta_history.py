from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from cortex.auth.presentation.dependencies import get_current_user
from cortex.insights.domain.entities import InsightsReport
from cortex.jobs.domain.entities import ArtifactType, Job, JobStatus
from cortex.jobs.infrastructure.pg_repository import PostgresJobRepository
from cortex.jobs.presentation import ownership
from cortex.main import create_app
from cortex.memory.application.summarizer import RepositoryMemorySummarizer
from cortex.memory.infrastructure.sqlite_repository import SQLiteMemoryRepository
from cortex.overview import router as overview
from cortex.schema.models import Base, UserModel


REPO = "https://github.com/Example/Repo"
FIRST = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest_asyncio.fixture
async def history(tmp_path, monkeypatch):
    url = f"sqlite+aiosqlite:///{tmp_path / 'history.sqlite'}"
    jobs = PostgresJobRepository(url)
    async with jobs._engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(UserModel.__table__.insert(), [
            dict(id=user, name=user, email=f"{user}@example.test", hashed_password="unused")
            for user in ("owner", "other")
        ])

    async def add(job_id, day, *, status=JobStatus.COMPLETED, owner="owner", repo=REPO):
        return await jobs.save(Job(
            id=job_id, repo_url=repo, user_id=owner, status=status,
            artifact_type=ArtifactType.ENGINEERING_REPORT, created_at=FIRST + timedelta(days=day),
        ))

    scores = {"first": 50, "second": 80, "old": 30}

    def report(job_id, repo_url=REPO, **kwargs):
        return InsightsReport(job_id, repo_url, "repo", scores[job_id], "B")

    graph = SimpleNamespace(get_nodes_by_job=AsyncMock(return_value=[object()]),
                            get_edges_by_job=AsyncMock(return_value=[]))
    compute = Mock(side_effect=report)
    monkeypatch.setattr(overview, "InsightsEngine", lambda: SimpleNamespace(compute=compute))
    monkeypatch.setattr(overview, "job_repository", jobs)
    monkeypatch.setattr(overview, "graph_repository", graph)
    monkeypatch.setattr(ownership, "job_repository", jobs)
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="owner")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield SimpleNamespace(add=add, jobs=jobs, memory=SQLiteMemoryRepository(url),
                              report=report, graph=graph, compute=compute, client=client)
    await jobs._engine.dispose()


async def get_delta(history, job_id):
    response = await history.client.get(f"/api/v1/overview/{job_id}/delta")
    assert response.status_code == 200, response.text
    return response.json()


async def test_delta_compares_same_owner_normalized_completed_run_repeatedly(history):
    await history.add("first", 1, repo="https://www.github.com/example/repo.git/")
    await history.add("failed", 2, status=JobStatus.FAILED)
    await history.add("cancelled", 3, status=JobStatus.CANCELLED)
    await history.add("other-user", 4, owner="other")
    await history.add("other-repo", 5, repo="https://github.com/example/different")
    await history.add("second", 6)
    for _ in range(2):
        history.graph.get_nodes_by_job.reset_mock()
        history.graph.get_edges_by_job.reset_mock()
        history.compute.reset_mock()
        result = await get_delta(history, "second")
        assert result["is_first_analysis"] is False
        assert result["overall_change"]["delta"] == 30
        assert history.graph.get_nodes_by_job.await_args_list == [call("second"), call("first")]
        assert history.graph.get_edges_by_job.await_args_list == [call("second"), call("first")]
        assert history.compute.call_count == 2


async def test_delta_first_run_has_no_change(history):
    await history.add("first", 1)
    result = await get_delta(history, "first")
    assert result["is_first_analysis"] is True
    assert result["overall_change"] is None
    assert history.compute.call_count == 1


@pytest.mark.parametrize("deleted", [True, False])
async def test_delta_with_unavailable_previous_run_has_no_change(history, deleted):
    await history.add("first", 1)
    await history.add("second", 2)
    if deleted:
        await history.jobs.delete("first")
    else:
        await history.add("old", 0)
        history.graph.get_nodes_by_job.side_effect = lambda job_id: [] if job_id == "first" else [object()]
    result = await get_delta(history, "second")
    assert result["is_first_analysis"] is True
    assert result["overall_change"] is None
    assert history.compute.call_count == 1


async def test_remember_same_job_does_not_increment_analysis_count(history):
    summarizer = RepositoryMemorySummarizer()
    for job_id, day in [("first", 1), ("second", 2)]:
        await history.add(job_id, day)
        for _ in range(2):
            existing = await history.memory.get_summary_by_repo_url(REPO, owner_id="owner")
            summary, _ = summarizer.summarize(history.report(job_id), existing)
            saved = await history.memory.save_summary(summary, owner_id="owner")
            assert saved.analysis_count == day
