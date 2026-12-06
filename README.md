# Cortex

**Engineering Reasoning Engine** — Understand Code. Learn Engineering.

Cortex scans any GitHub repository, builds a code knowledge graph from AST-level analysis (Python `ast` + tree-sitter), and generates structured artifacts that explain your system — architecture diagrams, learning paths, interview prep, and more. The graph is stored in SQLite by default (no external database required).

---

## How It Works

At a high level, you point Cortex at a GitHub repository and it turns that codebase into a queryable knowledge graph plus a set of human-readable artifacts. Data flows left to right:

```
You → API (FastAPI) → Jobs → Analysis Pipeline → GitHub (fetch files)
                                     │
                                     ├─ parse (AST / tree-sitter)
                                     ├─ detect (quality / "vibe")
                                     ├─ build  → Knowledge Graph ─┐
                                     └─ generate → Artifacts ─────┤
                                                                  ▼
   Read services (insights, reasoning, chat, overview, navigate)  SQLite
```

1. **Submit** a repo URL. The API creates a background **job**.
2. The **pipeline** fetches files from GitHub, parses them, detects quality signals, builds the **knowledge graph**, and generates **artifacts**.
3. Everything persists to **SQLite**. Read-side services then query the graph to answer questions, render diagrams, search, and chat.

A generated component diagram of the backend lives at [`docs/architecture/cortex-component-diagram.svg`](docs/architecture/cortex-component-diagram.svg) — it is produced directly from the real import graph by `docs/architecture/generate_component_diagram.py`, so it stays honest as the code changes.

---

## Features

A running Cortex instance uses FastAPI, Next.js, and SQLite. Repository explanations come from deterministic graph and source analysis, with optional NVIDIA NIM wording refinement.

### Core Analysis Pipeline
The engine that turns a repository into structured knowledge.

- **Repository Scanning** — Paste any public GitHub URL. Cortex fetches the file tree and contents through the GitHub API (a `GITHUB_TOKEN` raises the rate limit from 60 to 5000 requests/hour) and indexes every file. No local clone required.
- **AST-Level Parsing** — Real abstract-syntax-tree analysis, not text grep. Python is parsed with the standard-library `ast` module; other languages use tree-sitter. Cortex extracts functions, classes, imports, and call relationships with accurate structure.
- **Code Knowledge Graph** — The heart of Cortex. Files become a graph of **nodes** (repository, modules, files, classes, functions, endpoints) connected by **typed relationships** (`CONTAINS`, `IMPORTS`, `CALLS`, `INHERITS`, `IMPLEMENTS`, `TESTS`). This graph is what every downstream feature queries. Stored in SQLite today.
- **Staged Pipeline** — Analysis runs as an ordered workflow: **fetch → parse → detect → build → generate**. Each stage reports live progress so the UI can show exactly where a job is.
- **Async Job Processing** — The pipeline runs in-process via FastAPI background tasks (no external broker needed). You get real-time **status and stage-progress** polling, and jobs can be cancelled mid-run.
- **Incremental Analysis** — On a re-scan, Cortex re-analyzes only the files that changed, avoiding full recomputation of large repositories.

### Generated Artifacts (6 Types)

The pipeline produces six kinds of ready-to-read documents, each grounded in the actual code.

| Artifact | What it is | Why it helps |
|---|---|---|
| **Architecture Diagrams** | Auto-generated Mermaid flowcharts of modules, dependencies, and service boundaries | See how a system fits together without reading every file |
| **Learning Paths** | An ordered curriculum of the concepts and patterns present in the codebase, from foundational to advanced | Learn a new codebase in a sensible sequence instead of wandering |
| **Interview Prep** | Technical questions derived from the project's real code, with model answers | Study a specific codebase for interviews or reviews |
| **Vibe Code Reports** | Flags likely AI-generated anti-patterns — missing error handling, duplicated logic, inconsistent naming | Catch low-quality or machine-generated code before it ships |
| **API Specifications** | Extracted API contracts and endpoint documentation | Understand the surface area of a service quickly |
| **Onboarding Guides** | Structured guides for developers joining a project | Shorten ramp-up time for new team members |

### Code Intelligence & Insights

Beyond raw structure, Cortex analyzes quality and risk.

- **Code Insights** — Structural metrics such as complexity, coupling, and cohesion, computed from the graph.
- **Security Analysis** — Scans for security-relevant patterns and issues in the analyzed code.
- **Performance Analysis** — Flags performance-sensitive constructs and potential hotspots.
- **Testing Analysis** — Assesses test coverage signals and testing patterns across the repository.
- **Blast Radius Analysis** — For any module or symbol, visualizes which dependent parts of the system a change would affect, so you can gauge impact before editing.

### Reasoning Engine

