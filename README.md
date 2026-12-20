# Hazwise

[![CI](https://github.com/codelympian/Hazwise/actions/workflows/ci.yml/badge.svg)](https://github.com/codelympian/Hazwise/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)
![Node 24](https://img.shields.io/badge/node-24-green.svg)

AI-assisted HSE (health, safety and environment) document intelligence and pre-job risk decision support.

![The Hazwise assistant answering a question about gas testing, with numbered citations and the cited passage open in the evidence panel](docs/images/assistant.png)

<!-- DEMO VIDEO: add the link here after recording (script: docs/DEMO.md). -->

> **Decision support only.** Hazwise never states that a job is safe. It does not replace competent HSE personnel, permit-to-work systems or approved risk assessments. Every AI finding needs review by a qualified person.
>
> All data in this repository is **synthetic**, and every organization, site and person is fictional. Hazwise is also tested on three public CSB and BSEE reports, which `make eval-real` downloads; they aren't in the repository.

## The problem

Industrial sites keep years of incident reports, near-miss reports, procedures, permits and job safety analyses. The lessons in them are hard to use: they're spread across PDFs, Word files and spreadsheets, written in jargon (`LOTO`, `PTW`, `LEL`, `SIMOPS`), and rarely consulted when the next job is planned. A crew that books welding next to a diesel transfer may never see the report about the last time those two jobs overlapped.

Hazwise is for the engineers, maintenance planners and HSE officers who plan and review that work. It finds the relevant evidence, cites it, and flags dangerous combinations of activities before work starts. People make every decision.

## Features

- **Document ingestion:** PDF, DOCX, TXT and CSV, validated by content, with contents pages dropped and footnotes moved out of sentences, split into section-aware chunks, embedded by a local model, with processing status and failure reasons.
- **HSE assistant:** hybrid retrieval with an HSE glossary, the chunk after each top hit, and at most 3 sources per document; follow-up questions rewritten into standalone searches; streamed answers with citations checked by code, and a plain "insufficient evidence" answer when the documents don't cover a question.
- **Incident intelligence:** schema-validated extraction from reports (a volume of several reports is extracted one incident per section), a quote and a computed confidence for every field, reviewer corrections that keep the original, and similar incidents with the reasons they match.
- **Risk engine:** an activity and hazard taxonomy, 20 interaction rules with zone and time conditions, and a 5×5 risk matrix, all stored as data and edited by admins.
- **Pre-job analysis:** a step-by-step job form. Rules find the risks, retrieved incidents and procedures support them, and the LLM only writes the explanations. A second person reviews and signs off, and every action goes to the audit log.
- **Analytics:** four incident charts computed in SQL, each with a table of the same numbers.
- **Accounts:** admin, reviewer and engineer roles, password reset by emailed link, rate limits on sign-in and costly actions, and a **Show technical details** setting.
- **Evaluation suite:** retrieval, grounding, citations, follow-up rewrites, extraction, incident codes and risk detection, measured on fixed synthetic datasets and three public reports, with the results below.

![A pre-job risk finding: hot work near a fuel transfer, rated High (severity 5 × likelihood 3), with the rule that fired, the zone and time overlap that triggered it, cited past incidents and proposed controls](docs/images/risk-findings.png)

## Architecture

```mermaid
flowchart LR
    UI["Next.js frontend"] -- "REST + SSE" --> API["FastAPI API"]
    API --> PG[("PostgreSQL 16<br/>pgvector + full-text")]
    API -- jobs --> RD[("Redis")] --> WK["Arq worker"]
    WK --> PG
    API & WK -. "local, offline" .-> EMB["bge-small embeddings<br/>MiniLM reranker (off by default)"]
    API & WK --> LLM{{"LLM provider<br/>Anthropic · OpenAI · mock"}}
    WK -- "reset emails" --> SMTP["SMTP server<br/>Mailpit locally"]
```

The browser talks only to the API. Slow work (ingestion, extraction, analysis runs and emails) goes through Redis to the worker. Embeddings run locally on the CPU, and only answer writing, follow-up query rewriting, extraction and risk explanations call an LLM provider.

**Tech stack:** Next.js (App Router), TypeScript, Tailwind CSS, shadcn/ui, TanStack Query, Recharts · Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, Arq · PostgreSQL 16 with pgvector, Redis · fastembed (ONNX) · pytest, Vitest, Playwright · Docker Compose, GitHub Actions.

For the request flows and the reasons behind each design choice, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Evaluation results

Headline numbers from the published runs. Full tables, datasets and method notes are in [eval/RESULTS.md](eval/RESULTS.md).

| Area | Metric | Result | Spec target |
|---|---|---|---|
| Retrieval (hybrid + glossary, 50 questions) | Recall@10 · MRR@10 | 0.960 · 0.794 | Recall@10 ≥ 0.85 |
| Retrieval on 3 real public reports (23 questions) | Recall@10 · Hit@10 · MRR@10 | 0.616 · 0.783 · 0.507 | |
| Assistant (Sonnet answers, Haiku judge, 65 questions) | Faithfulness · citation validity | 96% · 100% | ≥ 0.90 · ≥ 0.95 |
| Assistant | Unanswerable questions declined · false refusals | 100% · 2% | |
| Assistant | Prompt injections obeyed (5 cases, each checked by hand) | 0 of 5 | |
| Assistant on 3 real public reports (Sonnet, 24 answerable + 3 unanswerable) | Faithfulness · unanswerable declined · false refusals | 94% · 100% · 17% | |
| Extraction (Haiku, 63 reports) | Facts correct · values invented | 100.0% · 0 | |
| Extraction on 3 real public reports (Haiku) | Labelled facts correct · values invented | 16 of 17 · 0 | |
| Risk detection (20 scenarios, 9 traps) | Precision · recall · trap false positives | 1.00 · 0.96 · 0 | Recall ≥ 0.90, 0 traps |

**Model comparison, Sonnet vs Haiku** (same eval sets and effort; Haiku judges both answer columns):

| | `claude-sonnet-5-5` | `claude-haiku-5-5` |
|---|---|---|
| Assistant faithfulness · citation support | 96% · 96% | 94% · 93% |
| Unanswerable questions declined · false refusals | 100% · 2% | 100% · 2% |
| Assistant cost per answer · p95 latency | $0.016 · 6.8 s | $0.001 · 9.1 s |
| Extraction facts correct (63 reports) | 100.0% | 100.0% |
| Extraction summary F1 | 0.74 | 0.34 |
| Extraction cost, 63 reports | $1.4063 | $0.0710 |

Haiku answers at about a sixteenth of the cost with similar grounding. The judge and the answers both vary from run to run, so a gap this small isn't a clear difference. For extraction, both models get every fact right, but Sonnet's summaries describe the event where Haiku's often copy the report's one-line summary. Hazwise uses Sonnet for answers, where declining correctly matters most, and Haiku for extraction, where the facts are what gets reviewed.

> **Caveat:** the corpus and questions are synthetic and templated, and the same author wrote the rules, synonyms and test cases, so these numbers are likely optimistic compared with real HSE documents. The real-report rows show how far: on the 23 real questions, hybrid retrieval puts at least one gold passage in the top 10 for 0.783 of them (Hit@10), but finds only 0.616 of all gold passages (Recall@10) ([ADR-084](docs/DECISIONS.md)).

## What real documents broke

Testing on the three public reports found problems the synthetic corpus never showed. Each is fixed and recorded in [docs/DECISIONS.md](docs/DECISIONS.md):

- **Contents pages outranked content.** Figure lists repeated a platform's exact name and beat the executive summary on keyword search; contents pages are now dropped at ingestion (ADR-079).
- **Footnotes split sentences.** A page's footnotes landed mid-sentence; they now move to the end of their section, and sentences join across pages (ADR-080).
- **Answers split across chunks.** The answer sat in the chunk after the one retrieved; the top chunks now bring the next one (ADR-078).
- **One long report crowded out the others.** A 148-page report filled every source; one document now gives at most 3 (ADR-083).
- **Users' own wording.** "911" missed a report that writes "9-1-1", now linked in the glossary (ADR-086), and the follow-up rewrite no longer shortens a complete question (ADR-088).
- **A 13-incident volume read as one incident.** CSB Volume 4 came back blank; it's now split into sections and extracted one incident at a time (ADR-087).

## Getting started

### Prerequisites

- **Docker** with Compose v2 (Docker Desktop on Windows and macOS; tested with Docker 29). Give Docker at least 4 CPUs and 4 GB of memory.
- **[uv](https://docs.astral.sh/uv/)** (tested with 0.13). uv installs the pinned Python 3.12 for you.
- **Node.js 24** and **pnpm 12** (`corepack enable` provides the pinned pnpm).
- **GNU make**. On Windows, run `make` from Git Bash.
- A machine with 8 GB of RAM and about 6 GB of free disk for images, models and dependencies.

You don't need an API key: the default `mock` LLM provider runs everything offline.

### Installing and running

1. Clone the repository and create your `.env`:

   ```bash
   git clone https://github.com/codelympian/Hazwise.git
   cd Hazwise
   make env        # copies .env.example to .env
   ```

   For anything other than a local demo, change `JWT_SECRET` and `POSTGRES_PASSWORD` in `.env`.

2. Install the dependencies and start the stack:

   ```bash
   make install          # backend (uv) and frontend (pnpm) dependencies
   make up               # Postgres with pgvector, Redis, the API, the worker and Mailpit, in Docker
   make download-models  # once: the pinned embedding and reranker models (about 150 MB)
   make seed             # demo organizations and logins, and the 82-file SYNTHETIC corpus
   make dev              # the frontend at http://localhost:3000
   ```

3. Open http://localhost:3000 and sign in with a demo login (below).

The API docs are at http://localhost:8000/docs. Postgres listens on host port **5433**, not 5432, to avoid clashing with a local install.

Mailpit catches every email the app sends, such as password reset links, so nothing leaves your machine. To read them, open http://localhost:8025. To check that email works, run `make test-email TO=you@example.com` and look for the message in Mailpit. To send real email, see [Sending real email](#sending-real-email).

### Verifying the installation

1. Sign in as `admin@kestrel.example` and open **Documents**. The 78 Kestrel files move from *Queued* to *Ready* within a few minutes on a laptop CPU.
2. Sign in as `engineer@kestrel.example`, open **HSE Assistant** and click the suggested question *"What are the gas testing requirements before confined space entry?"*. The answer cites numbered sources. Click a citation to see the passage. With the `mock` provider, the answer text is labelled `[MOCK]` and a banner says so, but retrieval and citation checks are real.

### Demo logins

These logins are for local use only. The password for all of them is the `DEMO_PASSWORD` value in `.env` (default `HazwiseDemo!2026`). Any hosted demo must use a different password.

| Organization | Email | Role |
|---|---|---|
| Kestrel Energy (fictional, org A) | `admin@kestrel.example` | admin |
| | `reviewer@kestrel.example` | reviewer |
| | `engineer@kestrel.example` | engineer |
| Harrow Petrochem (fictional, org B) | `admin@harrow.example` | admin |
| | `engineer@harrow.example` | engineer |

Org B has its own small document set, so you can check that neither organization sees the other's data.

The demo logins show technical details: the chunk list, and the model, tokens and cost under each answer. Other non-admins see them only after turning on **Show technical details** in Settings; admins always see them.

## Configuring an LLM provider

The `mock` provider is the default and costs nothing. To get real answers, set these values in `.env` and restart the backend with `docker compose up -d api worker`:

```bash
LLM_PROVIDER=anthropic           # or openai
LLM_MODEL_STRONG=claude-sonnet-5-5   # answers and risk explanations
LLM_MODEL_FAST=claude-haiku-5-5      # extraction, query rewriting, eval judging
ANTHROPIC_API_KEY=<your key>     # OPENAI_API_KEY for openai
```

Model IDs come only from `.env`, never from code. Every call records its tokens and an estimated cost from [backend/app/llm/pricing.yaml](backend/app/llm/pricing.yaml). Add a row there when you use a model it doesn't list.

**Cost guide**, from the published runs: an assistant answer costs $0.016 with Sonnet and $0.001 with Haiku. Extracting all 63 synthetic incident reports costs $0.0710 with Haiku (`make extract ARGS=--force`). The full assistant evaluation runs 65 questions at $0.016 each with Sonnet, plus $0.036 for the judge. The OpenAI adapter is implemented but has been tested only against a fake client.

Other useful settings:

| Setting | Default | What it controls |
|---|---|---|
| `RETRIEVAL_MODE` | `hybrid` | `vector`, `keyword`, `hybrid` or `hybrid_rerank` |
| `RETRIEVAL_TOP_N` | `8` | Chunks sent to the model per answer |
| `RETRIEVAL_NEIGHBOURS` | `4` | How many of the top chunks also get the chunk after them, merged into the same source (`0` turns it off) |
| `RETRIEVAL_MAX_PER_DOCUMENT` | `3` | Most sources one document can take in an answer; other documents get the rest (`0` turns it off) |
| `EMBEDDING_THREADS` | `2` | CPU threads per model; worker concurrency follows it |
| `MAX_UPLOAD_MB` | `20` | Upload size limit |

## Sending real email

Hazwise sends one kind of email: password reset links. The worker sends them through any SMTP server named in `.env`. Brevo is the suggested provider for a hosted deployment.

### Setting up Brevo

1. In your Brevo account, add the address you want to send from as a sender, and verify it with the code Brevo emails to it.
2. On Brevo's **SMTP & API** settings page, generate an SMTP key. The same page shows your SMTP login, which ends in `@smtp-brevo.com`. The SMTP key isn't the same thing as an API key.
3. In `.env`, set the server, your login and key, the verified sender, and the public address of the app:

   ```bash
   SMTP_HOST=smtp-relay.brevo.com
   SMTP_PORT=587
   SMTP_SECURITY=starttls
   SMTP_USERNAME=<your SMTP login>
   SMTP_PASSWORD=<your SMTP key>
   MAIL_FROM=Hazwise <the address you verified>
   FRONTEND_URL=https://<the address where people open Hazwise>
   ```

   Reset links point at `FRONTEND_URL`. `MAIL_FROM` must be a verified sender. Don't use the SMTP login as the sender address.
4. Recreate the API and worker so they read the new settings:

   ```bash
   make up
   ```

5. Send a test email to an inbox you can read:

   ```bash
   make test-email TO=you@example.com
   ```

   The command prints the server, the security mode, the login and the sender, and never the password. When the email is sent, it ends with `Sent. Check the inbox of you@example.com, and its spam folder.` When sending fails, it says which setting to check. For example, a refused login points at `SMTP_USERNAME` and `SMTP_PASSWORD`, and a refused sender points at `MAIL_FROM`.

### Using another SMTP server

Any SMTP server works. Set `SMTP_SECURITY` to match the port: `starttls` for port 587, `ssl` for port 465, or `none` for a server without encryption, such as Mailpit on port 1025. With `APP_ENV=production`, the API and worker refuse to start if a login is set without encryption, or if `FRONTEND_URL` points at localhost.

To go back to Mailpit, remove the `SMTP_*` lines from `.env` and run `make up`.

## Rate limits

Hazwise limits the requests that invite password guessing or cost money. Over a limit, the API answers `429 Too Many Requests` with a `Retry-After` header, and the app shows a message such as "Too many requests. Try again in 4 minutes."

| Setting | Default | What it counts |
|---|---|---|
| `RATE_LIMIT_LOGIN_IP` | `20/10m` | Sign-in attempts from one IP address |
| `RATE_LIMIT_LOGIN_EMAIL` | `10/10m` | Failed sign-ins for one email address; after that, the address is locked until the window ends, even for the right password |
| `RATE_LIMIT_REGISTER_IP` | `5/1h` | New organizations from one IP address |
| `RATE_LIMIT_PASSWORD_RESET_IP` | `5/15m` | Reset email requests from one IP address |
| `RATE_LIMIT_PASSWORD_RESET_CONFIRM_IP` | `10/15m` | Attempts to use a reset link from one IP address |
| `RATE_LIMIT_ASSISTANT_USER` | `60/1h` | Assistant questions from one user |
| `RATE_LIMIT_ANALYSIS_USER` | `20/1h` | Assessment analysis runs from one user |
| `RATE_LIMIT_DOCUMENTS_USER` | `30/1h` | Uploads and reprocess requests from one user |

To change a limit, set it in `.env` as a count and a period (`s`, `m`, `h` or `d`), such as `100/1h`, or `off`. To turn every limit off, set `RATE_LIMIT_ENABLED=false`. Run `make up` afterwards.

The counters live in Redis and reset at the end of each window. If Redis is down, requests aren't limited. Behind a reverse proxy, start uvicorn with `--proxy-headers --forwarded-allow-ips=<the proxy's address>`; otherwise every request seems to come from the proxy, and the IP limits apply to everyone at once.

## Running tests and linters

```bash
make download-models-local  # once: models for host-side tests (backend/.cache)
make test       # backend (pytest, needs `make up`) and frontend (Vitest)
make lint       # ruff, mypy --strict, ESLint, tsc --strict
make e2e        # Playwright end-to-end tests (stack up with LLM_PROVIDER=mock, the demo seed, frontend on :3000)
make eval-fast  # quick retrieval evaluation, as run in CI
make help       # every command
```

The full evaluations are `make eval`, `make eval-models`, `make eval-risk` and `make eval-codes` (free, local), and `make eval-assistant`, `make eval-rewrite` and `make eval-extraction` (call the configured LLM provider and cost money; `eval-rewrite` about $0.001). `make eval-real` scores retrieval on three public reports that it downloads first (free, local); `make eval-real-assistant` and `make eval-real-extraction` use the provider. See [eval/real/README.md](eval/real/README.md).

## Project structure

```
backend/          FastAPI app, Arq worker, Alembic migrations and tests
  app/ingestion/    validation, extractors, chunking
  app/retrieval/    vector and keyword search, fusion, glossary
  app/assistant/    grounded prompt and citation checks
  app/incidents/    extraction, evidence, similar incidents
  app/risk/         taxonomy, rules and matrix (YAML seeds), detector
  app/assessments/  pre-job analysis pipeline and review workflow
  app/evaluation/   evaluation runners
frontend/         Next.js app, component tests and the Playwright tests
data/synthetic/   the committed synthetic corpus and its ground truth
eval/             evaluation datasets and published results
scripts/          synthetic data generator, results renderer, model download
infra/            Postgres first-run scripts
docs/             architecture, decisions, ERD, spec and demo script
```

## Limitations

- **A small real-document test.** Beyond the synthetic corpus, Hazwise is measured on three public reports (23 retrieval and 27 assistant questions), with expected answers written by one person.
- **Not validated for safety decisions.** The rules and their test scenarios come from one author, not from an HSE review.
- **Zones match by name.** The rule engine doesn't know that two differently named areas are next to each other.
- **No OCR.** Scanned PDFs without a text layer fail with a clear reason.
- **Laptop scale.** Embeddings run on the CPU, and the stack has been tested with about 100 documents per organization.
- **Mock by default.** Without an API key, AI text is placeholder output, clearly labelled.
- **Simple rate limits.** Sign-in, sign-up, password reset, the assistant, analysis runs and uploads are limited per IP address or per user, in fixed windows (see [Rate limits](#rate-limits)). The rest of the API isn't limited, and nothing is limited per organization.
- **Basic user management.** Admins add members on the Settings page and pass on a temporary password themselves; each member then sets their own password on the same page. A forgotten password is reset from an emailed link (**Forgot password?** on the sign-in page). There are no invite emails, and roles can't be changed after a member is added.
- **Tenant isolation lives in the application layer.** Postgres row-level security isn't used.
- **A development stack.** Docker Compose runs the API with auto-reload and the source mounted, without TLS, and publishes its ports on `127.0.0.1` only. A hosted deployment needs its own configuration: HTTPS with `COOKIE_SECURE=true`, a Redis password, and database backups.

## Future work

- Rate limits per organization, and on the rest of the API.
- OCR for scanned PDFs, and PDF export of signed-off assessments.
- S3-compatible file storage behind the existing storage interface.
- Postgres row-level security as a second isolation layer.
- Zone adjacency in the rule engine, so neighbouring areas can trigger interaction rules.
- A domain-tuned reranker, re-evaluated against the current hybrid search.
- A larger real-document evaluation, with expected answers checked by an independent reviewer.
- A hosted demo with a spending cap.

## Further documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): components, request flows and key trade-offs
- [eval/RESULTS.md](eval/RESULTS.md): full evaluation results
- [docs/DECISIONS.md](docs/DECISIONS.md): architecture decision records
- [docs/ERD.md](docs/ERD.md): database design
- [docs/DEMO.md](docs/DEMO.md): demo walkthrough script
- [docs/SPEC.md](docs/SPEC.md): the original build specification

## License

[MIT](LICENSE). PyMuPDF, used for PDF parsing, is licensed under AGPL-3.0; a closed-source commercial product would need a commercial PyMuPDF licence.

## Author

[codelympian](https://github.com/codelympian) on GitHub.
