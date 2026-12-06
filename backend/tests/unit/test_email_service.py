"""Unit tests for the SMTP email service: TLS modes, failure handling, message shape."""

from email import policy
from email.parser import BytesParser
from types import SimpleNamespace

import aiosmtplib
import pytest
from cortex.auth.application.auth_service import AuthService
from cortex.auth.domain.entities import EmailVerificationToken, User
from cortex.auth.infrastructure.email_service import (
    EmailService,
    log_mail_config,
)
from cortex.config import Settings
from structlog.testing import capture_logs

PASSWORD = "hunter2-secret"


def make_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "jwt_secret": "x" * 48,
        "smtp_host": "smtp.example.com",
        "smtp_port": 587,
        "smtp_user": "alerts@example.com",
        "smtp_password": PASSWORD,
        "smtp_from_email": "noreply@example.com",
        "smtp_from_name": "Cortex",
        "smtp_security": "starttls",
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


class Recorder:
    """Stands in for aiosmtplib.send; records the call and can raise."""

    def __init__(self, exc: BaseException | None = None) -> None:
        self.calls: list[tuple[object, dict]] = []
        self.exc = exc

    async def __call__(self, msg, **kwargs):  # noqa: ANN001, ANN003
        self.calls.append((msg, kwargs))
        if self.exc is not None:
            raise self.exc
        return {}, "250 ok"


def make_service(settings: Settings) -> EmailService:
    return EmailService(settings)


async def send_verification(svc: EmailService, code: str = "123456") -> bool:
    return await svc.send_verification_email("dest@example.com", "Dest", code)


# ── TLS / security mode selection ──────────────────────────────────────────


@pytest.mark.parametrize(
    ("security", "expect"),
    [
        ("starttls", {"start_tls": True, "use_tls": False}),
        ("ssl", {"start_tls": False, "use_tls": True}),
        ("none", {"start_tls": False, "use_tls": False}),
    ],
)
async def test_security_mode_selects_client_parameters(monkeypatch, security, expect):
    rec = Recorder()
    monkeypatch.setattr(aiosmtplib, "send", rec)
    svc = make_service(make_settings(
        smtp_security=security, smtp_port=465 if security == "ssl" else 587,
    ))
    assert await send_verification(svc) is True
    _, kwargs = rec.calls[0]
    assert kwargs["start_tls"] == expect["start_tls"]
    assert kwargs["use_tls"] == expect["use_tls"]
    assert kwargs["hostname"] == "smtp.example.com"
    assert kwargs["port"] == (465 if security == "ssl" else 587)
    assert kwargs["timeout"] <= 10


@pytest.mark.parametrize(
    ("use_tls", "expect"),
    [(True, {"start_tls": True, "use_tls": False}),
     (False, {"start_tls": False, "use_tls": False})],
)
async def test_backward_compat_smtp_use_tls(monkeypatch, use_tls, expect):
    """SMTP_USE_TLS with no SMTP_SECURITY must keep mapping to starttls/none."""
    rec = Recorder()
    monkeypatch.setattr(aiosmtplib, "send", rec)
    svc = make_service(make_settings(smtp_security="", smtp_use_tls=use_tls))
    assert await send_verification(svc) is True
    _, kwargs = rec.calls[0]
    assert kwargs["start_tls"] == expect["start_tls"]
    assert kwargs["use_tls"] == expect["use_tls"]


