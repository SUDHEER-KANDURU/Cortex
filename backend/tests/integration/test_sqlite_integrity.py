from datetime import datetime, timezone

import pytest
import pytest_asyncio
from sqlalchemy import delete, insert, text

from cortex.config import Settings
from cortex.db import get_engine
from cortex.schema.models import (
    ArtifactModel, Base, ChatMessageModel, ChatSessionModel,
    EmailVerificationTokenModel, GraphEdgeModel, GraphNodeModel, JobModel,
    PasswordResetTokenModel, UserModel,
)
from cortex.search.fts_engine import FTSEngine


@pytest.mark.parametrize(("configured", "expected"), [(None, "wal"), ("DELETE", "delete")])
async def test_sqlite_connection_pragmas(tmp_path, monkeypatch, configured, expected):
    if configured is None:
        monkeypatch.delenv("SQLITE_JOURNAL_MODE", raising=False)
    else:
        monkeypatch.setenv("SQLITE_JOURNAL_MODE", configured)
    monkeypatch.setattr("cortex.db.get_settings", lambda: Settings(_env_file=None))
    engine = get_engine(f"sqlite+aiosqlite:///{(tmp_path / 'settings.sqlite').as_posix()}")
    try:
        async with engine.connect() as first, engine.connect() as second:
            for conn in (first, second):
                assert await conn.scalar(text("PRAGMA foreign_keys")) == 1
                assert await conn.scalar(text("PRAGMA busy_timeout")) == 5000
                assert await conn.scalar(text("PRAGMA journal_mode")) == expected
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def seeded_engine(tmp_path):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'cascades.sqlite').as_posix()}"
    engine = get_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await FTSEngine(url).ensure_fts_tables()
        async with engine.begin() as conn:
            await conn.execute(insert(UserModel), [
                dict(id=owner, name=owner, email=f"{owner}@example.test", hashed_password="stub")
                for owner in ("owner", "keep")
            ])
            await conn.execute(insert(JobModel), [
                dict(id=job, user_id=owner, artifact_type="architecture_diagram", repo_url="https://github.com/example/repo")
                for job, owner in (("job", "owner"), ("keep-job", "keep"))
            ])
            await conn.execute(insert(ArtifactModel).values(id="artifact", job_id="job", artifact_type="diagram", content_type="markdown"))
            await conn.execute(insert(GraphNodeModel).values(id="node", job_id="job", label="Node", node_type="File"))
            await conn.execute(insert(GraphEdgeModel).values(id="edge", job_id="job", source_id="node", target_id="node", relationship="IMPORTS"))
            await conn.execute(insert(ChatSessionModel).values(id="chat", job_id="job", user_id="owner"))
            await conn.execute(insert(ChatSessionModel).values(id="other-chat", job_id="keep-job", user_id="owner"))
            await conn.execute(insert(ChatMessageModel), [
                dict(id=chat, session_id=chat, role="user", content="Message")
                for chat in ("chat", "other-chat")
            ])
            for token_model in (EmailVerificationTokenModel, PasswordResetTokenModel):
                await conn.execute(insert(token_model).values(
                    user_id="owner", token="test-token", expires_at=datetime.now(timezone.utc),
                ))
            await conn.execute(text("INSERT INTO nodes_fts(node_id, job_id) VALUES ('node', 'job'), ('keep-node', 'keep-job')"))
            await conn.execute(text("INSERT INTO facts_fts(fact_id, job_id) VALUES ('fact', 'job'), ('keep-fact', 'keep-job')"))
        yield engine
    finally:
        await engine.dispose()


async def test_delete_job_cascades_to_artifacts_graph_chat_and_fts(seeded_engine):
    async with seeded_engine.begin() as conn:
        await conn.execute(delete(JobModel).where(JobModel.id == "job"))
        for table in ("artifacts", "graph_nodes", "graph_edges", "chat_sessions", "nodes_fts", "facts_fts"):
            assert await conn.scalar(text(f"SELECT COUNT(*) FROM {table} WHERE job_id='job'")) == 0, table
        assert await conn.scalar(text("SELECT COUNT(*) FROM chat_messages WHERE session_id='chat'")) == 0
        assert await conn.scalar(text("SELECT COUNT(*) FROM chat_messages WHERE session_id='other-chat'")) == 1
        for table in ("nodes_fts", "facts_fts"):
            assert await conn.scalar(text(f"SELECT COUNT(*) FROM {table} WHERE job_id='keep-job'")) == 1


async def test_delete_user_cascades_to_jobs_tokens_chat_and_fts(seeded_engine):
    async with seeded_engine.begin() as conn:
        await conn.execute(delete(UserModel).where(UserModel.id == "owner"))
        for table in ("jobs", "email_verification_tokens", "password_reset_tokens", "chat_sessions"):
            assert await conn.scalar(text(f"SELECT COUNT(*) FROM {table} WHERE user_id='owner'")) == 0, table
        assert await conn.scalar(text("SELECT COUNT(*) FROM chat_messages")) == 0
        assert await conn.scalar(text("SELECT COUNT(*) FROM jobs WHERE id='keep-job'")) == 1
        for table in ("nodes_fts", "facts_fts"):
            assert (await conn.execute(text(f"SELECT job_id FROM {table}"))).scalars().all() == ["keep-job"]
