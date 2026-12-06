"""Phase A security contracts, using synthetic accounts and local test data."""

from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from cortex.auth.presentation.router import ResetPasswordRequest, VerifyEmailRequest
from cortex.jobs.presentation.models import JobCreateRequest
from cortex.pipeline.infrastructure.github_client import GitHubClient


@pytest.mark.parametrize(("model", "fields"), [
    (VerifyEmailRequest, {"code": "123456"}),
    (ResetPasswordRequest, {"code": "123456", "password": "new-password"}),
])
def test_code_request_requires_an_email(model, fields):
    with pytest.raises(ValidationError):
        model(**fields)


def test_job_repository_reference_has_a_canonical_key():
    from shared.github_url import parse_github_url

    repo = parse_github_url("https://www.github.com/Example/Repo.git/")
    assert repo.canonical_url == "https://github.com/example/repo"
    assert repo.display_name == "Repo"


def test_job_request_accepts_standard_github_repo():
    assert JobCreateRequest(repo_url="https://github.com/Example/Repo", artifact_type="folder_structure")


@pytest.mark.asyncio
async def test_github_metadata_requires_private_repo_opt_in(monkeypatch):
    from cortex.config import Settings
    from shared.exceptions import InfrastructureError

    monkeypatch.setattr("cortex.pipeline.infrastructure.github_client.get_settings", lambda: Settings(
        _env_file=None, allow_private_repos=False,
    ))
    import httpx
    from functools import partial

    monkeypatch.setattr("cortex.pipeline.infrastructure.github_client.httpx.AsyncClient",
                        partial(httpx.AsyncClient, trust_env=False))
    client = GitHubClient()
    monkeypatch.setattr(client, "_get", AsyncMock(return_value={
        "full_name": "example/private", "private": True,
    }))
    try:
        with pytest.raises(InfrastructureError, match="Private"):
            await client.get_repo_info("example", "private")
    finally:
        await client.close()


def test_active_token_version_is_part_of_user_record():
    from cortex.auth.domain.entities import User

    assert User("example", "Example", "person@example.com", "test-hash").token_version == 0


@pytest.mark.parametrize("url", [
    "https://example.com/owner/repo",
    "https://github.com/owner/repo/issues",
    "http://github.com/owner/repo",
    "https://github.com:443/owner/repo",
    "https://github.com/owner",
    "https://github.com/owner/repo?ref=main",
    "https://github.com/owner/repo#readme",
    "https://someone@github.com/owner/repo",
])
def test_job_requires_exact_repo_reference(url):
    with pytest.raises(ValidationError):
        JobCreateRequest(repo_url=url, artifact_type="folder_structure")


def test_private_routes_declare_authentication_and_enforce_job_scope(monkeypatch):
    import re
    from types import SimpleNamespace

    from fastapi.routing import APIRoute
    from fastapi.testclient import TestClient

    from cortex.artifacts.presentation.router import get_artifact_service
    from cortex.auth.presentation.dependencies import get_current_user
    from cortex.jobs.presentation import ownership
    from cortex.main import create_app

    public = {
        "/health", "/health/ready", "/auth/register", "/auth/login", "/auth/verify-email",
        "/auth/resend-verification", "/auth/forgot-password", "/auth/reset-password",
        "/auth/refresh", "/auth/logout", "/jobs/{job_id}/complete", "/jobs/{job_id}/fail",
    }
    private_groups = {"graph", "artifacts", "diagrams", "search", "overview",
                      "insights", "navigate", "reasoning", "memory"}

    def requires_user(dependency):
        return (dependency.call is get_current_user
                or any(requires_user(child) for child in dependency.dependencies))

    app = create_app()
    client = TestClient(app)
    routes = [
        route for route in app.routes if isinstance(route, APIRoute)
        and route.path.startswith("/api/v1/")
        and route.path.removeprefix("/api/v1") not in public
    ]
    assert all(requires_user(route.dependant) for route in routes)

    repo_url = "https://github.com/example/repo"
    monkeypatch.setattr(ownership.job_repository, "get_by_id", AsyncMock(
        return_value=SimpleNamespace(id="owner-job", user_id="owner"),
    ))
    artifact = SimpleNamespace(job_id="owner-job")
    app.dependency_overrides[get_artifact_service] = lambda: SimpleNamespace(get=AsyncMock(return_value=artifact))

    def call(route, method):
        path = re.sub(r"{[^{}]+}", "owner-job", route.path)
        params = {"job_id": "owner-job", "repo_url": repo_url, "q": "example"}
        body = {"job_id": "owner-job", "artifact_type": "folder_structure",
                "content_type": "text/markdown", "content_inline": "Fixture"}
        return client.request(method, path, params=params, json=body)

    methods = [(route, method) for route in routes if route.path.split("/")[3] in private_groups
               for method in (route.methods or ())]
    assert {route.path.split("/")[3] for route, _ in methods} == private_groups
    for route, method in methods:
        assert call(route, method).status_code == 401, (method, route.path)

    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id="viewer")
    for route, method in methods:
        group = route.path.split("/")[3]
        if group == "memory" and "{job_id}" not in route.path:
            # Repository-wide memory filtering is verified separately against SQLite.
            continue
        result = call(route, method)
        assert result.status_code == 404, (method, route.path, result.text)


