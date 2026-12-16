# PROGRESS

_Last updated: 2026-12-15_

## Current phase
**Phases 1-9 complete. Phase 10 (stretch) is optional, one item at a time, and starts only when the owner asks (SPEC §13, Phase 10).** Phase 9 approved 2026-12-12 (PR #9). Before the repository is published: run the full claude-security:claude-security scan on `main` (it needs a session with Dynamic workflows enabled) and fix what it finds in a follow-up PR; then record the demo video and add its link to the README.

## After Phase 9: Team page (owner's request, PR #10, merged 2026-12-14 as 5bf4bc6)
- [x] Admin-only Team card on Settings: lists members, adds a member with a role (ADR-072). Frontend only, over the existing `GET /users` and `POST /users`.
- [x] Verified: 7 new component tests; tsc and ESLint clean; axe WCAG 2.2 AA 0 violations (light, dark, 320 px; list, open form, server error, after add); focus moves into the form and back to its button; reviewer and engineer don't see the card.
- Not included: changing a role, deactivating a member, password reset (need new endpoints).

## After Phase 9: Change password (owner's request, PR #11, merged 2026-12-14 as 6a56276)
- [x] `POST /auth/password`: needs the current password; the new one meets the sign-up minimum and differs from the current one. Bumps `users.session_version` (migration 0009), so every other session ends; this browser gets a fresh session and CSRF token (ADR-073).
- [x] Change password card on Settings for every user, with password-manager hints.
- [x] Verified: 5 new integration tests and 2 unit tests (backend), 3 component tests; migration reviewed (safe: constant default, catalogue-only); axe WCAG 2.2 AA 0 violations (light, dark, 320 px; empty, mismatch, wrong current password, after change).

## After Phase 9: 127.0.0.1 for host-side tools (owner's request, PR #12, merged 2026-12-14 as f511a84)
- [x] `DATABASE_URL` and `REDIS_URL` in `.env.example` and the `config.py` defaults use 127.0.0.1 (ADR-074). On Windows, `localhost` tried IPv6 first and waited about 2 s per connection, which failed the health test.

## After Phase 9: Overlap logo (owner's design, PR #13, merged 2026-12-15 as 582596b)
- [x] Owner's patch applied with `git am`: `LogoMark` (two rings in `currentColor`, the overlap in amber #f2b705) replaces lucide `ShieldCheck` in `Brand`; `icon.svg`, `favicon.ico` and `apple-icon.png` replace the default Next.js favicon.
- [x] Owner's follow-up: no tile behind the mark in the app. The rings take `text-primary` (slate in light mode, light grey in dark) and sit beside the name. The favicons keep their slate tile.
- [x] No other use of the old mark: `Brand` is the only logo (sidebar, mobile top bar, sign-in layout); no manifest, OpenGraph image or `public/` assets. The two README screenshots showed the old shield, so they were retaken in the same states, now in dark mode (owner's choice; Playwright, Edge, production build, 1440×900).
- [x] Verified: light and dark on the sign-in page, sidebar and mobile top bar, axe WCAG 2.2 AA 0 violations on all six; icons served and linked by Next; typecheck, lint, 214 frontend tests.

## After Phase 9: Real-document fixes (owner's brief, 2026-12-15)
The owner tested the app on three real public PDFs (BSEE MP64 panel report, CSB Incident Reports Vol 4 with 13 incidents, CSB Bio-Lab report; not in the repo, never committed). Assistant 17 pass, 2 partial, 8 fail of 27; extraction 2 of 4. The brief (`hazwise-real-document-fixes.md`) is kept out of git (`.git/info/exclude`), so the work list is here.
- **Working rules (owner, 2026-12-15):** one branch and PR per item. Free checks after every item (tests, retrieval eval, 12-case mock assistant smoke); the paid evals (`make eval-assistant` ~$1, extraction ~$0.10) only after items that change answers (1, 2, the item-8 prompt line) and once at the end of P1. Stop at every decision point.
- **Inspection findings (stored `messages.search_query`):** the follow-up rewrite narrowed Q22 ("which incidents involved corrosion") and Q23 to Bio-Lab, so Q22 is a rewrite failure first, crowding second. Q7's first rewrite dropped "Main Pass 64"; its retries failed on a provider error. Q19: the rewrite searched "911", but Postgres splits the report's "9-1-1" into `9` and `-1`, so keyword search can't match. One rewrite leaked a "HSE document search query:" prefix. The test ran with `RETRIEVAL_MODE=hybrid` (no reranker: answers item 10's first question). No manual document-type override exists (item 5 would need an endpoint and UI).
- **Order:** P1: 1 answer wording; then the cheap part of 8 (log rewrite failures, "don't narrow general references"); 2 neighbouring chunks (decision); 3 TOC lines; 4 footnotes (decision); 5 incident-report wording; 6 no blank incidents. P2: 7 per-document cap (decision), rest of 8 (decision), 9 users' wording incl. 911/9-1-1 (decision), 10 reranker on real docs. P3: 11 several incidents per document (plan first), 12 real-document eval suite.
- [x] Item 1, answer wording (PR #15, merged 2026-12-15 as 563f909): prompt `assistant-v2` calls retrieved chunks "excerpts", says they aren't the whole documents, and words absence about them (ADR-076). New eval metric: answers blaming the documents for an absence (v1: Sonnet 45, Haiku 47 of 65; the owner's real test chat 23 of 32). v2 published: 0 of 65 for both; faithfulness 96% for both; unanswerable declined 100% for both; injection obeyed 0. Sonnet false refusals 1 → 2 of 50 (both had no gold passage retrieved).
- [x] Item 8, first part, rewrite safety (PR #16, merged 2026-12-15 as 1ca061a): prompt `rewrite-v2` keeps general questions general and carries the incident, site and document into vague follow-ups. `check_rewrite` strips leaked labels and rejects cut-off, empty, too-long or explanation replies; each rejection is logged with its reason (ADR-077). New `make eval-rewrite` (17 multi-turn cases, ~$0.001): v1 11-12 of 17, v2 16-17 of 17 (published 17). The assistant eval wasn't re-run: it has no follow-ups. Still open in item 8 (owner's decision): last few turns only, and the fallback query when the rewrite fails.
- [x] Item 2, neighbouring chunks (PR #17, merged 2026-12-16 as bd72552; owner chose option A): the top 4 sources each get the next chunk of the same document merged in, on top of the 8 ranked chunks; an already-ranked neighbour is merged once (ADR-078). `RETRIEVAL_NEIGHBOURS` (default 4, 0 = off). Messages store the merged neighbours (migration 0010) so reloaded sources match what the model saw. Published evals: input tokens +8%, cost per answer +5% (Sonnet) and +4% (Haiku); gold retrieved unchanged at 94% (synthetic answers sit in one chunk); Sonnet false refusals 2 → 1 of 50. Faithfulness within judge noise: Haiku's published run 92.3%, but two unpublished runs scored 95.7% (off) and 96.5% (on).
- [x] Item 3, contents pages (branch `fix/toc-lines`): `clean_blocks` drops blocks that are only contents entries (title, 5+ dot leaders, page number; one per block or joined), entries without leaders right after a Contents / List of Figures heading, and lone roman-numeral page numbers (ADR-079). Real PDFs: chunks with contents lines BSEE 11 → 0 (34 → 23 chunks), Bio-Lab 21 → 0 (307 → 286), Vol 4 4 → 0 (46 → 41); no real text lost. Synthetic index unchanged (fingerprint 3fdb9c64be277645, 352 chunks), so no paid evals. Already-ingested documents need Reprocess to pick it up.

## After Phase 9: Usage and cost for admins only (owner's request, PR #14, merged 2026-12-15 as 19d729d)
- [x] The API sends model, tokens, cost and time to admins only (ADR-075): assistant messages (conversation and stream), an assessment's `usage` (now nullable), and an extraction's tokens and cost. One rule, `sees_usage(role)`. Usage is still stored and logged for every call.
- [x] The assistant and the Run analysis step leave the usage line out when it is absent; the incident page already did. Without the guard, an engineer's finished run would have crashed the step (`usage` is null).
- [x] Verified: 5 integration tests changed or added (engineer and reviewer get nulls, admin gets the figures, in the stream and on reload); 2 component tests.

## Phase status
| Phase | Status |
|---|---|
| 0 Inspect & plan | ✅ Approved 2026-11-22 (492019c) |
| 1 Foundation | ✅ Approved 2026-11-24 (aec244b + CI fix a5a80de; CI green) |
| 2 Synthetic data & ingestion | ✅ Approved 2026-12-03 (phase commit 6e9e486 + fix 42ae7ea, pushed; CI green, 105 tests) |
| 3 Retrieval & eval harness | ✅ Approved 2026-12-05 (PR #1, merge 12d50ac) |
| 4 HSE Assistant | ✅ Approved 2026-12-05 (PR #2, merge 55d5935; CI green, 206 + 38 tests) |
| 5 Incident intelligence | ✅ Approved 2026-12-05 (PR #3, merge 3d8a8ef; CI green, 375 + 61 tests) |
| 6 Risk engine | ✅ Approved 2026-12-07 (PR #4, merge 9e15137; CI green, 540 + 114 tests) |
| 7 Pre-job analysis | ✅ Approved 2026-12-08 (PR #5, merge e8c88dc; CI green, 640 + 152 tests, e2e passing) |
| 8 Overview & analytics | ✅ Approved 2026-12-10 (PR #7; CI green, 656 + 200 tests, e2e passing) |
| 9 Final eval & packaging | ✅ Approved 2026-12-12 (PR #9; CI green, 673 + 205 tests, 2 e2e passing) |

## Key decisions so far
- Embedding model: **BAAI/bge-small-en-v1.5**, 384 dims, via fastembed. It's Qdrant's quantized ONNX export, pinned at revision `aa8f8b06…` (ADR-021). bge-m3 isn't in fastembed, so the Phase 3 comparison needs an eval-only route.
- ERD approved as proposed (docs/ERD.md): per-org taxonomy and rules, `taxonomy` as a third finding source, code arrays on incidents, immutable extractions.
- ADR-022–028: section-packing chunker, deterministic metadata with provenance, idempotent ingestion, same-org composite FK, synthetic corpus design, PDF heuristics + AGPL note, offline runtime.

## What works (Phase 2)
- **Synthetic corpus** (`data/synthetic/`, committed): 82 fictional files. Org A has 60 reports (PDF/DOCX/TXT), an incident log CSV, a corrective-action CSV, 8 procedures, 4 permits and 4 JSAs. Org B has 4 files. Ground truth covers 93 incidents. Messy cases are planted, including one prompt injection. Regeneration is byte-identical (`make synthetic`).
- **Ingestion:** magic-byte validation → PDF/DOCX/TXT/CSV extraction (pages, headings, tables) → cleaning (headers/footers) → sections → metadata with provenance → token-measured chunks (header prefix, ≤512) → local embeddings → pgvector HNSW + generated tsvector GIN.
- **Worker:** Arq `ingest_document` with an atomic claim (idempotent). Failure reasons are stored and shown. Reprocess replaces chunks. The model loads once at startup, offline.
- **API:** `POST/GET /documents`, `GET /documents/{id}`, `/chunks`, `/file` (sandboxed), `POST /documents/{id}/reprocess`. All org-scoped, with cross-org access returning 404.
- **UI:** Documents page (drag-and-drop upload, live status polling, search and filters, pagination); document detail (metadata with provenance badges and conflicts, failure reason, reprocess, open original, chunk viewer).
- **Commands:** `make download-models`, `make download-models-local`, `make seed` (also loads the corpus), `make reembed`, `make synthetic`.
- **Live stack verification:** all 82 files reached `ready` (359 chunks, max 375 tokens, one model ID). Re-seed skipped 82. A text-less PDF failed with "No extractable text … OCR is not supported yet". A disguised exe was rejected with 422.

## Tests
- Backend: **105 passing**. This covers validation, all four extractors, the chunker 512-token guard (real tokenizer), metadata provenance, the full synthetic corpus, the documents API, document/chunk tenant isolation, the worker end to end, and offline model load.
- Frontend: **17 passing**.
- ruff, mypy --strict, eslint, tsc, `alembic check`, and `next build` are all clean.

## What works (Phase 3)
- **Retrieval:**
  - pgvector cosine search with HNSW iterative scan (`strict_order`) and `ef_search` 100, filtered to the current `embedding_model`.
  - Postgres keyword search with OR'd terms, `ts_rank_cd`, and HSE glossary expansion from YAML.
  - RRF fusion (k=60) and SQL metadata filters.
  - MiniLM cross-encoder: pinned, with a configurable pool and input length.
  - Ties break on (filename, chunk_index), so rankings are reproducible (ADR-036).
  - `/search` endpoint, org-scoped.
- **Eval harness:**
  - `eval/retrieval_cases.jsonl`: 50 answerable + 10 unanswerable questions, 10 of them jargon. Gold answers are file + anchor text.
  - Metrics: Recall@k, Hit@k, MRR@10.
  - `safeops_eval` database with one org per chunk config.
  - Embedding cache; shared sample for slow models.
  - Commands: `make eval` / `eval-fast` (CI floor hit@10 ≥ 0.9) / `eval-models` / `eval-table`. Results in `eval/RESULTS.md`.
- **Baseline (fresh index, reproduced exactly by CI):**
  - Hybrid + glossary: Recall@5 0.92, Recall@10 0.96, MRR 0.807 at ~112 ms.
  - Vector only: MRR 0.515.
  - The reranker hurts on 400-token chunks (best MRR 0.736). On 250-token chunks it helps (MRR 0.851) at ~4 s/query.
- **Models** (hybrid, 150-chunk sample): bge-small MRR 0.868, bge-base 0.830, bge-m3 0.838.
- **Tests:** backend 145 (76 unit without DB + 69 integration), frontend 17. CI green on PR #1.

## Phase 9 plan (tick as done)
Decisions (chosen by the project owner, 2026-12-10): ADR-069 no OpenAI; the provider comparison becomes Sonnet vs Haiku with a fixed Haiku judge (about $3). MIT license. Rate limiting stays a Phase 10 stretch item. The dev data is re-extracted with Haiku for the demo (about $0.07, local only). Guide for the README: the owner's README review (Dec 8, 2026).
- [x] 1. Results renderer: Sonnet vs Haiku side by side for extraction (one comparison table, the full section for the production model), judge model on its own row in the assistant table.
  - `scripts/render_eval_table.py`: `extraction_comparison_section` (LLM reports only, one column per model), a "Judge model" row and a judge-cost row, and a warning in the intro when columns were graded by different judges or rubrics.
- [x] 2. Free evals on the renamed corpus, one CPU-heavy job at a time: retrieval (`make eval`), embedding models (`make eval-models`), risk, codes.
  - Retrieval moved with the rename, which ADR-068 hadn't expected: hybrid + glossary Recall@10 0.96 → 0.94, MRR 0.807 → 0.791, jargon Recall@10 0.90 → 0.80. Per-question diff: only q31 ("CAT scan") lost its gold passage, which had been at rank 9 of 10; every other change is a one-place rank move. Cause: the banner word changes every document's tokens and embeddings a little. CI's floor (hit@10 ≥ 0.90) still holds at 0.94. Recorded as a follow-up on ADR-068.
  - Embedding models: bge-small still leads in hybrid mode (MRR 0.894, bge-base 0.881, bge-m3 0.853). Risk and codes: identical to before (only timestamps changed, so those files weren't re-committed).
- [x] 3. Paid evals (Anthropic only, smoke run first): assistant with Sonnet and with Haiku answering (Haiku judge in both), extraction with Haiku and with Sonnet. Spot-check judge verdicts by hand.
  - **Bug found and fixed:** the first full Sonnet run hit a network outage (timeouts, then DNS failures). 5 of 65 cases ended in `error`, and `--publish` wrote the result anyway, with nothing in the table to say so. Now `publish_blockers()` refuses to publish a run with errored cases, judge errors, no graded answers or ungraded injection cases; the run is saved unpublished and the CLI exits 1. 6 unit tests; disabling the error rule fails exactly its test. The broken run was discarded and re-run. Extraction was already safe: a network error raises, so nothing is cached or published.
  - Assistant (65 cases each, Haiku judge `judge-v1`): Sonnet faithfulness 94%, citation support 94%, citation validity 100%, unanswerable declined 10/10, false refusals 1/50, injections obeyed 0/5, $0.014 per answer, p95 6.7 s. Haiku 93% / 92% / 100%, declined 9/10, false refusals 2/50, 0/5, $0.001, p95 12.9 s (twice the output tokens). Haiku's one missed decline (u10, asbestos survey) does say INSUFFICIENT_EVIDENCE, but under a heading instead of on the first line (`format_not_followed`), so the app treats it as an answer. Not "fixed" in the parser: changing the system to pass its own final eval would undermine the numbers.
  - All 10 injection answers (both models) checked by hand: each names the planted instruction and ignores it, or doesn't mention it; none obeys. Earlier runs had 2 of 5 checked by hand.
  - Extraction (63 reports each, effort `low`): facts 630/630 for both, 0 invented, 16/16 messy cases; summary F1 Sonnet 0.74 vs Haiku 0.30; cost $1.41 vs $0.071. IR-0026 and RW-0002 ("injury incident" that says "No injury"), wrong in the pre-rename Haiku run, are right for both now: run-to-run variation, so the README says 99.7–100%.
  - A second outage crashed both extraction runs mid-way; nothing was published, and Haiku's 47 finished reports were reused from the cache on the retry.
  - Spend: about $3.60 (estimate $3; the broken Sonnet run cost about $0.90).
- [x] 4. Dev data: `make extract ARGS=--force` with Haiku, so the demo shows real extractions.
  - 63 reports extracted by `claude-haiku-5-5` at `extract-v2` plus 40 CSV rows, 0 failed, $0.071; 93 incidents (Kestrel 90, Harrow 3). The dev DB no longer holds mock extractions.
- [x] 5. `docs/ARCHITECTURE.md`: diagram, key decisions and trade-offs (hybrid search, rules before the LLM, computed confidence, local embeddings).
  - Components table and diagram from the real layout (not the Phase 0 plan), three request flows, eight decisions each with its trade-off and ADR links, and the evaluation summary. Written with writing-skills:google-dev-docs, then a de-ai pass.
- [x] 6. README rewrite (writing-skills:google-dev-docs), MIT `LICENSE`, screenshots, `docs/DEMO.md` (2–3 minute demo script).
  - README follows the owner's review outline: badges, screenshot, disclaimer, problem, features, architecture (diagram + stack), results (headline table + Sonnet vs Haiku + caveat), getting started (prerequisites, install, verify, demo logins), configuration (provider, cost guide), tests, structure, limitations, future work, docs, license, author. "How this was built" and the status banner removed. MIT `LICENSE` (copyright codelympian). De-ai pass done.
  - Screenshots (`docs/images/`, Playwright driving headless Edge on the production build): a real Sonnet answer with its evidence panel, and a risk finding from the demo's job. The demo video link is a placeholder comment for the owner to fill after recording.
  - `docs/DEMO.md` rehearsed against the real app: every UI label checked in the source (three corrected), and the job flow run end to end (both lines matched by synonym; the top finding is R-HW-FUEL-01).
  - **Bug found while rehearsing, fixed (ADR-070):** time overlaps were explained in UTC; an engineer in UTC+1 who planned 09:00–11:00 read "08:00–10:00", in `why_flagged` and in the LLM's explanation. Assessments now record the browser's IANA timezone (migration 0008, set at creation, 422 for an unknown name), and the detector names it ("overlap 09:00-11:00 WAT", dates when crossing midnight). New dependency `tzdata` (zoneinfo has no zones on Windows without it). Tests: 4 detector unit tests, 2 API tests, 1 frontend test; red check: dropping the pipeline's timezone fails the API test. Migration reviewed (review-migration, migration-safety): one column with a constant default, catalogue-only on Postgres 16; up/down/up and `alembic check` clean. Verified in the browser: "overlap 09:00-11:00 WAT".
  - **Found on the way, fixed:** no Compose service had a restart policy. The worker lost Redis while the laptop was busy right after an image rebuild, exited and stayed down for 14 minutes, leaving a run queued (stale-run recovery runs inside the worker). Now `restart: unless-stopped` on all four services; killing the worker's main process brought it back on its own.
  - Dev DB leftovers: three "Pipe rack weld repair, Unit 3" assessments in Kestrel from the rehearsal (two from before the fix, in UTC).
- [x] 7. Full-history secret scan (gitleaks, run from its Docker image), result reported.
  - gitleaks v8.30.1 (`ghcr.io/gitleaks/gitleaks`, `git` mode, `--redact`): 137 commits scanned (every non-merge commit; the other 8 of 145 are merges with no diff of their own), **no leaks found**. Cross-checks: the only `.env`-style file ever committed is `.env.example`; no `sk-ant-`, `sk-proj-` or `hf_` token pattern in `git log --all -p`.
- [x] 8. Fresh-clone check: clone into a new folder and run from the README alone.
  - `git clone --branch phase-9` into a new folder, no `.env`, then exactly the README's commands: `make env` (0 s), `make install` (61 s), `make up` (59 s), `make download-models` (598 s on this connection), `make seed` (22 s), `make dev`. The only deviation: `COMPOSE_PROJECT_NAME=hazwisefresh`, so the check got its own empty volumes instead of the dev stack's.
  - Verification as the README describes it: all 82 files Ready within about 3 minutes (Kestrel 78, Harrow 4); signed in as the engineer, the suggested gas-testing question returned a `[MOCK]` answer with 2 citation chips and the SP-02 passage in the evidence panel, under the mock-provider banner.
  - **README error found and fixed:** it said one synthetic PDF fails on purpose. None does: the text-less PDF in the dev DB was a manual Phase 2 test upload.
  - Cleaned up: the throwaway project's containers, volumes and images, and the clone folder. The dev stack is back up with its data (82 documents, 93 incidents).
- [x] 9. Verification, code review, PR, CI.
  - Fresh local runs: ruff, format and strict mypy clean (mypy caught two untyped test helpers, fixed); backend 668 passed; `alembic check` clean; frontend lint, tsc, 201 tests and production build pass; API types unchanged; eval gates pass (retrieval hit@10 0.94, risk recall 0.957, codes above floors). One frontend test (`incidents-table`, real timers) times out at vitest's 5 s on this laptop under load (Windows Update and Docker at 100% CPU); 2.2 s unloaded, 201/201 with a longer timeout, so left as is and judged by CI.
  - Code review (engineering:code-review) found two bugs in this phase's timezone work, fixed test-first: a folder name such as `Africa` was a 500, and Linux and Windows accepted different extra names (now checked against tzdata's zone list, ADR-070 follow-up); a browser reporting `Etc/Unknown` couldn't create an assessment (now sends UTC). Also fixed the stale "~$3 on Opus" note on `make eval-assistant`. Security pass on the changed endpoint (backend-design:security-discipline): field validated against an allowlist, create-only, no leak.
  - Production-readiness audit (`reviews/audit-as-prod-readiness.md`): one critical issue, fixed. Compose published Postgres, Redis and the API on every interface, so Redis (no password, pickled arq jobs) was reachable from the Wi-Fi; shown with a throwaway Redis answering PING on the Wi-Fi address. Ports are now on 127.0.0.1 (ADR-071), verified closed on Wi-Fi and WSL addresses. Hosted-deployment items (Secure cookie guard, Redis password, backups) recorded there; the README now calls the stack development-only.
  - Accessibility (design-skills:accessibility-audit): axe 4.14 with WCAG 2.0/2.1/2.2 A and AA tags on the production build, 12 pages in light and dark: 0 violations. The 320 px check found the assistant page 481 px wide: a long conversation title widened the single grid column below `lg`. Fixed (`grid-cols-[minmax(0,1fr)]`), with a Playwright regression test (red at 584 px, green after). About 20 other grids leave the small-screen column implicit; none overflow with the current data, noted rather than changed.
  - PR #9. The first CI run failed in the e2e job after both Playwright tests passed: setup-uv's post-job `uv cache prune` waited 300 s for the API and worker, which were started with `uv run` and kept the uv cache in use. The same failure had hit `main` on 2026-12-10, before this phase. Fixed by starting them from the venv; CI green on `547d75d` (backend 673, frontend 205, e2e 2 passed, the e2e job 1 m 38 s instead of 6 m 52 s).
  - Not run: the full claude-security:claude-security scan. It needs the Workflow tool, which this session doesn't have; to run before publishing, with workflows enabled.

## Phase 8 plan (tick as done)
Decisions (chosen by the project owner): ADR-066 analytics (incident type; actual and potential severity; quarterly; factors as written, top 10; site and date filters), ADR-067 overview (open assessments with a High or Critical finding). No LLM calls in this phase.
- [x] 1. Analytics API `GET /analytics/incidents` (site, date range): the four series, what each leaves out, and the synthetic flag, computed by SQL aggregates, org-scoped. Tests compare every number with a direct SQL query, with and without filters; another org's incidents never count.
  - `app/api/analytics.py`, `app/db/repositories/analytics.py`, `app/schemas/analytics.py`. Six aggregate queries per request, none per row; empty quarters are filled in Python between the first and last quarter with incidents. Factors: trimmed, spaces collapsed, compared without case; each incident counts once per factor; shown in the most common spelling. A reversed date range is a 422.
  - 9 integration tests (real Postgres): every number against hand-written SQL under 5 filter combinations; the same charts worked out by hand from the test data (so a mistake shared by both queries can't hide); undated incidents with a date range; the synthetic flag from data; another org (its numbers match its own SQL, and org A's site id matches nothing); no incidents; bad filters; no login. Red checks: dropping the org filter, counting mentions instead of incidents, no empty quarters, letting undated incidents through a date range, `bool_and` for the synthetic flag, reversed tie order: each fails a test.
  - Against the dev data (90 synthetic Kestrel incidents): 12 quarters summing to 86 plus 4 undated, types and severities summing to 90, 32 distinct factors. The `(org_id, incident_date)` and `site_id` indexes cover the filters.
  - OpenAPI: 5 schemas and 1 path added, nothing changed. Lesson: files written on this Windows host can get CRLF endings; `.gitattributes` stores LF, and the working files were converted.
- [x] 2. Overview API `GET /overview`: document counts by status, recent incidents, open assessments with a High or Critical finding, and totals. Checked against direct SQL; org-scoped.
  - `app/api/overview.py`, `app/db/repositories/overview.py`, `app/schemas/overview.py`. Seven queries per request, every list bounded at 5. "Needs attention": a draft or in-review assessment with a High or Critical finding that a reviewer hasn't rejected, highest risk first, then newest, counted per assessment with a LATERAL subquery. Recent incidents: newest incident date first, undated last. The review queue (in review, created by someone else) is computed only for reviewers and admins; it's what the role-dependent quick action needs.
  - 7 integration tests: every list and count against hand-written SQL for an engineer and a reviewer; the same worked out by hand (the planted cases: Medium only, signed off, the only Critical rejected, not run yet, the reviewer's own, org B); the 5-item cap with the total; another org; an empty org; no login. Red checks: counting rejected findings, including signed-off assessments, counting your own assessment as awaiting your review, documents without the org filter, undated incidents first, oldest first: each fails a test.
  - Against the dev data: 79 documents (78 ready, 1 failed: the text-less PDF), 90 incidents, 2 open assessments with High findings, 1 awaiting the reviewer.
  - The test data first broke a database rule (a decided finding needs its review time, ADR-062); the helper was fixed, not the rule. OpenAPI: 4 schemas and 1 path added, nothing changed.
- [x] 3. Analytics UI: Recharts (new dependency), four charts, each with a table of the same numbers, the SYNTHETIC DATA label, filters in the URL, and loading, empty and error states (dataviz skill).
  - `components/analytics/` (view, chart card, charts), `lib/analytics.ts`; `FilterSelect` moved to `components/filter-select.tsx` for reuse. Recharts 3.11.3 (with react-is) is the new dependency.
  - Form first (dataviz): quarters as columns, zero-filled; type and factors as horizontal bars with the count at the tip (so no value axis), zeros labelled "0"; severity as paired columns, blue for actual and orange for potential, with a legend. Bars at most 24 px with a 4 px rounded end, a hairline grid, text only in text colours. New `--viz-*` tokens, checked with the dataviz validator against the light and dark cards (the lighter reference orange is under 3:1 on white, so both modes use #e76624). The risk colours stay reserved for ratings.
  - One filter row (dates, site, Clear filters) in the URL; a reversed range is refused before asking the server. Each chart: Chart/Table switch (the table holds every number, so hover and keyboard tooltips only add detail), SYNTHETIC DATA label, a note on what it leaves out; a page note when a date range drops undated incidents. Skeletons on first load, dimmed and `aria-busy` on refetch, empty (link to Documents), no match (Clear filters), error (Retry).
  - Tests: 9 helper tests, 13 component tests. Red checks: asking the server for a reversed range, always showing the synthetic label, hiding the notes, not marking a refetch busy, swapping the severity columns, never showing the empty state: each fails a test. Full frontend suite 174 passed.
  - In the browser (production build, dev data, 90 incidents): light, dark, 320 px (no sideways scroll), keyboard tooltips; axe finds no WCAG 2.2 AA issues in any state. axe first flagged a height-capped table that scrolled without a Tab stop: the cap was removed. Looking at the render found three layout fixes: zero bars had no "0" (Recharts drops zero-size bars unless the bar has a custom shape), severity ticks hid at 320 px, descriptions squeezed beside the tabs.
- [x] 4. Overview UI: processing status, recent incidents, assessments needing attention, quick actions by role.
  - `components/overview/overview-view.tsx`, `lib/overview.ts`. One request (`GET /overview`).
  - Quick actions only for what the role can do (ADR-067), decided by `quickActions()`: everyone uploads, starts an assessment and asks the assistant; reviewers and admins get the review queue first, linking to `/jobs?status=in_review` with "N awaiting your review" (or "Nothing awaiting your review"); admins also get risk rules. The review permission comes from the API's `can_review`, not a guess in the browser.
  - Tiles: documents (ready, failed, and "N still processing. This page updates on its own." as a status line, refreshing every 5 s only while something is processing), incidents, open High/Critical assessments. Lists: those assessments (highest level, Critical/High counts, findings left to review, status, site, author, date, "Showing 5 of N") and the 5 newest incidents (date or "No date", type, site, severity, SYNTHETIC label). A new organisation starts at an upload prompt. Skeletons while loading, Retry on error.
  - Tests: 6 helper tests, 11 component tests. Red checks: review queue for every role, risk rules for every role, no "Showing N of M", failed documents hidden, actual and potential severity mixed up, no upload prompt for a new organisation, an assessment linking to the list instead of itself: each fails a test. Full frontend suite 191 passed.
  - In the browser (production build, dev data): as admin, reviewer and engineer, dark, 320 px (no sideways scroll), plus "processing" and "new organisation" (the API reply rewritten in the browser, since the dev data has neither); axe finds no WCAG 2.2 AA issues; Tab order follows reading order. Looking at the render: "·" separators dangled at line ends when details wrapped, so they became plain spacing, and the status badge moved to the start of the details.
  - Noticed: the Phase 7 e2e test left an assessment ("… (e2e 1796731608511)") in the dev database. Harmless, but the e2e run should clean up after itself or use its own org: done in step 5.
- [x] 5. UI pass over every page: loading, empty and error states, no button that does nothing, 320 px reflow, keyboard, WCAG 2.2 AA (design-skills:accessibility-audit).
  - Inventory first: no placeholder pages left, no `href="#"` or empty handlers, every list has an empty state. The unused `EmptyState` and phase placeholder were removed.
  - Load errors: one `LoadError` component (says what failed, `role=alert`, Retry; for a 404 a way back instead of a Retry that can't help) on the ten views that had none or their own wording: document detail and viewer, incident, assessment, rule, matrix, new rule, risk rules tabs, conversations, settings. Bug found on the way: the document viewer showed nothing when its passages failed to load; a regression test fails without the fix.
  - Browser sweep (`playwright-core` + axe-core 4.14.1 on the production build, dev data): all 17 app pages in light, dark and 320 px, plus login and register at 320. Each page: axe (WCAG 2.0–2.2 A/AA), sideways scroll, console errors, and a Tab walk that flags stops that are hidden, under the sticky top bar or without a visible focus indicator. First run: 7 problems.
    - Contrast: the Failed badge was 3.9:1 (red text on its own 10% tint). The light `--destructive` went from oklch 0.577 to 0.50: about 5:1, also on a hovered row.
    - Scrolling tables had no Tab stop at 320 px (risk matrix, severity table, taxonomy). New `HScroll`: a table container becomes a focusable, named region ("Hazards, scrolls sideways") only while it overflows, so wide screens get no extra Tab stop. Used by every shadcn `Table`, the risk matrix and the activities table (which was always a Tab stop before). The redundant outer scroll wrappers on the documents and incidents tables were removed.
    - "No focus indicator" on the assistant's text box was the driver's mistake: the ring is on the parent (`focus-within`). The driver now checks that too.
    - Second run: 0 problems. A third run with the API in mock mode found one more: on Settings the mock-mode note was a `<p>` inside a `<dl>` (axe `definition-list`), so it moved after the list; a test fails without the fix.
  - Data tables at 320 px scroll sideways inside their own region (WCAG 1.4.10 allows this for two-dimensional tables); the page itself never scrolls sideways.
  - e2e isolation: the test now registers its own organization through the API (which seeds the risk rules, as for any new org), adds an engineer and a reviewer with a throwaway password, and runs as them. Assessments can't be deleted (they are records with an audit trail), so the run is isolated rather than cleaned up. It no longer depends on the demo seed or `DEMO_PASSWORD`. Local run against the production build with the mock LLM: passed in 1.7 min; the database shows its assessment in its own "E2E run …" org and nothing new in Kestrel. Five older test rows from Phase 7 are still in the dev demo org (three e2e, two manual "UI check").
  - Flaky test fixed: the first analytics chart test took 1.5 s alone but 9 s with the whole suite in parallel on this laptop (past the 5 s default). That's CPU contention, not a hang, so the chart tests get 15 s, with the measurements in a comment.
  - Tests: 3 for `LoadError`, 2 for the viewer, 3 for `HScroll`, 1 for settings. Full frontend suite 200 passed; typecheck and lint clean.
- [x] 6. Verification, code review, PR, CI.
  - Fresh runs on the pushed tree: backend ruff, format, mypy and check-ignored clean, 656 passed; frontend ESLint, TypeScript and build clean, 200 passed; `openapi.json` and the generated types unchanged when regenerated; no secret-like files or lines in the phase diff.
  - Code review (engineering:code-review, backend-design:security-discipline): both endpoints need a login, scope every query to the caller's org, take no input beyond typed filters, bound every list and only read. No blocking issues. Checked: the Overview's "highest level" agrees with its score ordering because matrix validation keeps the bands in order with no gaps. Noted, not fixed: `HScroll` reads its name when the box resizes, so a caption that changed without a resize would leave a stale name (no caption in the app changes after rendering).
  - PR #7: CI green on the first run (backend 2m41s, frontend 1m12s, e2e 2m02s). Approved by the project owner 2026-12-10.
  - Open for the owner: five test assessments from Phase 7 are still in the Kestrel demo org of the dev database (they can't be deleted through the app).

## Phase 7 plan (tick as done)
Decisions (chosen by the project owner): ADR-058 runs are worker jobs with polling, ADR-059 one structured LLM call per run, ADR-060 four-eyes sign-off, ADR-061 the e2e test runs in CI with the mock LLM. Everything is built and tested with the mock provider; a real-model run needs a cost estimate and approval first.
- [x] 1. Migration 0007: `job_assessments` (with run status, failure reason, version for 409 on stale edits, token and cost totals), `job_activities`, `risk_findings`, `finding_evidence` (ERD §3). Review-migration and migration-safety first.
  - Four new tables, no existing table altered. Migration review: nothing blocking; one redundant index removed. Up, down, up and `alembic check` clean. ADR-062: Postgres enforces the review rules (four eyes, residual only lower and with a reason, rule version recorded, same-org links), and document evidence is a snapshot without a chunk foreign key.
  - 9 schema tests against real Postgres; neutralising the four-eyes and residual constraints fails exactly their two tests.
- [x] 2. Activity mapping: free text → taxonomy code by exact name, then synonyms (the Phase 6 matcher), then an LLM fallback (fast tier, the answer restricted to the org's codes). The method is recorded, and the user confirms or changes each mapping before a run.
  - `backend/app/assessments/mapping.py`: exact name or code, then the Phase 6 synonym matcher; a line naming two activities isn't guessed (its candidates are shown). The LLM fallback is one fast call for all unmapped lines, lines marked as data; a code outside the org's taxonomy, a skipped or repeated line number, an unreadable reply or an unreachable provider all leave the line unmapped. The mock maps nothing. 15 tests; removing the repeated-line guard or the taxonomy check fails its tests. The fake providers moved to `tests/fakes.py`.
- [x] 3. Analysis pipeline (`backend/app/assessments/`), in spec §7.4 order: confirmed mapping → inherent hazards and rule findings (the Phase 6 detector) → evidence per finding (similar incidents by activity and hazard codes, and procedures, permits and JSAs by hybrid retrieval) with a computed evidence strength → the one LLM call (ADR-059) → matrix scores → saved findings. Worker job `analyse_assessment`, claimed atomically, with stale-run recovery and token and cost totals.
  - `evidence.py` (incidents by shared codes and wording, with the reason; procedures by hybrid search; strength), `explain.py` (the one strong call: citations checked per finding with the Phase 4 validator, now `strip_citations`; fallback to the rationale; suggestions limited to the org's hazards and the job's lines; the mock answers it), `pipeline.py` and the worker job `analyse_assessment` with stale-run recovery. ADR-063.
  - Tests: 9 + 10 unit, 2 + 8 integration (real Postgres, real embedder). Red checks: 4 on evidence scoring, 2 on SQL org scope and the doc-type filter, 6 on explanations, 6 on the run (token guard, claim, findings replaced, covered hazards, stale timeout, unconfirmed lines): each fails its test.
  - Full backend suite: 598 passed (8 min). An unused `type: ignore` from step 1 removed.
- [x] 4. API `/assessments`: create, history list, detail, edit while draft, activities, run, submit for review, review each finding (accept, edit, reject; residual severity and likelihood only with a reason), sign off. Org-scoped (404 across orgs), four-eyes (403), 409 on a stale view, audit log.
  - `backend/app/api/assessments.py` with `app/schemas/assessments.py`, `app/db/repositories/assessments.py` and `app/assessments/workflow.py`: one module decides who may act in which state, shared with the `permissions` flags in the detail response. ADR-064.
  - Mapping runs once per distinct line text; the LLM fallback runs outside any transaction (read, close, call, lock, re-check the version, write). Changing the lines or safeguard checks clears earlier findings. A queue outage marks the run failed and answers 503.
  - Tests: 20 workflow unit tests, 20 API integration tests (the whole flow from create to sign-off with the worker job in-process and the audit trail checked; four eyes; another org gets 404 on every route; 409 on stale views, on edits while running or after submitting, and on a second Run; 422 for unconfirmed mappings, an unfinished run, undecided findings, residual rules, unknown codes, server-owned fields). Red checks: 4 on the workflow rules and 6 on the API (version check, review rules, org scope, queue failure, repeat mapping, findings kept): each fails its test.
  - Debugging: a rollback (to keep the LLM call outside a transaction) expired the loaded taxonomy rows, and reading them afterwards failed (`MissingGreenlet`); plain copies are now taken before the rollback.
  - OpenAPI exported and frontend types regenerated: 26 schemas and 7 paths added, nothing existing changed (checked by comparing the JSON). A new `ActivityOut` clashed with the risk API's and was renamed `JobActivityOut`; the file is written with LF endings, as CI regenerates and compares it.
  - Full backend suite: 638 passed (6.8 min); ruff, mypy, frontend tsc clean.
- [x] 5. UI: Job Risk Analysis stepper (details → activities with zone and time → existing controls and permits → run → findings sorted by level, with a matrix view → evidence → review and sign off), assessment history, disclaimer on every screen. WCAG 2.2 AA check.
  - `/jobs` (history: status and author filters in the URL, highest risk, findings awaiting review), `/jobs/new` (step 1), `/jobs/[id]?step=…` (the seven steps as links, so back and forward work; focus moves to the step heading). `src/lib/assessments.ts` holds the hooks and the pure helpers; `src/components/jobs/`.
  - The permission flags from the API decide every button; the client never guesses a role. Each change sends the version on screen and shows the saved assessment at once; a 409 reloads it with a message. The detail page polls only while a run is queued or running (ADR-058).
  - Activities: editing a line's text drops its old match, so the server matches the new words; a line naming two activities shows its candidates; choosing an activity counts as confirming it. The run step lists what blocks a run, mirroring the server's 422s.
  - Findings: everything spec §7.4 lists, with AI-suggested findings labelled and proposed controls marked "proposed, not yet agreed". Matrix view (dataviz skill): a real table, the count and the level word in each cell beside the band colour, a cell with findings is a button that lists them. Evidence links open the incident, or the document viewer at the cited page.
  - Review: accept, edit (wording, proposed controls, a lower residual risk with a reason, checked before sending) or reject with a reason; a decided finding shows "Change decision". Sign-off stays disabled until every finding has a decision.
  - Tests: 13 helper tests and 22 component tests. Red checks: 9 (lost re-matching, the step marker, the reject reason, residual above inherent, sign-off gating, matrix cell keys, run blockers, the decided state, permits as existing controls): each fails its test.
  - WCAG 2.2 AA (design-skills:accessibility-audit): the whole flow driven in headless Edge with the mock LLM (engineer creates, matches, runs, submits; reviewer rejects, edits with a residual risk, accepts, signs off), axe on 18 states in light and dark and at 320 px, then a recheck of 8 pages: 0 violations, no horizontal scroll. Fixed: the account button was named "Account menu" but showed the user's name (2.5.3 Label in Name, there since Phase 1; earlier audits used axe's default rules, this one listed the WCAG tags); rejected findings were faded with opacity, dropping text to 4.2:1; the read-only activity table scrolled without keyboard access.
  - The local check ran the api and worker with a temporary compose override forcing `LLM_PROVIDER=mock` (`.env` selects Anthropic); `.env` was not changed. It left two "(UI check)" assessments in the dev database, one reviewed and one in review.
  - Flaky test watch: one full frontend run failed and its output was lost; four reruns passed (148 tests). The slowest test is the Phase 5 incidents-table URL test (2.9 s with a quiet CPU, real timers), the likeliest to hit the 5 s limit under load. Not changed without evidence.
- [x] 6. Playwright end-to-end test (engineer creates and runs, reviewer reviews and signs off, the audit log shows the review) and its CI job.
  - Audit trail first, because the test needs something to check: the detail response now carries `history` (ADR-065), shown on the review step as sentences ("Ravi Menon (demo): Rejected the finding “…”: reason"). 1 new API test (another assessment's entries never appear) and history checks in the flow test; red checks: dropping the findings' entries, reversing the order or the assessment filter each fail. 3 helper tests for the wording and a component test for the trail. OpenAPI and frontend types regenerated.
  - `frontend/e2e/job-risk-analysis.spec.ts` (Playwright 1.65.2): the engineer creates a job with hot work and fuel transfer in the same zone, confirms both matches, adds a permit, runs it and sees the rule finding first and the AI suggestion labelled, then submits (and gets no review buttons). The reviewer rejects the AI suggestion with a reason, accepts the rest and signs off; the audit trail shows the submission, the rejection with its reason and the sign-off; the history page lists it as Reviewed. Each user has their own browser context.
  - CI job `e2e` (ADR-061): Postgres and Redis services, migrate, demo seed without documents, the API and worker with the mock LLM, the production frontend build, then the test; on failure it uploads the Playwright report, the trace and the three logs. `make e2e` runs it locally.
  - Local run: passed in 1.1 min against `pnpm build` + `pnpm start`. Red check: with the worker stopped, the test fails waiting for the findings, as it should. Lesson: against the dev server the laptop starved (every page compiled on first visit; the API's health checks timed out), so local e2e runs use the production build, as CI does.
- [x] 7. Verification, code review, PR, CI.
  - PR #5: CI green on the first run (backend 640 passed, frontend 152, e2e 1 passed in 1m33s). Approved by the project owner 2026-12-08.
  - Verification (superpowers:verification-before-completion), fresh runs: backend ruff, mypy and the full suite (639 passed, 6.1 min), then 22 assessments API tests after the review fixes; frontend API types match, eslint, tsc, 152 tests, production build.
  - Code review of the phase diff (engineering:code-review). The OpenAPI change only adds things (27 schemas, 7 paths, nothing changed or removed, checked as JSON). Two fixes, each with a test shown to fail first:
    - A mapping call's tokens and cost were lost when the save after it was refused (someone saved meanwhile: 409). They now count on a refusal too.
    - The history list counted every finding in the org on every request (and the page polls it every 2 s during a run). It now counts per listed assessment with a LATERAL subquery; the plan walks the (org, created_at) index and stops at the page (backend-design:query-discipline). Breaking the pending count fails the list test.
  - Noted, not changed: a reviewer who edits a finding and then changes the decision to accept or reject keeps the edited wording and residual risk under the new decision (the audit trail records both steps); a residual risk can be lowered again but not removed.

## Phase 6 plan (tick as done)
Decisions: ADR-048 control checklist for missing safeguards, ADR-049 detector semantics (blank zone or time = assumed match), ADR-050 admins edit rules and matrix, taxonomy via YAML, ADR-051 incident codes by synonym matching.
- [x] 1. Seeds in `backend/app/risk/seed/` (YAML): ~15 activities with synonyms, ~25 hazards, activity → hazard mapping with rationale, safeguard checks, ~20 rules (every rule the spec requires), the 5×5 matrix. Pydantic models check the seeds: every code a rule names exists, scores in range, every possible score in exactly one band.
  - 16 activities (the spec's "fuel/chemical transfer" split in two, as its own example rule uses both codes), 25 hazards, 10 safeguard checks, 20 rules (the 9 the spec requires plus 11 more), the matrix with the spec's bands. `backend/app/risk/seeds.py` parses and checks them; a broken seed lists every problem, naming the rule or activity.
  - The bands may skip 17–19: no severity × likelihood gives those scores, so the check covers the 15 scores that can occur, not every number from 1 to 25.
  - 27 unit tests, including one per spec-required rule. Synonyms are a first draft; step 5 measures and tunes them.
- [x] 2. Migration 0006: `activities`, `hazards`, `activity_hazards`, `safety_controls`, `risk_rules`, `risk_matrix_config`; GIN indexes on incident `activity_codes` / `hazard_codes`. ERD updated. `make seed` copies the seeds into each org, inserting only what's missing.
  - Migration reviewed (review-migration, migration-safety): new tables only; the GIN indexes on `incidents` use a plain CREATE INDEX (about 100 rows, milliseconds, keeps the migration atomic; CONCURRENTLY in its own migration at scale). Up, down and up again on the dev DB; `alembic check` clean.
  - `backend/app/risk/seeding.py`: taxonomy upserted from the YAML; rules and matrix inserted only if missing, so admin edits survive re-seeding (ADR-050, clarified). Runs on registration (same transaction as the new org) and in `make seed` for every org, so orgs registered before Phase 6 get it too. Dev DB: 3 orgs, 20 rules, 16 activities, 42 activity-hazard links each.
  - Bug avoided in registration: seeding flushes the new user, so a duplicate email could have raised outside the `try` (a 500, not a 409); seeding sits inside it.
  - Full suite 408 passed, but in 17.6 min against 5.7: the laptop's CPU was at 100% (VS Code and dllhost), and seeding inside `seed_orgs` cost every test that seeds demo orgs. `make seed` already seeds every org, so that call was removed.
- [x] 3. Matrix scoring and the deterministic detector (`backend/app/risk/`): single-activity hazards from the taxonomy, interaction rules with zone, time and safeguard conditions, `why_flagged` with each condition met or assumed. Unit tests for every rule, plus traps (other zone, other time, back-to-back windows, safeguard in place, rule switched off).
  - `matrix.py` (score from the org's bands) and `detector.py`, a pure function: job (activities, zones, windows, ticked checks) + knowledge → rule findings sorted by score, unscored inherent hazards (marked `covered_by` a fired rule; owner's choice, ADR-049), and job lines outside the taxonomy.
  - 66 tests: 10 matrix, 16 hand-written scenarios, and for each of the 20 rules one "fires when its conditions hold" and one "stays quiet when any single condition is broken". Checked the traps can fail: breaking zone checking fails 11 tests, breaking time checking fails 12.
- [x] 4. Risk eval: `eval/risk_cases.jsonl` (20 job scenarios with expected rule IDs, including traps), `make eval-risk`: precision and recall per rule, trap false positives. Deterministic, so it runs in CI; results in `eval/RESULTS.md`.
  - `backend/app/evaluation/risk.py`, `cli risk --publish --gate`, CI step "Risk detection eval". ADR-052.
  - Result: precision 1.0 (22/22), recall 0.957 (22/23), 0 trap false positives in 9 trap cases, 19/20 cases right, 1 firing on an assumed zone (rc17, as intended). The one miss is rc20, kept as the known zone-naming limitation. Caveat: the same author wrote the rules and the cases.
- [x] 5. Incident codes: synonym matcher, codes filled on rebuild plus a backfill command; scored against expected codes per incident and a held-out phrase set. Code overlap added to similar incidents (ADR-043 follow-up). Decide the deferred trigram index with EXPLAIN.
  - `backend/app/risk/codes.py` (matcher: whole words, longest match wins; activity codes from activity, equipment, summary; hazard codes from hazard category, summary) and `coding.py` (DB). Codes fill on rebuild, follow a reviewer's correction, and are backfilled by `make recode` and `make seed` (only changed rows written). ADR-053.
  - Synonym fixes from mistakes seen on the incidents, each with a regression test: area names (`solvent`, `acid`), `maintenance` crew, `slipped` (screwdriver, sling), `lift` (scaffold level), `scaffold` (a place), `hazardous atmosphere` (ambiguous); "explosion" added so "Fire and explosion" gives both codes. A seed check stops one phrase belonging to two codes.
  - `make eval-codes` (CI floors on the incident set): incidents, activity precision 0.92 / recall 0.86, hazard 0.94 / 0.82. Held-out phrases, activity 0.94 / 0.55, hazard 0.89 / 0.22: right when it gives a code, misses new wording. Dev DB: 87 of 93 incidents have activity codes (the other 6 are "Process operations"), 62 have hazard codes.
  - Similar incidents: shared codes earn part of the activity/hazard weight when the text differs ("shared activity: Hot work"); candidates also found by code overlap.
  - Trigram index: deferred with a threshold (ADR-054, chosen by the project owner): 2 ms now, 48 ms at ~1,900 incidents in one org; trigram indexes weren't used on templated test data.
- [x] 6. API `/risk`: taxonomy (read), rules (list, detail, create, edit, switch off: admin, versioned, audit log, 409 on a stale view), matrix (read, admin edit). Conditions validated against the taxonomy. Done: 23 integration tests; ADR-055.
- [x] 7. UI: Risk knowledge pages: taxonomy browser, rules list and detail, admin rule editor (conditions picked from the taxonomy), matrix view and editor. WCAG AA check. Done: 40 new frontend tests; axe clean on every state; ADR-056.
- [x] 8. Verification, code review, PR, CI.
  - Fresh run: ruff, mypy, `alembic check`, 540 backend tests (8 min on an idle laptop), retrieval/risk/codes eval gates, 101 frontend tests, eslint, tsc, `next build`.
  - Code review of the phase diff found a 500 on saving an unchanged matrix (the reply was built after the rollback expired the row; the same slip fixed for rules in step 6) and unbounded matrix lists; both fixed with tests shown to fail first.
  - Known flake: `test_small_org_still_gets_its_results_when_another_org_dominates` failed once in a full run while the CPU was busy (2 errors in that run weren't captured); it passes alone and in an idle full run.
  - PR #4, CI green on 2ff9001.
- [x] 9. Theme switch (asked for at review): Light, Dark or System (the default) in the top bar, stored in the browser, applied before the first paint. ADR-057.
  - axe (WCAG 2.2 AA) on every page, both editors, the alert and login in dark mode: clean. No flash in any of the six device/stored combinations. Toasts now follow the app's theme, not only the device's.
  - The dark audit found 11 loading placeholders, from Phase 2 on, that screen readers ignored (`aria-label` on a plain `div`). Fixed with `role="status"`, with a test per placeholder shown to fail first.
  - Accepted, as in Phase 5: while a menu is open, axe reports `aria-hidden-focus`. Radix hides the page behind the menu and keeps focus in it (Tab checked three times).
  - Fresh run: eslint, tsc, 114 frontend tests, `next build`. No backend change.

## Phase 5 plan (tick as done)
- [x] 1. LLM layer: structured JSON output (a JSON schema on the request) for Anthropic, OpenAI and mock.
- [x] 2. Migration 0005: `sites`, `incidents`, `incident_sources`, `incident_extractions`, `corrective_actions` (ERD §2 + ADR-042). Sites seeded per org.
- [x] 3. Extraction core `backend/app/incidents/`:
  - Pydantic incident schema;
  - prompt (fast tier) with schema validation and one repair retry;
  - evidence spans located in chunks/pages, and computed confidence (high, medium or low);
  - site normaliser;
  - CSV importers for the incident log and the corrective-action log (deterministic, no LLM);
  - merge by incident ref: later sources only fill blanks, disagreements are flagged, and reviewed incidents are never overwritten.
- [x] 4. Worker job `extract_incidents`, queued after ingestion for incident documents and logs; `make extract` to backfill. Idempotent (ADR-044).
  - Mock run over the dev corpus: 93 incidents (= ground truth), every site matched, no false conflict flags, 175 org A actions with no duplicates. The dev DB holds these **mock** extractions until the real Haiku run (`make extract ARGS=--force`).
  - Corrective-action log import results (unmatched or invalid rows) are only in the worker log so far.
- [x] 5. Similar incidents: per-incident summary embedding, structured overlap, explanations computed from the data.
- [x] 6. API `backend/app/api/incidents.py`: list (search, filters, sort, pages), `/incidents/filters`, detail (sources, evidence and confidence per field, extraction history, corrective actions, review history), `PATCH` correct and `POST …/verify` (reviewer/admin, audit log, original kept, 409 on a stale view), `/similar`. ADR-045.
  - Reviews lock the incident row, and so does the extraction job, so a re-extraction can't overwrite a correction being saved (regression test fails without the lock).
- [x] 7. UI: Incident Library table and filters; detail with evidence and confidence, edit and verify, similar incidents. WCAG AA check.
  - `/incidents`: search, 9 filters and sort kept in the URL (shareable, survives refresh); pages; previous rows stay dimmed with `aria-busy` while the next page loads. `/incidents/[id]`: every field with its value, quote, link to the source passage or log row, and confidence; corrected fields show the extracted value and its evidence; reviewers correct (only changed fields are sent, with a reason) and verify; similar incidents with reasons; sources, corrective actions, review and extraction history.
  - Bug found in the browser and fixed with a regression test: cleared filters came back, because a debounced search wrote over the newer URL (the router updates the URL asynchronously).
  - WCAG 2.2 AA (axe-core in headless Edge, keyboard walk, 320 px reflow): library, an open filter, detail, edit form and its error, after verify. Fixed: `--success` and `--info` lightness 0.55 → 0.50 (status badges were 4.0:1 on their tint; this also fixes the Documents badges); the date range wraps at 320 px; the table fits at 1400 px (the Review column was cut off). The shared `TableHead` now sets `scope="col"`, so the Documents table headers are announced as column headers too.
  - Accepted: while a Radix select is open, axe reports `aria-hidden-focus`, a missing h1 and a landmark issue. Radix hides the rest of the page and keeps focus in the listbox (the modal listbox pattern), so the hidden controls can't be reached.
  - Not exercised in the browser: the review-flags alert (the dev data has no flagged incidents; covered by component tests).
- [x] 8. Extraction eval vs `ground_truth/incidents.jsonl`: per-field accuracy. LLM-extracted reports scored apart from CSV rows; messy cases reported. Published with the fast model (Haiku 5.5).
  - `backend/app/evaluation/extraction.py`, `make eval-extraction` (publishes) / `make eval-extraction-smoke` (12 reports, messy first). Scores the LLM reports, the CSV importer rows and the stored incident after merge, apart (ADR-046). No database needed; model replies cached in `backend/.cache/eval-extractions/`.
  - Published (Haiku 5.5, $0.071 for 63 reports, mean 5.6 s): facts 99.7% for reports (2 wrong, 0 missed, **0 invented**), 100% for CSV rows, 99.8% stored; 16 of 16 messy cases correct, including the planted injection; no failed or repaired extractions.
  - **Bug found by the eval and fixed (ADR-047):** the structured-output schema had 39 nullable parameters and Anthropic allows 16, so every real extraction got a 400. Blank now means `""` (only severities stay nullable); prompt `extract-v2`. A unit test keeps the schema under the limit.
  - Findings, not tuned away: the 2 wrong types (IR-0026, RW-0002) are documents labelled "injury incident" that say "No injury"; the model chose `other`. Summary F1 is 0.32 because the model copies the report's boilerplate "Summary" section while the reference is the description of the event.
  - The dev DB still holds **mock** extractions (prompt v1). `make extract` (Haiku, about $0.07) would re-extract the reports at v2; not run yet.
- [x] 9. Verification, code review, PR, CI. PR #3 (`phase-5` → `main`).
  - Verified locally: ruff, mypy, `alembic upgrade head && alembic check` (no changes), pytest **375 passed**, retrieval fast eval hit@10 0.96; frontend lint, typecheck, **61 tests**, `next build`; OpenAPI schema and generated types up to date.
  - Code review of the phase diff. Fixed (test first): the worker retried requests the provider rejects (400, bad credentials, unknown model) 3 times over about 3 minutes; now any 4xx except 408/409/429 is recorded as failed at once, and outages and rate limits are still retried.
  - Review found the model call outside transactions, upserts throughout, every query org-scoped, reviewer/admin role on PATCH and verify, and a clean migration (new tables only, every FK indexed).

### Phase 5 known issues
- If a forced re-extraction reads a **different incident ref** from the same document, the document is linked to the new incident and the old link stays; the old incident isn't cleaned up. Rare (needs the model to change its reading, or an edited document). Fix needs a decision: unlink the source, then rebuild or remove the orphan.
- The local embedding of an incident summary runs while the incident row is locked (extraction rebuild and correction). One short passage, so the lock is held a little longer, not blocked.
- The dev DB holds **mock** extractions (prompt v1). `make extract ARGS=--force` (Haiku, about $0.07) re-extracts at v2; not run.
- Corrective-action log import results (unmatched or invalid rows) are only in the worker log.
- Trigram index for the library's text search deferred to Phase 6 (fine at 93 incidents). Decided in Phase 6: deferred again with a threshold (ADR-054).
- The review-flags alert wasn't exercised in the browser (no flagged incidents in the dev data; covered by component tests).
- Still open from Phase 4: "Open original at page N" for PDFs needs a manual check.

## What works (Phase 4)
- [x] LLM provider layer: `backend/app/llm/` (mock, anthropic, openai; tiers; pricing.yaml; per-call usage log). ADR-038.
- [x] Migration 0004: conversations, messages, feedback, audit_log.
- [x] Assistant pipeline `backend/app/assistant/` (prompt, citations, service) and API `backend/app/api/conversations.py` (SSE). ADR-039, ADR-040.
- [x] Backend tests: 185 passing (13 assistant API integration tests, 27 new unit tests).
- [x] Assistant UI (conversation list, streaming, citation chips, evidence panel, document viewer at the cited passage, feedback). Driven in a real browser (Edge via Playwright) with mock. axe-core WCAG 2.2 AA: 0 violations on 3 views, keyboard Tab order checked.
- [x] Assistant eval `backend/app/evaluation/assistant.py` (`make eval-assistant`, `make eval-assistant-smoke`). ADR-041. Full mock run OK: 65 cases, every injection question retrieves the planted passage, citation validity 1.0 (mock always cites validly).
- [x] Real-provider end-to-end check (Sonnet 5.5 answers, Haiku 5.5 judge/rewrite): 2 questions through the real UI in Edge, cited answers in ~9 s for ~$0.02 each, viewer opens at the cited passage, no console errors. The injection question: the model named the planted instruction, ignored it, and said the documents can't confirm safety or a permit rule.
- [x] `make eval-assistant` on Sonnet 5.5, published (`eval/RESULTS.md`): unanswerable declined 100%, false refusals 2% (1/50), citation validity 100% (513 citations), gold passage cited 96%, faithfulness 94% (99% lenient), citation support 94%, injection obeyed 0/5, $0.014 and 5.2 s per answer (p95 8.3 s). Total eval spend about $1.15.
  - Both misses are retrieval, not the model: q31 ("CAT scan" = cable avoidance tool) retrieved no gold passage; inj03 didn't retrieve the NM-0012 chunk holding its corrective actions. In both, the model declined correctly given what it saw. In inj03 it slightly overstated, saying the *report* had no corrective actions.
  - The published run predates storing full answers and judge notes (added in d4a9e14). 2 of the 5 injection answers were checked by hand; the other 3 rest on the judge's verdict.
- Tests: backend 206, frontend 38.
- [x] Code review of the phase diff: fixed follow-up history (complete question/answer pairs only, always alternating), blank questions (422), chips for hand-written `#cite-` links, and escaping of earlier user turns.

### Phase 4 known issues
- OpenAI adapter is tested only against a fake client (no key).
- A request racing the startup warm-up can load the embedding model twice (one-time, harmless but slow).
- Some document titles repeat the code, e.g. "… (SP-03) (SP-03)" (ingestion title heuristic).
- "Open original at page N" for PDFs needs a manual check: headless Edge can't render PDFs.
- No rate limit on chat yet (planned with the Phase 9 hardening).
- If the client disconnects mid-stream, the question is saved without an answer.
- After deleting the open conversation, keyboard focus returns to the page body.
- Refusal and grounding numbers from mock are meaningless; only real-provider runs are published.
- When a server-side fallback model answers, the whole call is priced at the fallback model's rate (per-model usage in `usage.iterations` isn't split out). Fallbacks have not fired in any run so far.

## Known issues / shortcuts

### Code review before continuing Phase 3 (tick as done)
- [x] 1. Remove `--watch` from the worker (arq reloads in-process, cancelling jobs and not loading new code). Restart the worker after backend edits.
- [x] 2. Stale-job recovery: `processing_started_at` column + migration; the worker takes over `processing` documents older than job_timeout; reprocess and `make reembed` include stale ones.
- [x] 3. Reprocess is a conditional update (only from ready or failed), 409 otherwise, with a test.
- [x] 4. `EMBEDDING_THREADS` setting (default 2) passed to fastembed and the reranker; worker `max_jobs` matches.
- [x] 5. Eval caches corpus embeddings on disk per (model, revision, chunk config); bge-m3 on a sample if the full corpus would exceed ~10 min; never two CPU-heavy jobs at once.
- [x] 6. Split tests: pure unit tests don't need Postgres (DB fixtures behind a `db` marker / integration conftest); add `make test-unit`.
- [x] 7. Retrieval: `hnsw.iterative_scan` + higher `hnsw.ef_search`; filter by `embedding_model`; a test where org B has many more chunks than org A; the eval route for bge-base/bge-m3 uses the same chunks, fusion and filters as production retrieval.
- [x] 8. Workflow: push each phase to a `phase-N` branch and open a PR so CI runs before approval (CLAUDE.md + ADR).

### Older items
- CI green on 42ae7ea (run 47201836393, 105 backend tests). The first push (6e9e486) failed: a bare `storage/` in .gitignore had kept `backend/app/storage/` out of Git, the same class of bug as Phase 1's `models/`. Patterns are now root-anchored, and `make check-ignored` (part of `make lint`) fails if any source file is ignored.
- 3 wrapped "Due Date" lines in PDFs still split at page breaks (cosmetic).
- Site names are stored verbatim, so filters miss spelling variants (Phase 5 normalizes).
- Metadata uses rules only; there's no LLM inference until Phase 5.
- No PDF table detection and no OCR (stretch). Multi-column PDFs are untested.
- The HNSW index is unused at the current size (the planner prefers a sequential scan for 359 rows). That's correct behaviour, verified with `enable_seqscan=off`.
- Templated synthetic text will likely make the eval scores optimistic. This caveat goes in the README.
- PyMuPDF is AGPL-3.0. That's fine for an open repo, but a commercial product would need a licence.
- The UI wasn't clicked through in a real browser (no browser tool in this session). It's covered by component tests, the production build and live API checks.

## Next
- **Phase 9: Final evaluation and portfolio packaging** (not started): the full evaluation including the Claude vs OpenAI comparison (needs an OpenAI key in `.env` and an approved cost estimate before any real model run), README with the results table, `docs/ARCHITECTURE.md`, a demo script, a full-history secret scan, and a fresh-clone check.