A graph-traversal reasoning layer that composes context and produces evidence-backed explanations rather than guesses.

- **Contextual Reasoning** — Traverses the knowledge graph to resolve references and assemble the relevant context for a question.
- **Scoped Explanations** — Explains a specific symbol, file, or module using only evidence found in the graph.
- **Learning Path Generation** — Builds the ordered curriculum used by the Learning Path artifact.
- **Root-Cause Analysis** — Traces a problem back through call and dependency edges to likely origins.
- **Fix Intelligence** — Suggests where and how a fix should land, informed by the surrounding graph.

### Interactive Features

How you explore an analyzed repository.

- **AI Chat** — A conversational interface grounded in the knowledge graph. Cortex authors an evidence-backed answer **deterministically** from the graph; NVIDIA NIM (if configured) only refines the wording. A grounding guard rejects any file or symbol the model invents. The feature is fully functional with NIM turned off.
- **Conversation Memory** — Chat retains per-session context and repository facts so follow-up questions stay coherent.
- **Full-Text Search** — SQLite **FTS5**-powered search across all analyzed artifacts and code.
- **Knowledge Graph Viewer** — Interactive visualization (React Flow) for exploring and querying code relationships.
- **Code Navigation** — Jump-to-definition-style navigation across the analyzed codebase.
- **Repository Overview** — A high-level summary dashboard for any analyzed repo, aggregating stats and insight scores.
- **Diagram Viewer** — Renders the generated architecture and dependency diagrams in the UI.

### Platform Features

The production-minded plumbing around the product.

- **User Authentication** — Full account lifecycle: signup, login, email verification, and password reset, with JWT-based auth.
- **Startup Safety Checks** — The app refuses to boot with the insecure default `JWT_SECRET` unless `ALLOW_INSECURE_JWT_SECRET=true` (dev only), and warns clearly about missing `GITHUB_TOKEN`/`NIM_API_KEY`/`INTERNAL_SECRET`.
- **Deployment scope** — Run one API process per database. In-process jobs interrupted by a restart are marked failed and can be retried. Deploy the frontend over HTTPS to use Secure session cookies. Existing browser sessions created before the cookie migration require a fresh login.
- **Background Jobs** — Submit, track, and cancel analysis jobs with real-time status; jobs orphaned by a restart are automatically marked failed so nothing hangs forever.
- **Rate Limiting** — Built-in request throttling middleware to prevent abuse.
- **Health Probes** — Liveness and readiness endpoints for orchestration.
- **Structured Logging & Correlation** — `structlog`-based structured logs with a correlation ID per request for traceable debugging.
- **Clean Architecture** — Every module is split into `domain → application → infrastructure → presentation`, with dependency rules defined in `backend/.importlinter`.
- **Docker-First Deployment** — A single `docker compose up` brings up the entire stack.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 14 · TypeScript · Tailwind CSS · React Flow · Framer Motion |
| Backend | Python 3.11 · FastAPI · structlog · tree-sitter · Python `ast` |
| Databases | SQLite (jobs, artifacts, graph, memory) · SQLite FTS5 (full-text search) |
| Job processing | In-process FastAPI background tasks (default) |
| Infrastructure | Docker · Docker Compose · GitHub Actions |
| AI | NVIDIA NIM API (**optional** — used only to refine wording; Cortex produces its own deterministic, evidence-grounded analysis and answers with NIM off) |

---

## Quick Start

```bash
git clone https://github.com/SUDHEER-KANDURU/cortex.git
cd cortex
cp docker/.env.example docker/.env
docker compose --env-file docker/.env -f docker/docker-compose.yml up
```

Frontend → http://localhost:3000
API health → http://localhost:3000/api/v1/health

---

## Project Structure

```
cortex/
├── frontend/        Next.js 14 app — UI, job submission, artifact viewer
├── backend/         FastAPI API · In-process jobs · Clean Architecture
├── docker/          Docker Compose stack — all services
├── infrastructure/  Dockerfiles for api, worker, frontend
├── docs/            Architecture, API, and development documentation
├── scripts/         Dev setup, DB seed, lint scripts
└── .github/         CI/CD workflows and issue templates
```

---

## Services

| Service | URL | Description |
|---|---|---|
| frontend | http://localhost:3000 | Next.js frontend |
| api | http://api:8000 | FastAPI backend on the Compose network |
| api docs | http://api:8000/api/docs | Swagger UI on the Compose network |
| worker | — | Background job processor |

### Docker commands

```bash
docker compose -f docker/docker-compose.yml up --build     # build and start
docker compose -f docker/docker-compose.yml up -d --build  # background
docker compose -f docker/docker-compose.yml down           # stop (keeps volumes)
docker compose -f docker/docker-compose.yml down -v        # stop + delete volumes
```

### Client IPs behind Compose

