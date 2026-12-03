# PROGRESS

_Last updated: 2026-12-03_

## Current phase
**Phase 2 complete** (approved 2026-12-03). Next: **Phase 3, Retrieval and evaluation harness**.

## Phase status
| Phase | Status |
|---|---|
| 0 Inspect & plan | ✅ Approved 2026-11-22 (492019c) |
| 1 Foundation | ✅ Approved 2026-11-24 (aec244b + CI fix a5a80de; CI green) |
| 2 Synthetic data & ingestion | ✅ Approved 2026-12-03 (phase commit 6e9e486 + fix 42ae7ea, pushed; CI green, 105 tests) |
| 3 Retrieval & eval harness | Not started |
| 4 HSE Assistant | Not started |
| 5 Incident intelligence | Not started |
| 6 Risk engine | Not started |
| 7 Pre-job analysis | Not started |
| 8 Overview & analytics | Not started |
| 9 Final eval & packaging | Not started |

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

## Known issues / shortcuts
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
Phase 3: Retrieval and evaluation harness. That covers vector + keyword search, RRF, filters, the reranker (MiniLM already downloaded), the glossary, the eval dataset (50 + 10 unanswerable questions), a results writer and baseline numbers. Decision to come: how to run bge-m3 for the model comparison.
