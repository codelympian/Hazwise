# SafeOps Intelligence

AI-assisted HSE (Health, Safety and Environment) document intelligence and pre-job risk decision support.

> **Status:** in progress (portfolio project). See [PROGRESS.md](PROGRESS.md). The full README, with evaluation results, is written in Phase 9.
>
> **Decision support only.** SafeOps never states that a job is safe. It does not replace competent HSE personnel, permit-to-work systems or approved risk assessments. All data in this repo is **synthetic** and all organizations are fictional.

## Quickstart (local)

Requirements: Docker, [uv](https://docs.astral.sh/uv/), Node 24 + pnpm, GNU make. On Windows, run `make` from Git Bash.

```bash
make env              # create .env from .env.example (edit JWT_SECRET for any shared use)
make install          # backend + frontend dependencies
make up               # Postgres (pgvector), Redis, API and worker in Docker
make download-models  # one-time: pinned embedding + reranker models (~150 MB) into a Docker volume
make seed             # demo orgs + logins, and queues the 82-file SYNTHETIC corpus for processing
make dev              # also starts the frontend at http://localhost:3000
```

After `make seed`, open **Documents** and watch the files move from *Queued* to *Ready* (a minute or two on a laptop CPU). Embeddings run locally with `BAAI/bge-small-en-v1.5` (no API key). After the one-time download, the running stack works offline.

- App: http://localhost:3000. API docs: http://localhost:8000/docs.
- Postgres is published on host port **5433** (not 5432), to avoid clashing with a local install.
- The default `LLM_PROVIDER=mock` needs no API key. AI output is labelled `[MOCK]` and a banner is shown.

### Demo logins (local demo only)

The password for all of these is the `DEMO_PASSWORD` value in `.env` (default `SafeOpsDemo!2026`).

| Org | Email | Role |
|---|---|---|
| Kestrel Energy (fictional, org A) | `admin@kestrel.example` | admin |
| | `reviewer@kestrel.example` | reviewer |
| | `engineer@kestrel.example` | engineer |
| Harrow Petrochem (fictional, org B) | `admin@harrow.example` | admin |
| | `engineer@harrow.example` | engineer |

## Development

```bash
make download-models-local  # once: models for host-side tests (backend/.cache)
make test      # backend (pytest, needs `make up`) + frontend (Vitest)
make lint      # ruff, mypy --strict, eslint, tsc --strict
make api-types # regenerate the typed frontend client after changing the API
make help      # all commands
```

## How this was built

I wrote the specification for this project ([docs/SPEC.md](docs/SPEC.md)): the scope, the phase plan, the decision points and the evaluation targets. I built it phase by phase, using Claude Code for the implementation.

At each decision point I made the choice. That included the embedding model, the database design, how the frontend talks to the API, and how retrieval is evaluated. Those choices and their trade-offs are recorded in [docs/DECISIONS.md](docs/DECISIONS.md). I reviewed and approved every phase before it was merged. From Phase 3 on, each phase goes through a pull request so CI runs before I review it.

## Docs

- [docs/SPEC.md](docs/SPEC.md): the original build specification
- [docs/PLAN.md](docs/PLAN.md): architecture, dependencies, phase plan, risks
- [docs/DECISIONS.md](docs/DECISIONS.md): architecture decision records