The public Compose listener is the ingress on port 3000. It removes incoming client IP headers and supplies the socket peer address to Next.js. The Next.js proxy appends that address to the forwarded chain. Keep the Next.js and FastAPI containers unexposed when using this setup.

In `docker/.env`, set `TRUSTED_PROXY_IPS` to a JSON array containing the frontend container's IP on `cortex_network`. Use that network's actual CIDR if the IP changes and every peer on the network is under your control. For example, `TRUSTED_PROXY_IPS=["172.28.0.0/24"]` is appropriate only if inspection shows that subnet. Find the network with `docker network ls`, then run `docker network inspect <project>_cortex_network` to see its subnet and attached container addresses. Apply the setting with `docker compose --env-file docker/.env -f docker/docker-compose.yml up -d`. The default `[]` uses the direct peer for rate limiting.

---

## Frontend Dev

```bash
cd frontend
npm install
npm run dev        # http://localhost:3000
npm run build
npm run lint
npm run test
npm run test:coverage
```

Set `CORTEX_API_ORIGIN` in `frontend/.env.local` to override the server-side backend URL (default: `http://localhost:8000`). Browsers use the same-origin `/api/v1` route.

---

## Backend Dev

```bash
cd backend
python -m venv venv
source venv/bin/activate    # Windows: venv\Scripts\activate
pip install -r requirements-dev.txt
# Set JWT_SECRET in backend/.env to a random value of at least 32 characters.
uvicorn cortex.main:app --app-dir src --reload --port 8000 --no-proxy-headers
```

---

## Backend Modules

| Module | Responsibility |
|---|---|
| jobs | Job lifecycle — create, track status, cancel |
| artifacts | Store and retrieve generated documentation artifacts |
| graph | Build and query the engineering knowledge graph (SQLite-backed) |
| pipeline | Orchestrate repo analysis as an in-process staged pipeline (fetch → parse → vibe → graph → artifact) with live stage progress |
| insights | Structural code analysis and metrics |
| chat | Conversational interface grounded in the graph; NIM refines wording only (optional) |
| memory | Conversation context and memory management |
| diagrams | Architecture and dependency diagram generation |
| search | Full-text search across artifacts and code (FTS5) |
| overview | Repository-level summary and statistics |
| auth | User authentication — signup, login, verify, reset |
| reasoning | Graph-based reasoning engine for context composition |
| navigate | Code navigation and jump-to-definition |
| health | Liveness and readiness probe endpoint |
| shared | Exceptions, structured logging, correlation middleware, rate limiting |

Clean Architecture — four layers per module: `domain/` → `application/` → `infrastructure/` → `presentation/`
The `domain/` layer has zero outward dependencies. Run `lint-imports` from `backend/` with `PYTHONPATH=src` to check the architecture contracts.

---

## API Contract

| Method | Path | Description |
|---|---|---|
| GET | /api/v1/health | Liveness + readiness probe |
| POST | /api/v1/jobs | Submit a new analysis job |
| GET | /api/v1/jobs | List all jobs |
| GET | /api/v1/jobs/{id} | Get job status |
| DELETE | /api/v1/jobs/{id} | Cancel a job |
| GET | /api/v1/artifacts/{id} | Get an artifact |
| GET | /api/v1/artifacts/job/{job_id} | List artifacts for a job |
| GET | /api/v1/graph/nodes | Query graph nodes |
| GET | /api/v1/graph/relationships | Query graph edges |
| POST | /api/v1/chat | Send a chat message |
| GET | /api/v1/memory/{session_id} | Retrieve conversation memory |
| GET | /api/v1/search | Full-text search across artifacts |
| GET | /api/v1/overview/{job_id} | Get repository overview |
| GET | /api/v1/insights/{job_id} | Get code insights for a job |
| GET | /api/v1/diagrams/{job_id} | Get generated diagrams |
| GET | /api/v1/navigate/{job_id} | Navigate code structure |
| POST | /api/v1/reasoning/query | Query the reasoning engine |
| POST | /api/v1/auth/signup | Create a new account |
| POST | /api/v1/auth/login | Authenticate and get token |
| POST | /api/v1/auth/verify | Verify email address |
| POST | /api/v1/auth/reset-password | Reset user password |

