# Production Readiness Audit: Hazwise at the end of Phase 9

**Perspective**: Production Readiness Engineer
**Date**: 2026-12-12
**Plan**: the `phase-9` branch as a whole (docs/SPEC.md §13, PROGRESS.md "Phase 9 plan")

## Plan Summary

Hazwise ships as a local portfolio demo: Docker Compose runs Postgres (pgvector), Redis, the FastAPI API and the arq worker, and the Next.js frontend runs on the host. The production risks are a dependency failing mid-job, the stack being reachable from outside the laptop, and settings that are right for development but wrong for a hosted deployment.

## Files Reviewed

| File | Production Role | Risk |
|------|----------------|------|
| `docker-compose.yml` | Runs every backend service | High: port bindings, restart policy |
| `backend/app/config.py` | Settings and the production guard | Medium: which unsafe defaults are refused |
| `backend/app/api/auth.py` | Session cookie | Medium: `Secure` flag comes from config |
| `backend/app/api/health.py` | Health endpoint used by Compose | Low |
| `backend/app/worker/settings.py`, `ingest.py`, `assess.py`, `extract.py` | Background jobs and their recovery | Medium: crash mid-job |
| `backend/app/llm/anthropic_provider.py`, `openai_provider.py`, `base.py` | Outbound LLM calls | Medium: timeouts, retries |
| `backend/app/assistant/service.py` | Assistant answer path | Low: provider failure handling |
| `backend/app/storage/local.py` | Uploaded files | Low: write atomicity |
| `backend/alembic/versions/20261210_0008_assessment_timezone.py` | Phase 9 migration | Low |
| `.env.example`, `README.md` | What a new operator configures | Medium: documented defaults |

## Verdict: APPROVE WITH CHANGES

The one critical issue (services published on every network interface) was fixed during this audit (ADR-071). The remaining items matter only for a hosted deployment, which is out of scope for Phase 9 and is now named as a limitation in the README.

## Critical Issues (Must Fix)

| # | Issue | File(s) | Production Failure Mode | Fix |
|---|-------|---------|------------------------|-----|
| 1 | **Fixed in this phase.** Postgres, Redis and the API were published as `"6379:6379"` and so on, which Docker binds to every interface. | `docker-compose.yml` | Anyone on the same network reaches Redis without a password. arq jobs are pickled, so a crafted job runs code in the worker, which holds the LLM API key and database credentials. Shown with a throwaway Redis on the default binding: it answered `PING` on the Wi-Fi address. | Ports published on `127.0.0.1` only (commit `080f3e3`, ADR-071). Verified: Wi-Fi and WSL addresses closed on 6379, 5433 and 8000; `localhost` open; host-side tests pass. |

## Recommendations

| # | Issue | Why | Fix |
|---|-------|-----|-----|
| 1 | The production guard refuses the placeholder `JWT_SECRET` and a `*` CORS origin, but not `COOKIE_SECURE=false`. | A hosted deployment that forgets the flag sends the session cookie over plain HTTP. | Phase 10: refuse `cookie_secure=False` when `APP_ENV=production`, with a unit test beside the existing ones in `tests/unit/test_security.py`. |
| 2 | Redis has no password, and arq uses pickle. | Safe now that Redis is local-only; not safe on any shared network or host. | For a hosted demo: `requirepass` plus `REDIS_URL` with the password, and keep Redis off public interfaces. |
| 3 | No database backup story. | `pgdata` is a Docker volume; `docker compose down -v` or a disk failure loses every assessment and sign-off. | For a hosted demo: a scheduled `pg_dump` to separate storage, with one restore test. |
| 4 | No rate limiting. | One user can spend the LLM budget. | Already planned for Phase 10 (owner's decision this phase). |
| 5 | The API runs with `--reload` and the source mounted. | Correct for development; wrong for production (slower, and a file change restarts the server). | A separate production Compose file or image command for any hosted deployment; the README now says the stack is for development. |

## Nice-to-Haves

| # | Suggestion | Rationale |
|---|------------|-----------|
| 1 | Show a fixed message for provider errors in the assistant instead of `str(exc)`. | Adapter messages are ours, but a fixed text keeps provider details out of the UI. |
| 2 | Security headers (`X-Content-Type-Options`, `Referrer-Policy`, a CSP) on the Next.js app. | Document downloads already set `nosniff` and `CSP: sandbox`; the app pages set none. Matters once hosted. |
| 3 | An alert on the `stale_documents_requeued` and `stale_assessments_requeued` warnings. | They mean a worker died mid-job; today they only appear in the logs. |

## Failure Mode Analysis

| Scenario | What Fails | User Impact | Recovery | Plan Handles It? |
|----------|-----------|-------------|----------|-------------------|
| Worker crashes mid-job | The running ingestion or analysis | Item stays "processing" | `restart: unless-stopped` brings the worker back; startup and a 5-minute cron re-queue stale items (ADR-033) | Yes |
| Redis briefly unreachable | Worker connection | Jobs wait in the queue | Worker restarts on crash (the Phase 9 fix after a real incident); `/health` returns 503 | Yes |
| Postgres down | Every request | Errors; `/health` 503 | Compose restarts the container; data is in the `pgdata` volume | Yes, apart from backups (Rec. 3) |
| LLM provider slow or down | Answers, extraction, explanations | Assistant shows an error status; runs retry | Timeout `LLM_TIMEOUT_S`, 2 SDK retries; extraction retries provider errors and records failures | Yes |
| LLM rejects a request (4xx) | That call | Clear error | Not retried, because the same request gets the same answer (`base.py`) | Yes |
| Crash during an upload write | The stored file | None | Write to `.tmp`, then atomic `replace` | Yes |
| Bad deploy after migration 0008 | Rollback | None | Column has a constant default; the old app ignores it; downgrade drops it | Yes |
| Device on the same Wi-Fi probes the laptop | Was: Redis, Postgres, API | Was: code execution in the worker | Ports bound to `127.0.0.1` | Yes, since ADR-071 |
| Unknown timezone name sent to the API | Was: a 500 for folder names like `Africa` | Was: server error | Names checked against tzdata's zone list | Yes, since this phase's review |

## Environment Checklist

| Concern | Dev | Prod | Gap? |
|---------|-----|------|------|
| File paths | `STORAGE_LOCAL_PATH=/app/storage` on a named volume | Same interface; S3 is future work | No, for the demo |
| Network | Ports on `127.0.0.1`; services talk by name inside Compose | Needs a reverse proxy with TLS | Yes, for hosting (README limitation) |
| Permissions | API and worker run as the non-root user `hazwise` (uid 1000, `backend/Dockerfile`) | Same | No |
| Config | `.env` from `.env.example`; guard refuses the placeholder secret and `*` CORS in production | Also needs `COOKIE_SECURE=true` and a Redis password | Yes (Rec. 1, 2) |
| Build output | Frontend built by `pnpm build` (CI builds it too); API image built by Compose | Same | No |

## Verdict Details

- E2E Flow: PASS (the fresh-clone check ran the README from a new folder; CI runs the Playwright test on a clean stack)
- Error Recovery: PASS (stale-job recovery, restart policy, bounded LLM retries)
- Data Integrity: CONCERNS (no backups for a hosted deployment; fine for a local demo)
- Environment Parity: CONCERNS (development Compose only; now documented, ports fixed)
- Observability: PASS (structured logs with request IDs, health endpoint with per-dependency checks, warnings when stale jobs are re-queued)
