"""Regressions for private graph and repository API access."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from cortex.auth.presentation.dependencies import get_current_user
from cortex.jobs.presentation import ownership
from cortex.jobs.presentation.router import _require_internal
from cortex.main import create_app


@pytest.mark.parametrize(("method", "path"), [
    ("GET", "/graph/jobs/other-job"),
    ("GET", "/graph/nodes?job_id=other-job"),
    ("DELETE", "/graph/jobs/other-job"),
    ("GET", "/artifacts/job/other-job"),
    ("DELETE", "/artifacts/job/other-job"),
    ("GET", "/diagrams/other-job"),
    ("GET", "/insights/other-job"),
    ("GET", "/overview/other-job"),
    ("GET", "/navigate/other-job/symbol"),
    ("GET", "/reasoning/other-job/understand"),
    ("POST", "/memory/remember/other-job"),
    ("GET", "/search?q=auth&job_id=other-job"),
])
def test_private_job_routes_authenticate_and_disclose_no_foreign_job(monkeypatch, method, path):
    app = create_app()
    client = TestClient(app)
    assert client.request(method, "/api/v1" + path).status_code == 401

    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="viewer")
    monkeypatch.setattr(ownership.job_repository, "get_by_id", AsyncMock(
        return_value=SimpleNamespace(id="other-job", user_id="another-account")
    ))
    assert client.request(method, "/api/v1" + path).status_code == 404


@pytest.mark.parametrize(("secret", "token", "status"), [
    ("", None, 503),
    ("change-me", "change-me", 503),
    ("test-internal-key", "wrong", 403),
    ("test-internal-key", "test-internal-key", None),
])
def test_callback_secret(monkeypatch, secret, token, status):
    monkeypatch.setattr("cortex.jobs.presentation.router.get_settings",
                        lambda: SimpleNamespace(internal_secret=secret))
    if status is None:
        assert _require_internal(token) is None
    else:
        with pytest.raises(HTTPException) as error:
            _require_internal(token)
        assert error.value.status_code == status


@pytest.mark.asyncio
async def test_startup_recovers_jobs_and_search_filters_before_limit(tmp_path, monkeypatch):
    from sqlalchemy import insert, select, text

    from cortex.config import Settings
    from cortex.db import get_engine
    from cortex.main import lifespan
    from cortex.schema.models import Base, JobModel, UserModel
    from cortex.search.fts_engine import FTSEngine

    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'ownership.db'}",
        jwt_secret="a-local-test-secret-with-at-least-32-characters",
    )
    monkeypatch.setattr("cortex.main.get_settings", lambda: settings)
    database = get_engine(settings.database_url)
    repo = "https://github.com/example/shared"
    async with database.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.execute(insert(UserModel), [
            {"id": owner, "name": owner, "email": f"{owner}@example.test", "hashed_password": "test"}
            for owner in ("a", "b")
        ])
        await connection.execute(insert(JobModel), [
            {"id": "a-job", "repo_url": repo, "user_id": "a", "status": "running",
             "artifact_type": "architecture_diagram"},
            {"id": "b-job", "repo_url": repo, "user_id": "b", "status": "completed",
             "artifact_type": "architecture_diagram"},
        ])

    async with lifespan(create_app()):
        async with database.begin() as connection:
            statuses = dict((await connection.execute(select(JobModel.id, JobModel.status))).all())
            assert statuses == {"a-job": "failed", "b-job": "completed"}
            await connection.execute(text(
                "INSERT INTO nodes_fts (node_id, job_id, label) VALUES "
                "('a-node', 'a-job', 'searchTerm'), ('b-node', 'b-job', 'searchTerm')"
            ))
            await connection.execute(text(
                "INSERT INTO facts_fts (fact_id, repo_url, job_id, text) VALUES "
                "('a-fact', :repo, 'a-job', 'searchTerm a'), "
                "('b-fact', :repo, 'b-job', 'searchTerm b')"
            ), {"repo": repo})
        engine = FTSEngine(settings.database_url)
        matches = await engine.search("searchTerm", repo_url=repo, owner_id="a")
        assert {match.source for match in matches} == {"fact", "node"}
        assert {match.job_id for match in matches} == {"a-job"}
        assert not await engine.search("searchTerm", job_id="b-job", owner_id="a")

        from cortex.auth.infrastructure.repository import SqlAlchemyUserRepository

        monkeypatch.setattr("cortex.db.get_settings", lambda: settings)
        await SqlAlchemyUserRepository().delete("a")
        async with database.connect() as connection:
            assert await connection.scalar(select(JobModel.id).where(JobModel.user_id == "a")) is None
            assert await connection.scalar(text("SELECT count(*) FROM nodes_fts WHERE job_id = 'a-job'")) == 0
            assert await connection.scalar(text("SELECT count(*) FROM facts_fts WHERE job_id = 'a-job'")) == 0
        assert await engine.search("searchTerm", owner_id="b")
    await database.dispose()


@pytest.mark.asyncio
async def test_cancel_cannot_overwrite_a_concurrent_completion(tmp_path, monkeypatch):
    import asyncio

    from cortex.db import get_engine
    from cortex.jobs.application.use_cases import JobService
    from cortex.jobs.domain.entities import ArtifactType, Job, JobStatus
    from cortex.jobs.infrastructure.pg_repository import PostgresJobRepository
    from cortex.schema.models import Base
    from shared.exceptions import ValidationError

    url = f"sqlite+aiosqlite:///{tmp_path / 'race.db'}"
    database = get_engine(url)
    async with database.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    repo = PostgresJobRepository(url)
    job = await repo.save(Job(repo_url="https://github.com/example/repo",
                             artifact_type=next(iter(ArtifactType)), status=JobStatus.RUNNING))
    service = JobService(repo)
    cancellation_ready, allow_cancellation = asyncio.Event(), asyncio.Event()
    original_update = repo.update_status

    async def defer_cancel(job_id, status, **kwargs):
        if status is JobStatus.CANCELLED:
            cancellation_ready.set()
            await allow_cancellation.wait()
        return await original_update(job_id, status, **kwargs)

    monkeypatch.setattr(repo, "update_status", defer_cancel)
    cancellation = asyncio.create_task(service.cancel(job.id))
    await asyncio.wait_for(cancellation_ready.wait(), timeout=2)
    try:
        assert (await service.mark_completed(job.id)).status is JobStatus.COMPLETED
    finally:
        allow_cancellation.set()
    with pytest.raises(ValidationError):
        await cancellation
    assert (await service.get(job.id)).status is JobStatus.COMPLETED
    await database.dispose()


def test_second_analysis_compares_with_first_and_remember_is_idempotent():
    from cortex.insights.domain.entities import InsightsReport
    from cortex.memory.application.delta_analyzer import DeltaAnalyzer
    from cortex.memory.application.summarizer import RepositoryMemorySummarizer

    first = InsightsReport("first", "https://github.com/example/repo", "repo", 50, "C")
    second = InsightsReport("second", first.repo_url, first.repo_name, 80, "B")
    summarizer = RepositoryMemorySummarizer()
    summary, _ = summarizer.summarize(first, None)
    delta = DeltaAnalyzer().compute_delta(second, summary)
    assert not delta.is_first_analysis
    assert delta.previous_job_id == "first"
    assert delta.overall_score_change.delta == 30
    summary, _ = summarizer.summarize(second, summary)
    summary, _ = summarizer.summarize(second, summary)
    assert summary.analysis_count == 2
