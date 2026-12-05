# SafeOps Intelligence

- The full project spec is in docs/SPEC.md. Read it before doing any work.
- Read PROGRESS.md first to see which phase we're in and what's done.
- Work on one phase only. Stop at the end of the phase, give the phase report, and wait for my approval.
- I'm a student learning AI engineering: explain decisions and follow the teaching rules in the spec.

## Git
- Commit small logical steps within a phase.
- Push each phase to a `phase-N` branch and open a pull request, so CI runs before I review.
- Only report a phase as done once CI is green on the PR.
- After I approve, merge the PR into main with the commit "Phase N: <summary>". Never push directly to main.
- Never commit .env or any secrets. Check what's staged before every commit.
- Never force-push, rewrite history, or change the remote without asking.

## Environment notes (Windows host)
- Python 3.12 is pinned for the backend (system default is 3.14). Use `uv`.
- Postgres, Redis, API and worker run in Docker Compose; CI runs on Linux.
- The worker does not auto-reload. After editing backend code, run `docker compose restart worker` before testing against it.
- This laptop is resource-limited. Cap model threads, reuse cached embeddings, and never run two CPU-heavy jobs at once.

## Skills
Use the matching skill when the situation comes up. Name it in your update when you use one. Don't run a skill when it adds nothing to a small change.
- Before writing a migration: backend-design:review-migration and backend-design:migration-safety
- Jobs, retries, anything that changes state or calls an outside service: backend-design:idempotency-and-side-effects
- Writing or changing SQL (vector search, keyword search, filters): backend-design:query-discipline; for slow or important queries, backend-design:explain-this-query
- Model choice, thread limits, reranking speed: backend-design:performance-and-scaling; huggingface-skills:hf-mem before loading a new model
- Writing tests: superpowers:test-driven-development and backend-design:testing-with-discernment
- Something broken or flaky: superpowers:systematic-debugging
- Before reporting a phase as done: superpowers:verification-before-completion, then engineering:code-review on the phase's diff
- Opening, finishing or merging a phase branch: superpowers:finishing-a-development-branch
- New or changed endpoints: backend-design:security-discipline
- Before Phase 9 publish: claude-security:claude-security (full scan)
- Frontend phases: design-skills:accessibility-audit (WCAG AA is required)
- Analytics page and eval charts: dataviz
- README and docs: writing-skills:google-dev-docs
- Phase 8–9 final check: audit-suite:audit-as-prod-readiness
- Stretch, hosted demo: huggingface-skills:huggingface-spaces