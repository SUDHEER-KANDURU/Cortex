# Cortex

Cortex analyzes a GitHub repository and builds an evidence-backed knowledge graph from its source files. It uses Python AST parsing and tree-sitter grammars to index symbols and references, then provides architecture diagrams, blast-radius analysis, code insights, navigation, and repository-grounded question answering. Its deterministic analysis remains available without an LLM; when configured, an optional LLM can refine chat wording.

## What makes Cortex different

- Resolved reference edges record source-file and line provenance, a resolution reason, and deterministic confidence information. Structural `CONTAINS` edges represent hierarchy and do not have source-reference provenance.
- References that do not resolve to an internal graph edge are stored separately as external, ambiguous, or unresolved records rather than being silently discarded.
- Internal resolution metrics exclude external references. When there are no internal references, the resolution rate is `n/a` (`null` in the API), not 100%.
- Architecture diagrams aggregate relationships, include source evidence where available, explain the path keywords used for layer assignment, and disclose truncation with shown and total counts.
- Answer producers build grounded drafts from analyzed graph data. An optional LLM is used only as a wording layer in chat and is guarded against adding unsupported files or symbols.

## Architecture

```text
GitHub repository
        ↓
GitHub fetch → AST / tree-sitter parse → symbol table → graph build
                                                  ↓
                                 SQLite persistence and FTS index
                                                  ↓
                         diagrams · insights · blast radius · answers
```

The backend follows domain, application, infrastructure, and presentation packages. The contracts in `backend/.importlinter` enforce that selected domain packages do not import their infrastructure or presentation layers, and that selected application packages do not import infrastructure directly.

## Features

- **Repository jobs and progress:** submit and track analyses through `cortex.jobs` and the pipeline orchestrator in `cortex.pipeline`.
- **Authentication and accounts:** registration, login, email verification, password reset, and SMTP delivery in `cortex.auth`.
- **Knowledge graph:** nodes, relationships, evidence, non-edge references, and reference metrics in `cortex.graph`; graph construction is in `cortex.pipeline.infrastructure.graph_builder`.
- **Code parsing:** Python AST parsing and grammar-backed parsing for configured languages in `cortex.pipeline.infrastructure.ast_parser` and `tree_sitter_parser`.
- **Architecture diagrams:** layered and Markdown diagram generation in `cortex.pipeline.infrastructure`; diagram endpoints are in `cortex.diagrams`.
- **Insights:** deterministic repository, security, performance, and testing analysis in `cortex.insights`.
- **Blast radius:** dependency traversal and impact analysis in `cortex.overview.blast_radius`.
- **Grounded answers and navigation:** answer producers and reasoning in `cortex.reasoning`, repository chat in `cortex.chat`, and source navigation in `cortex.navigate`.
- **Search and repository memory:** FTS-backed code/fact search in `cortex.search`; durable repository facts are handled by `cortex.memory`.
- **Web interface:** Next.js features for jobs, graph, diagrams, insights, answers, navigation, and chat live under `frontend/src/features`.

## Quick start with Docker

Docker Compose files are in `docker/`. From the repository root:

```sh
cd docker
cp .env.example .env
```

Set `JWT_SECRET` in `docker/.env` to a unique random value of at least 32 characters; for example, generate one with `openssl rand -hex 32`. Keep real credentials in the ignored `.env` file and never commit it. The example file contains placeholders. `GITHUB_TOKEN` is optional for public repositories but raises the GitHub API rate limit. `NIM_API_KEY` is optional. `INTERNAL_SECRET` enables the internal job completion/failure callbacks.

Start Cortex with the Compose command:

```sh
docker compose up --build --wait
```

Open the application at <http://localhost:3000>. The API health endpoint is <http://localhost:3000/api/v1/health> through ingress; the API service itself listens on port 8000 inside the Compose network. SQLite data is stored in the `cortex_data` named volume.

### Local email with Mailpit

