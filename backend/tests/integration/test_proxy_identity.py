from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request

from cortex.auth.application.auth_service import InvalidCredentialsError
from cortex.auth.presentation import router as auth
from cortex.config import Settings, get_settings
from shared.identity import resolve_ip_identity
from shared.rate_limiter import RateLimiter


@pytest.fixture
def trusted(monkeypatch):
    monkeypatch.setenv("TRUSTED_PROXY_IPS", '["172.28.0.0/24","::1"]')
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.parametrize(("peer", "forwarded", "expected"), [
    ("198.51.100.9", "192.0.2.1", "198.51.100.9"),
    ("172.28.0.2", "192.0.2.1, 198.51.100.8, 172.28.0.3", "198.51.100.8"),
    ("172.28.0.2", "not-an-address, 198.51.100.8", "172.28.0.2"),
    ("172.28.0.2", "172.28.0.3", "172.28.0.2"),
    ("::1", "2001:db8::22", "2001:db8::22"),
])
def test_forwarded_identity_uses_only_trusted_peer(trusted, peer, forwarded, expected):
    request = Request({
        "type": "http", "client": (peer, 1234),
        "headers": [(b"x-forwarded-for", forwarded.encode())],
    })
    assert resolve_ip_identity(request) == f"ip:{expected}"


def test_proxy_trust_defaults_to_empty(monkeypatch):
    monkeypatch.delenv("TRUSTED_PROXY_IPS", raising=False)
    assert Settings(_env_file=None).trusted_proxy_ips == []


async def test_two_forwarded_clients_get_distinct_login_buckets(trusted, monkeypatch):
    app = FastAPI()
    app.include_router(auth.router)
    limiter = RateLimiter("login", capacity=1, window_seconds=60)
    monkeypatch.setattr(auth, "get_login_limiter", lambda: limiter)
    app.dependency_overrides[auth.get_auth_service] = lambda: SimpleNamespace(
        login=AsyncMock(side_effect=InvalidCredentialsError()),
    )
    transport = ASGITransport(app=app, client=("172.28.0.2", 1234))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        async def login(ip):
            return await client.post("/auth/login",
                json={"email": "account@example.com", "password": "incorrect"},
                headers={"X-Forwarded-For": ip})
        assert (await login("198.51.100.8")).status_code == 401
        assert (await login("198.51.100.8")).status_code == 429
        assert (await login("198.51.100.9")).status_code == 401
