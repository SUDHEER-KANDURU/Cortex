"""Application settings via pydantic-settings."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import IPvAnyNetwork, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve the .env path ABSOLUTELY, anchored to this file's location, so it
# loads no matter what working directory the server is launched from.
# Layout: backend/src/cortex/config.py  →  backend/.env  is three parents up.
#   config.py → cortex/ → src/ → backend/
_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Absolute path — CWD-independent. Previously this was the relative
        # string ".env", which only loaded when the process happened to be
        # started from backend/. Launched from backend/src (the import root)
        # or the repo root, GITHUB_TOKEN silently stayed empty, so the GitHub
        # API ran unauthenticated at 60 req/hr and large repos stalled mid-fetch.
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # SQLite — no Docker needed
    # File stored at backend/cortex.db
    database_url: str = "sqlite+aiosqlite:///./cortex.db"
    sqlite_journal_mode: Literal["WAL", "DELETE"] = "WAL"

    @field_validator("database_url")
    @classmethod
    def require_sqlite(cls, value: str) -> str:
        if not value.startswith("sqlite+aiosqlite:///"):
            raise ValueError("Cortex requires a sqlite+aiosqlite database URL")
        return value

    github_token: str = ""
    allow_private_repos: bool = False
    nim_api_key: str = ""
    # Secret token required by internal-only endpoints (/complete, /fail).
    # Set INTERNAL_SECRET=<random-string> in .env.
    # If left empty those endpoints return 503 (disabled).
    internal_secret: str = ""
    # Authentication
    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    # When True, the app is allowed to start with the insecure default
    # jwt_secret (developer convenience). MUST be False in production so a
    # forgeable signing key can never reach a deployed environment.
    allow_insecure_jwt_secret: bool = False
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7
    verification_token_expire_hours: int = 24
    password_reset_token_expire_hours: int = 1

    # Email (SMTP)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    # SecretStr so the password never appears in repr(), settings dumps or
    # accidental log lines. Read with .get_secret_value() at the point of use.
    smtp_password: SecretStr = SecretStr("")
    smtp_from_email: str = "noreply@cortex.dev"
    smtp_from_name: str = "Cortex"
    # Legacy boolean kept for backward compatibility. When SMTP_SECURITY is
    # empty, True maps to "starttls" and False to "none".
    smtp_use_tls: bool = True
    # Explicit security mode: "starttls" (port 587), "ssl" (port 465) or
    # "none" (plaintext, local Mailpit only). Empty = derive from SMTP_USE_TLS.
    smtp_security: str = ""
    # Connect timeout per SMTP command; total wall-clock budget for one send.
    smtp_connect_timeout_seconds: float = 10.0
    smtp_total_timeout_seconds: float = 30.0

    @field_validator("smtp_security", mode="before")
    @classmethod
    def normalize_smtp_security(cls, value: object) -> str:
        if value is None:
            return ""
        raw = str(value).strip().lower()
        aliases = {
            "": "",
            "auto": "",
            "starttls": "starttls",
            "start_tls": "starttls",
            "tls": "starttls",
            "ssl": "ssl",
            "implicit": "ssl",
            "smtps": "ssl",
            "none": "none",
            "plain": "none",
            "plaintext": "none",
        }
        if raw not in aliases:
            raise ValueError(
                "SMTP_SECURITY must be one of: starttls, ssl, none "
                "(leave empty to derive from SMTP_USE_TLS)"
            )
        return aliases[raw]
    # Frontend URL for building verification/reset links in emails
    frontend_url: str = "http://localhost:3000"

    cors_origins: list[str] = ["http://localhost:3000"]
    trusted_proxy_ips: list[IPvAnyNetwork] = []
    log_level: str = "INFO"
    host: str = "0.0.0.0"
    port: int = 8000
    reload: bool = True

    # ── Rate Limiting ────────────────────────────────────────────────────────
    # All limits are configurable via environment variables.
    # Rate limiting state is process-local and is not shared across multiple workers.

    # Global API: requests per minute per identity
    rate_limit_global_requests: int = 100
    rate_limit_global_window_seconds: int = 60

    # Job submission: requests per window per identity
    rate_limit_jobs_requests: int = 5
    rate_limit_jobs_window_seconds: int = 600  # 10 minutes

    # Concurrent running jobs per identity
    rate_limit_jobs_concurrent: int = 3

    # Chat messages per minute per identity
    rate_limit_chat_requests: int = 20
    rate_limit_chat_window_seconds: int = 60

    # Login attempts per window per client IP and account pair
    rate_limit_login_requests: int = 5
    rate_limit_login_window_seconds: int = 900  # 15 minutes

    # Password reset per window per IP
    rate_limit_password_reset_requests: int = 3
    rate_limit_password_reset_window_seconds: int = 3600  # 1 hour

    # Email verification resend per window per IP
    rate_limit_verify_resend_requests: int = 3
    rate_limit_verify_resend_window_seconds: int = 900  # 15 minutes

    # ── Job watchdog ─────────────────────────────────────────────────────────
    # A job that has been RUNNING with NO status/progress update for longer
    # than this is considered orphaned — its in-process background task most
    # likely died — and is auto-failed when next read so the UI never polls a
    # "running" job forever.
    #
    # This measures time SINCE THE LAST update, not total runtime: the pipeline
    # writes progress as each stage starts (which bumps updated_at), and the
    # CPU-bound stages are offloaded to worker threads so the event loop keeps
    # serving those progress writes even during a heavy analysis. So a healthy
    # long-running analysis keeps resetting this clock; only a task that has
    # gone completely silent trips the watchdog. 5 minutes is well beyond any
    # single stage's expected quiet time while still failing dead jobs fast.
    job_stale_running_seconds: int = 300  # 5 minutes

    # ── AST parse watchdog ─────────────────────────────────────────────────────
    # Hard per-file timeout (seconds) for the AST/tree-sitter parser. Some real
    # source files (notably large/complex TSX) can drive the tree-sitter grammar
    # into pathological, effectively-unbounded parse times. Since Python threads
    # cannot be force-killed, a single such file would otherwise hang the whole
    # analysis at the "Parse AST" stage forever. parse_many() runs each file in a
    # disposable worker process and abandons any file that exceeds this budget,
    # recording it as a coverage gap so analysis always completes.
    ast_parse_file_timeout_seconds: float = 1.5


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide Settings singleton.

    Wrapped in ``lru_cache`` so it is constructed once and so tests can reset
    it via ``get_settings.cache_clear()`` to pick up patched environment vars.
    """
    return Settings()