---

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `JWT_SECRET` | **Yes (production)** | Signing key for auth tokens. The default is an insecure placeholder; the app refuses to start with it unless `ALLOW_INSECURE_JWT_SECRET=true` (dev only). |
| `ALLOW_INSECURE_JWT_SECRET` | No | Set `true` for local dev to permit the default `JWT_SECRET`. Must be `false`/unset in production. |
| `GITHUB_TOKEN` | Recommended | Raises GitHub API limit from 60 to 5000 req/hr |
| `NIM_API_KEY` | Optional | Enables NVIDIA NIM wording refinement for chat/explanations. Cortex works fully without it. |
| `INTERNAL_SECRET` | Optional | Secures internal job completion callbacks. Empty disables them. |
| `ALLOW_PRIVATE_REPOS` | No | Defaults to false. Keep it off on shared deployments and use a read-only GitHub token limited to public repositories. |
| `DATABASE_URL` | No | Database URL. Defaults to `sqlite+aiosqlite:///./cortex.db`. Use the sqlite+aiosqlite driver. |
| `SMTP_HOST` | For email | SMTP server for verification / password-reset / password-change emails. Empty means no email is sent (flows still work, codes are never logged). |
| `SMTP_PORT` | No | SMTP port. 587 (STARTTLS, default) or 465 (implicit TLS). |
| `SMTP_USER` / `SMTP_PASSWORD` | For email | SMTP credentials. Required for `starttls`/`ssl` modes; not needed for `none` (local Mailpit). |
| `SMTP_SECURITY` | No | `starttls` (default), `ssl` (port 465) or `none` (plaintext, local Mailpit only). Empty falls back to the legacy `SMTP_USE_TLS` boolean. |
| `SMTP_FROM_EMAIL` / `SMTP_FROM_NAME` | No | Envelope/From header. Defaults to `noreply@cortex.dev` / `Cortex`. With Gmail, the From address must equal `SMTP_USER`. |

---

## Email

Verification-code, password-reset and password-change emails are sent over SMTP. A send failure never fails the HTTP request; the same generic response is returned so account existence is not revealed.

### Local testing (Mailpit)

Run the stack with the mail override; no SMTP credentials are needed:

```bash
docker compose -f docker/docker-compose.yml -f docker/docker-compose.mail.yml up --build
```

Mailpit catches every outgoing email at `http://localhost:8025` and accepts plaintext SMTP (`SMTP_SECURITY=none`). To test the full local flow without a provider, register a user and read the code in the Mailpit UI.

### Real delivery (a provider)

1. Put the SMTP values in **`docker/.env`** for the Docker stack, or **`backend/.env`** for local (non-Docker) runs — the `api` service receives `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME`, `SMTP_USE_TLS`, `SMTP_SECURITY` through compose pass-through.
2. Gmail (personal testing only): `smtp.gmail.com`, port 587, `SMTP_SECURITY=starttls`, an app password from a 2-step-verification account, and `SMTP_FROM_EMAIL` equal to the Gmail address used as `SMTP_USER`.
3. A transactional provider (Postmark, Mailgun, SendGrid, Brevo, Resend, ...): its SMTP host, port 587, `SMTP_SECURITY=starttls`, API-key style `SMTP_USER`/`SMTP_PASSWORD`.
4. Verify one delivery:

```bash
# local run (from backend/):
venv/Scripts/python.exe scripts/send_test_email.py you@example.com    # Windows
. venv/bin/activate && python scripts/send_test_email.py you@example.com  # POSIX

# inside the Docker stack:
docker compose -f docker/docker-compose.yml -f docker/docker-compose.mail.yml \
    exec api python scripts/send_test_email.py you@example.com
```

The script prints `sent`, or the error type and the provider's short SMTP response. On startup the API logs one line: `smtp_configured (mode=…, host=…)` or `smtp_not_configured; emails will not be sent`.

**Deliverability note:** for production use a transactional provider with a verified sending domain (SPF and DKIM set up, DKIM-signed mail). Gmail app passwords work for personal testing but are not a production delivery path.


---

## Scripts

| Script | When to use |
|---|---|
| `setup-dev.sh` | First-time dev environment setup (install deps, copy env) |
| `seed-graph.sh` | Populate the knowledge graph with a sample code graph |
| `lint-all.sh` | Run all linters (frontend ESLint + Prettier, backend ruff) |

```bash
chmod +x scripts/*.sh
./scripts/setup-dev.sh
```

---

## CI/CD

| Workflow | Trigger | Jobs |
|---|---|---|
| `ci.yml` | PR to `main` | frontend-lint, frontend-test, backend-lint, backend-test |
| `release.yml` | Push tag `v*.*.*` | Build + publish Docker images |
| `security.yml` | Weekly + PR | Dependency vulnerability scan |

---

## Status

Active development — v0.1 Foundation in progress.

### Account and repository access

Jobs created before ownership tracking that have no owner cannot be accessed
through private APIs. A verification or reset code requires the account email.
Request a fresh code if it was issued before the code-storage migration.
Signing out or changing a password revokes sessions across the account.

The production Compose file requires a strong JWT secret. To explicitly opt
into insecure local development with the Compose override, set
`ALLOW_INSECURE_JWT_SECRET=true` and use the documented development placeholder
in your local environment.
