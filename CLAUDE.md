# SafeOps Intelligence

- The full project spec is in docs/MASTER_PROMPT.md. Read it before doing any work.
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