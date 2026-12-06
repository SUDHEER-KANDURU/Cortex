# Environment Variables

Docker variables are set in `docker/.env` (copy from `docker/.env.example`).
Backend variables can also be set in `backend/.env` for local runs. Cortex uses
SQLite by default, so no database credentials are required to run it.

## Docker Variables (`docker/.env.example`)

| Variable          | Default                    | Description                                             |
|-------------------|----------------------------|---------------------------------------------------------|
| `GITHUB_TOKEN`    | — (empty)                  | GitHub PAT; raises API limit from 60 → 5000 req/hr      |
| `NIM_API_KEY`     | — (empty)                  | NVIDIA NIM key for optional AI refinement; falls back to rule-based |
| `INTERNAL_SECRET` | `change-me-to-random-string` | Secret for internal pipeline callback endpoints (`/complete`, `/fail`) |
| `JWT_SECRET`      | `change-me-in-production`  | JWT signing secret (at least 32 characters in production)          |
| `LOG_LEVEL`       | `INFO`                     | `DEBUG`, `INFO`, `WARNING`, or `ERROR`                  |

## Frontend Variables

| Variable              | Default                 | Description         |
|-----------------------|-------------------------|---------------------|
| `CORTEX_API_ORIGIN` | `http://localhost:8000` | Cortex API base URL |

## Application / Backend Variables (see `backend/src/cortex/config.py`)

| Variable        | Default                                  | Description                                                    |
|-----------------|------------------------------------------|----------------------------------------------------------------|
| `DATABASE_URL`  | `sqlite+aiosqlite:///./cortex.db`        | Storage backend. Default is SQLite (no external DB needed).    |
| `CORS_ORIGINS`  | `["http://localhost:3000"]`              | Allowed CORS origins                                           |
| `HOST` / `PORT` | `0.0.0.0` / `8000`                       | Bind address for the API                                      |

### Optional / not required by default

Cortex runs entirely on SQLite. The settings below exist in `config.py` for an
*optional* alternate deployment and are **not required** for the default setup:

| Variable       | Purpose (optional)                                              |
|----------------|-----------------------------------------------------------------|
| SMTP (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, ...) | Enable outbound verification/reset emails. If unset, email sending is skipped. |
