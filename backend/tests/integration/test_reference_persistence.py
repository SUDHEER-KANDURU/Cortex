"""graph_references persistence, cascade delete, legacy DBs and the API shapes."""

import pytest
import pytest_asyncio
from cortex.db import get_engine
from cortex.graph.domain.references import (
    GraphReference,
    ReferenceKind,
    Resolution,
    make_reference_id,
)
from cortex.graph.infrastructure.sqlite_repository import SQLiteGraphRepository
from cortex.schema.models import Base, JobModel, UserModel
from sqlalchemy import insert, text


def _ref(job, name, resolution, line, reason="r", candidates=()):
    return GraphReference(
        id=make_reference_id(job, "node", ReferenceKind.CALL, name, line),
        job_id=job, source_node_id="node", source_file="a/b.py", source_line=line,
        kind=ReferenceKind.CALL, target_name=name, resolution=resolution,
        reason=reason, candidates=tuple(candidates),
    )


@pytest_asyncio.fixture
async def repo(tmp_path):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'refs.sqlite').as_posix()}"
    engine = get_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.execute(insert(UserModel).values(id="u", name="u", email="u@example.test", hashed_password="x"))
            await conn.execute(insert(JobModel), [
                dict(id=j, user_id="u", artifact_type="architecture_diagram", repo_url="https://github.com/e/r")
                for j in ("job-a", "job-b")
            ])
        yield SQLiteGraphRepository(url), engine
    finally:
        await engine.dispose()


async def test_roundtrip_filter_and_pagination(repo):
    repository, _ = repo
    refs = [
        _ref("job-a", "x", Resolution.UNRESOLVED, 3),
        _ref("job-a", "y", Resolution.RESOLVED_EXTERNAL, 4),
        _ref("job-a", "z", Resolution.AMBIGUOUS, 5, candidates=("a.py::z", "b.py::z")),
    ]
    await repository.save_references_bulk(refs)
    await repository.save_references_bulk(refs)  # idempotent upsert
    everything = await repository.get_references_by_job("job-a")
    assert [r.target_name for r in everything] == ["x", "y", "z"]
    amb = await repository.get_references_by_job("job-a", resolution=Resolution.AMBIGUOUS)
    assert amb[0].candidates == ("a.py::z", "b.py::z")
    page = await repository.get_references_by_job("job-a", limit=1, offset=1)
    assert [r.target_name for r in page] == ["y"]
    assert await repository.get_references_by_job("job-b") == []


async def test_references_cascade_with_job_and_delete_by_job(repo):
    repository, engine = repo
    await repository.save_references_bulk([_ref("job-a", "x", Resolution.UNRESOLVED, 3)])
    await repository.save_references_bulk([_ref("job-b", "y", Resolution.UNRESOLVED, 3)])
    await repository.delete_by_job("job-a")
    assert await repository.get_references_by_job("job-a") == []
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM jobs WHERE id='job-b'"))
        left = await conn.scalar(text("SELECT count(*) FROM graph_references"))
    assert left == 0  # ON DELETE CASCADE


async def test_legacy_database_without_table_gets_it_and_returns_empty(tmp_path):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'legacy.sqlite').as_posix()}"
    engine = get_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.execute(text("DROP TABLE graph_references"))
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)  # what lifespan does on startup
        assert await SQLiteGraphRepository(url).get_references_by_job("old-job") == []
    finally:
        await engine.dispose()


def test_reference_domain_validation():
    with pytest.raises(ValueError):
        _ref("j", "x", Resolution.RESOLVED_INTERNAL, 1)  # edges are not rows
    with pytest.raises(ValueError):
        _ref("j", "x", Resolution.AMBIGUOUS, 1, candidates=("only-one",))
    with pytest.raises(ValueError):
        _ref("j", "x", Resolution.UNRESOLVED, 1, candidates=("a", "b"))
    with pytest.raises(ValueError):
        _ref("j", "x", Resolution.UNRESOLVED, 0)
    assert _ref("j", "x", Resolution.UNRESOLVED, 3).id == _ref("j", "x", Resolution.UNRESOLVED, 3).id
