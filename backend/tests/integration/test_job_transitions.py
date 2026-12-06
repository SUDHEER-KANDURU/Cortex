import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from cortex.auth.presentation.dependencies import get_current_user
from cortex.jobs.application.use_cases import JobService
from cortex.jobs.domain.entities import ArtifactType, Job, JobStatus
from cortex.jobs.infrastructure.pg_repository import PostgresJobRepository
from cortex.jobs.presentation.router import get_job_service
from cortex.main import create_app
from cortex.schema.models import Base, UserModel
from shared.exceptions import ValidationError


@pytest_asyncio.fixture
async def jobs(tmp_path):
    repo = PostgresJobRepository(f"sqlite+aiosqlite:///{tmp_path / 'jobs.sqlite'}")
    async with repo._engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(UserModel.__table__.insert().values(
            id="owner", name="Test", email="owner@example.test", hashed_password="unused",
        ))
    async def create(status):
        return await repo.save(Job(
            repo_url="https://github.com/example/repo",
            artifact_type=ArtifactType.ARCHITECTURE_DIAGRAM,
            status=status, user_id="owner",
        ))
    yield repo, JobService(repo), create
    await repo._engine.dispose()


async def test_repository_requires_a_status_guard(jobs):
    repo, _, create = jobs
    job = await create(JobStatus.COMPLETED)
    with pytest.raises(TypeError, match="expected_statuses"):
        await repo.update_status(job.id, JobStatus.CANCELLED)
    assert (await repo.get_by_id(job.id)).status is JobStatus.COMPLETED


async def test_first_failure_message_wins(jobs):
    repo, service, create = jobs
    job = await create(JobStatus.RUNNING)
    first = await service.mark_failed(job.id, "first error")
    await service.mark_failed(job.id, "later error")
    stored = await repo.get_by_id(job.id)
    assert stored.error_message == "first error"
    assert stored.updated_at == first.updated_at


@pytest.mark.parametrize("winner", [JobStatus.CANCELLED, JobStatus.COMPLETED])
async def test_cancel_and_complete_keep_first_terminal_state(jobs, monkeypatch, winner):
    repo, service, create = jobs
    job = await create(JobStatus.RUNNING)
    entered, release = asyncio.Event(), asyncio.Event()
    loser = JobStatus.COMPLETED if winner is JobStatus.CANCELLED else JobStatus.CANCELLED
    original = repo.update_status

    async def pause_loser(*args, **kwargs):
        if kwargs["status"] is loser:
            entered.set()
            await release.wait()
        return await original(*args, **kwargs)

    monkeypatch.setattr(repo, "update_status", pause_loser)
    actions = {JobStatus.CANCELLED: service.cancel, JobStatus.COMPLETED: service.mark_completed}
    task = asyncio.create_task(actions[loser](job.id))
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        assert (await actions[winner](job.id)).status is winner
    finally:
        release.set()
        with pytest.raises(ValidationError):
            await asyncio.wait_for(task, timeout=5)
    assert (await repo.get_by_id(job.id)).status is winner


async def test_watchdog_cannot_fail_completed_job(jobs):
    repo, service, create = jobs
    job = await create(JobStatus.RUNNING)
    await service.mark_completed(job.id)
    job.updated_at = datetime.now(timezone.utc) - timedelta(days=1)
    assert (await service._reap_if_stale(job)).status is JobStatus.COMPLETED
    assert (await repo.get_by_id(job.id)).status is JobStatus.COMPLETED


async def test_cancel_finished_job_returns_conflict(jobs):
    _, service, create = jobs
    job = await create(JobStatus.COMPLETED)
    app = create_app()
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="owner")
    app.dependency_overrides[get_job_service] = lambda: service
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(f"/api/v1/jobs/{job.id}/cancel")
    assert response.status_code == 409