@pytest.mark.asyncio
async def test_code_storage_lockout_and_session_revocation(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select, update
    from cortex.auth.application.auth_service import AuthService, InvalidTokenError
    from cortex.auth.infrastructure.repository import (
        SqlAlchemyPasswordResetTokenRepository, SqlAlchemyUserRepository,
        SqlAlchemyVerificationTokenRepository,
    )
    from cortex.config import Settings
    from cortex.db import get_async_session, get_engine
    from cortex.schema.models import Base, EmailVerificationTokenModel, PasswordResetTokenModel

    settings = Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 'auth.db'}")
    monkeypatch.setattr("cortex.db.get_settings", lambda: settings)
    monkeypatch.setattr("cortex.auth.application.auth_service.secrets.randbelow", lambda _: 123456)
    engine = get_engine(settings.database_url)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    users = SqlAlchemyUserRepository()
    service = AuthService(users, SqlAlchemyVerificationTokenRepository(),
                          SqlAlchemyPasswordResetTokenRepository(), settings)
    try:
        first, code = await service.register("First", "first@example.com", "original-password")
        second, other = await service.register("Second", "second@example.com", "original-password")
        assert code == other
        async with get_async_session() as session:
            rows = (await session.scalars(select(EmailVerificationTokenModel))).all()
            assert len({row.token for row in rows}) == 2
            assert all(row.token != code for row in rows)
        with pytest.raises(InvalidTokenError) as unknown:
            await service.verify_email("unknown@example.com", code)
        for _ in range(5):
            with pytest.raises(InvalidTokenError) as wrong:
                await service.verify_email(first.email, "654321")
            assert str(wrong.value) == str(unknown.value)
        async with get_async_session() as session:
            locked = await session.scalar(select(EmailVerificationTokenModel).where(
                EmailVerificationTokenModel.user_id == first.id))
            assert locked.attempts == 5 and locked.used
        with pytest.raises(InvalidTokenError):
            await service.verify_email(first.email, code)
        assert (await service.verify_email(second.email, other)).id == second.id
        assert not (await users.get_by_id(first.id)).is_verified
        assert await service.resend_verification(first.email) == code
        assert (await service.verify_email(first.email, code)).id == first.id
        with pytest.raises(InvalidTokenError):
            await service.verify_email(first.email, code)

        pair = await service.login(first.email, "original-password")
        refreshed = await service.refresh_tokens(pair.refresh_token)
        payload = service.decode_access_token(refreshed.access_token)
        assert payload["email"] == first.email
        from fastapi import HTTPException
        from fastapi.security import HTTPAuthorizationCredentials
        from cortex.auth.presentation.dependencies import get_current_user

        credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=pair.access_token)
        assert (await get_current_user(credentials=credentials, auth=service)).id == first.id
        await service.request_password_change(first.id)
        await service.change_password(first.id, code, "replacement-password")
        with pytest.raises(InvalidTokenError):
            await service.refresh_tokens(pair.refresh_token)
        with pytest.raises(HTTPException) as stale:
            await get_current_user(credentials=credentials, auth=service)
        assert stale.value.status_code == 401
        fresh = await service.login(first.email, "replacement-password")
        reset_code = await service.forgot_password(first.email)
        async with get_async_session() as session:
            await session.execute(update(PasswordResetTokenModel).where(
                PasswordResetTokenModel.user_id == first.id,
                PasswordResetTokenModel.purpose == "reset",
            ).values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1)))
            await session.commit()
        with pytest.raises(InvalidTokenError):
            await service.reset_password(first.email, reset_code, "reset-password")
        assert await service.forgot_password(first.email) == reset_code
        await service.reset_password(first.email, reset_code, "reset-password")
        with pytest.raises(InvalidTokenError):
            await service.refresh_tokens(fresh.refresh_token)
        fresh = await service.login(first.email, "reset-password")
        await service.logout(fresh.refresh_token)
        with pytest.raises(InvalidTokenError):
            await service.refresh_tokens(fresh.refresh_token)
    finally:
        await engine.dispose()


def test_auth_schema_upgrade_is_repeatable_and_invalidates_old_codes():
    from sqlalchemy import create_engine, text

    from cortex.main import _ensure_user_id_columns

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE users (id TEXT PRIMARY KEY)")
        connection.exec_driver_sql("INSERT INTO users VALUES ('example')")
        for table in ("email_verification_tokens", "password_reset_tokens"):
            connection.exec_driver_sql(f"CREATE TABLE {table} (token TEXT)")
            connection.exec_driver_sql(f"INSERT INTO {table} VALUES ('123456')")
        _ensure_user_id_columns(connection)
        assert connection.scalar(text("SELECT token_version FROM users")) == 0
        assert connection.scalar(text("SELECT count(*) FROM email_verification_tokens")) == 0
        assert connection.scalar(text("SELECT count(*) FROM password_reset_tokens")) == 0
        connection.execute(text("INSERT INTO password_reset_tokens (token) VALUES (:digest)"),
                           {"digest": "a" * 64})
        _ensure_user_id_columns(connection)
        assert connection.execute(text("SELECT attempts, purpose FROM password_reset_tokens")).one() == (0, "reset")
    engine.dispose()


def test_startup_requires_strong_secret_unless_dev_is_explicit():
    from cortex.config import Settings
    from cortex.main import InsecureConfigurationError, _enforce_secure_secrets

    with pytest.raises(InsecureConfigurationError):
        _enforce_secure_secrets(Settings(_env_file=None, jwt_secret="change-me-in-production",
                                         allow_insecure_jwt_secret=False))
    _enforce_secure_secrets(Settings(_env_file=None, jwt_secret="startup-test-secret-with-at-least-32-characters",
                                     allow_insecure_jwt_secret=False))
    _enforce_secure_secrets(Settings(_env_file=None, jwt_secret="change-me-in-production",
                                     allow_insecure_jwt_secret=True))