Use the Mailpit Compose override to receive verification and password-reset messages locally:

```sh
docker compose -f docker-compose.yml -f docker-compose.mail.yml up --build --wait
```

Mailpit’s inbox is at <http://localhost:8025>. The override configures plaintext SMTP only between the local containers; it does not publish the SMTP port.

### Real SMTP

Set the `SMTP_*` variables in `docker/.env` for the API container. Use `SMTP_SECURITY=starttls` with the usual port 587 or `SMTP_SECURITY=ssl` with port 465. Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, and optionally `SMTP_FROM_NAME`. `SMTP_SECURITY=none` is intended for local Mailpit only. Keep real SMTP credentials out of the example file and source control.

## Local development without Docker

### Backend

From the repository root, create and activate a virtual environment, then install the backend requirements:

```sh
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux instead:
# source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
```

Copy `backend/.env.example` to `backend/.env` if you need local configuration (from `backend/`, run `Copy-Item .env.example .env` in PowerShell or `cp .env.example .env` in macOS/Linux). Put real local values only in the copied `.env`, not the example. For local SMTP, configure its `SMTP_*` values there; Mailpit can also be used if it is running separately. Start the API with:

```sh
python -m uvicorn cortex.main:app --app-dir src --reload
```

The API listens at <http://localhost:8000>; interactive API documentation is at <http://localhost:8000/api/docs>. Configure a safe local SQLite `DATABASE_URL` if you do not want to use the default `./cortex.db` path. `SQLITE_JOURNAL_MODE=DELETE` is available for databases stored in sync-managed folders.

### Frontend

In another terminal:

```sh
cd frontend
npm ci
npm run dev
```

The frontend development server is at <http://localhost:3000>. The package scripts also provide:

```sh
npm test
npx tsc --noEmit
npm run lint
```

## Testing

Run backend tests from `backend/` with the project virtual environment:

```sh
.venv/Scripts/python.exe -m pytest -q   # Windows PowerShell
# .venv/bin/python -m pytest -q         # macOS / Linux
```

Check the import boundaries and Python lint from `backend/`:

```sh
# PowerShell:
$env:PYTHONPATH = "src"
lint-imports
ruff check src tests
```

On macOS or Linux, use `PYTHONPATH=src lint-imports`. Frontend tests, type checking, and lint are run from `frontend/`:

```sh
npm test
npx tsc --noEmit
npm run lint
```

## Security notes

- Passwords are hashed with bcrypt. Email verification and password-reset codes are stored as keyed digests, expire, and are limited to five attempts.
- JWT access and refresh tokens carry a user token version. Logout and password changes increment that version to revoke earlier tokens. Startup rejects a weak or default JWT secret unless the explicit local-development override is enabled.
- Job-owned resources require the authenticated owner; a job belonging to another user is returned as not found.
- Rate limits cover general API use and sensitive actions such as job submissions, concurrent jobs, chat, login, password reset, and verification resends. Rate-limit state is process-local.
- GitHub URLs are parsed by a strict shared parser before requests are made. Private repositories are disabled unless explicitly allowed in configuration.
- Internal job callbacks require `INTERNAL_SECRET`; they are disabled when it is absent.

## Known limitations

- Call resolution is deterministic and name-based. It does not reliably preserve receiver/type information, and references that cannot be matched to an internal symbol may be classified as external based on repository and language evidence.
- Structural understanding depends on the tree-sitter grammars installed and the parser mappings implemented in the code. Recognized code extensions are not all necessarily structurally parsed.
- SQLite is the configured persistence backend and is intended for a single-node deployment. Rate-limit state is also local to each process.
- Pipeline jobs run in-process as FastAPI background tasks; they are not backed by a separate durable worker queue.

## Roadmap

- Complete deterministic question routing to the most relevant graph-backed producer.
- Extend answer validation to check claimed files, symbols, and relationships against graph evidence.
- Add a deterministic evaluation set and record its baseline only after running it.