async def test_none_mode_sends_no_credentials_when_not_configured(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(aiosmtplib, "send", rec)
    svc = make_service(make_settings(smtp_security="none", smtp_user="", smtp_password=""))
    assert svc.is_configured is True  # host alone suffices in none mode
    assert await send_verification(svc) is True
    _, kwargs = rec.calls[0]
    assert kwargs["username"] is None
    assert kwargs["password"] is None


async def test_none_mode_with_credentials_warns_and_sends(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(aiosmtplib, "send", rec)
    svc = make_service(make_settings(smtp_security="none"))
    with capture_logs() as logs:
        assert await send_verification(svc) is True
    _, kwargs = rec.calls[0]
    assert kwargs["username"] == "alerts@example.com"
    assert any(
        entry["event"] == "smtp_credentials_over_insecure_connection" for entry in logs
    )


# ── "Not configured" detection ──────────────────────────────────────────────


async def test_missing_credentials_means_not_configured(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(aiosmtplib, "send", rec)
    svc = make_service(make_settings(smtp_security="starttls", smtp_user="", smtp_password=""))
    assert svc.is_configured is False
    with capture_logs() as logs:
        assert await send_verification(svc) is False
    assert rec.calls == []  # no SMTP attempt
    warnings = [e for e in logs if e["event"] == "email_not_sent_smtp_not_configured"]
    assert warnings, logs
    assert "SMTP_USER" in str(warnings[0])
    assert "backend/.env" in str(warnings[0])
    assert "docker/.env" in str(warnings[0])


async def test_missing_host_means_not_configured(monkeypatch):
    svc = make_service(make_settings(smtp_host="", smtp_security="none"))
    assert svc.is_configured is False
    with capture_logs() as logs:
        assert await send_verification(svc) is False
    warnings = [e for e in logs if e["event"] == "email_not_sent_smtp_not_configured"]
    assert "SMTP_HOST" in str(warnings[0])


# ── Failure behaviour ───────────────────────────────────────────────────────


async def test_auth_error_is_caught_logged_and_returns_false(monkeypatch):
    exc = aiosmtplib.SMTPAuthenticationError(535, "5.7.8 Username and Password not accepted")
    monkeypatch.setattr(aiosmtplib, "send", Recorder(exc))
    svc = make_service(make_settings())
    code = "654321"
    with capture_logs() as logs:
        result = await svc.send_verification_email("dest@example.com", "Dest", code)
    assert result is False
    failures = [e for e in logs if e["event"] == "email_send_failed"]
    assert failures
    assert failures[0]["error_type"] == "SMTPAuthenticationError"
    blob = str(logs)
    assert code not in blob
    assert PASSWORD not in blob


async def test_connect_timeout_is_caught(monkeypatch):
    monkeypatch.setattr(aiosmtplib, "send", Recorder(TimeoutError()))
    svc = make_service(make_settings())
    with capture_logs() as logs:
        assert await send_verification(svc) is False
    failures = [e for e in logs if e["event"] == "email_send_failed"]
    assert failures
    assert "Timeout" in failures[0]["error_type"]


async def test_registration_survives_email_failure():
    """register() must not raise when the SMTP send blows up."""
    class ExplodingEmail:
        async def send_verification_email(self, to_email, name, token):  # noqa: ANN001
            raise aiosmtplib.SMTPConnectError("connection refused")

    class UserRepo:
        async def get_by_email(self, email): return None
        async def create(self, user): return user
        async def revoke_tokens(self, user_id, version): pass

    class VerifyRepo:
        async def create(self, token: EmailVerificationToken): return token

    settings = make_settings()
    auth = AuthService(
        user_repo=UserRepo(),  # type: ignore[arg-type]
        verification_repo=VerifyRepo(),  # type: ignore[arg-type]
        reset_repo=SimpleNamespace(),  # type: ignore[arg-type]
        settings=settings,
        email_service=ExplodingEmail(),  # type: ignore[arg-type]
    )
    user, code = await auth.register("Dest", "dest@example.com", "password123")
    assert isinstance(user, User)
    assert len(code) == 6


# ── Message construction ────────────────────────────────────────────────────


async def test_message_has_text_and_html_parts_and_headers(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(aiosmtplib, "send", rec)
    svc = make_service(make_settings())
    code = "998877"
    assert await svc.send_verification_email("dest@example.com", "Dest", code) is True
    msg, kwargs = rec.calls[0]
    raw = msg.as_bytes()
    parsed = BytesParser(policy=policy.default).parsebytes(raw)
    assert parsed["From"] == "Cortex <noreply@example.com>"
    assert parsed["To"] == "dest@example.com"
    assert parsed["Date"] is not None
    assert parsed["Message-ID"] is not None
    assert parsed.get_content_type() == "multipart/alternative"
    bodies = {part.get_content_type(): part.get_content() for part in parsed.iter_parts()}
    assert set(bodies) == {"text/plain", "text/html"}
    assert code in bodies["text/plain"]
    assert code in bodies["text/html"]
    assert "expires" in bodies["text/plain"].lower()
    assert kwargs["recipients"] is not None


async def test_password_reset_message_uses_reset_expiry(monkeypatch):
    rec = Recorder()
    monkeypatch.setattr(aiosmtplib, "send", rec)
    svc = make_service(make_settings(smtp_security="starttls"))
    code = "112233"
    assert await svc.send_password_reset_email("dest@example.com", "Dest", code) is True
    msg, _ = rec.calls[0]
    raw = msg.as_bytes()
    parsed = BytesParser(policy=policy.default).parsebytes(raw)
    bodies = {part.get_content_type(): part.get_content() for part in parsed.iter_parts()}
    assert code in bodies["text/plain"]
    assert code in bodies["text/html"]
    # reset tokens expire in 1h by default → "60 minutes" in the body
    assert "60 minutes" in bodies["text/plain"]


# ── Secret hygiene ─────────────────────────────────────────────────────────


def test_password_is_secretstr_and_hidden():
    settings = make_settings()
    assert "hunter2" not in repr(settings)
    svc = make_service(settings)
    assert PASSWORD not in repr(svc)
    assert PASSWORD not in str(svc.__dict__)


# ── Startup configuration log ─────────────────────────────────────────────


def test_startup_log_configured():
    with capture_logs() as logs:
        log_mail_config(make_settings())
    events = [e["event"] for e in logs]
    assert "smtp_configured" in events
    record = next(e for e in logs if e["event"] == "smtp_configured")
    assert record["mode"] == "starttls"
    assert record["host"] == "smtp.example.com"
    blob = str(logs)
    assert PASSWORD not in blob
    assert "alerts@example.com" not in blob  # never log the username


def test_startup_log_not_configured():
    with capture_logs() as logs:
        log_mail_config(make_settings(smtp_host="", smtp_user="", smtp_password=""))
    events = [e["event"] for e in logs]
    assert "smtp_not_configured" in events
