# Hazwise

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
- Never add Co-Authored-By trailers or 'Generated with Claude Code' lines to commits or PR descriptions.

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

### When skills overlap
Several installed skills do the same job. Use only the one named here and skip the others, even when their descriptions match:
- Debugging: superpowers:systematic-debugging
- Tests: superpowers:test-driven-development with backend-design:testing-with-discernment
- Code review: engineering:code-review
- Design questions before a big step: mattpocock-skills:grill-me (not superpowers:brainstorming)
- Planning: the phase plan in PROGRESS.md. Don't use writing-plans, to-spec, to-tickets, implement or wayfinder unless I ask.
- Decisions: ADRs go in docs/DECISIONS.md with the next number, never docs/adr/, whichever skill writes them
- Glossary: mattpocock-skills:domain-modeling, kept in CONTEXT.md
- Final audit (Phase 9): claude-security:claude-security, audit-suite:audit-as-prod-readiness and design-skills:accessibility-audit, one per concern; don't also run audit-suite:full-audit. Optional: mattpocock-skills:improve-codebase-architecture.

## Agent skills

### Issue tracker

Issues live in GitHub Issues for codelympian/Hazwise, via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: needs-triage, needs-info, ready-for-agent, ready-for-human, wontfix. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one root `CONTEXT.md` (created when first needed); ADRs live in `docs/DECISIONS.md`. See `docs/agents/domain.md`.
