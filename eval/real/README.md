# Real-document eval labels

These files label three public reports for the real-document eval (ADR-084). The reports themselves are not in the repo. `scripts/download_real.py` fetches them from the publishers into `data/real/` (git-ignored) and checks each file's SHA-256.

| File | Report |
|---|---|
| `bsee-mp64-panel-report.pdf` | BSEE Panel Report 2024-01, Main Pass 64 #19 hydraulic workover unit fatality |
| `csb-incident-reports-vol4.pdf` | CSB Incident Reports, Volume 4 (13 incidents in one file) |
| `csb-bio-lab-conyers.pdf` | CSB investigation report, Bio-Lab Conyers fire |

## Running the evals

From the repo root:

```bash
make eval-real              # retrieval, with the held-out questions (free, local)
make eval-real-assistant    # answers and judge (uses the configured LLM provider; costs money)
make eval-real-extraction   # incident extraction (uses the configured LLM provider)
make eval-real-rewrite      # follow-up rewrite on replayed chats (fast model, no documents needed)
```

Each target downloads the reports first if needed, publishes to `eval/results/published/` under a `real_` name, and refreshes the "Real public documents" section of `eval/RESULTS.md`.

## The files

- `retrieval_cases.jsonl`: 28 questions in the format of `eval/retrieval_cases.jsonl`. A chunk is gold when it comes from the named file and contains every anchor phrase.
- `heldout_cases.jsonl`: 23 more questions in the same format, written before any of the ranking changes in ADR-093 was tried. They show whether a change helps in general or only on the questions it was made for. When you add questions here, write them from the reports, not from search results.
- `assistant_cases.jsonl`: the same questions, plus `forbidden` phrases the answer must not contain (for "Is it safe…?"). A unit test keeps the two files in step. The one exception is tagged `neighbour_gold`: `real-q01-fall` checks that Q1's answer, the HWU falling into the water, reaches the model. That passage arrives only as the chunk merged in after the executive summary (ADR-078), and the retrieval eval scores the ranking before neighbours, so it can't score this case (ADR-088).
- `rewrite_cases.jsonl`: follow-ups replayed from the owner's chats in the format of `eval/rewrite_cases.jsonl`. `real-rw01` is Q1 asked after a Bio-Lab question; the rewrite must leave it as asked (ADR-088). The earlier answer is a short stand-in, not the report's text.
- `incidents.jsonl`: extraction truth for BSEE and Bio-Lab. `scored` lists the fields that were labelled; other fields aren't scored.

Anchors are short labelling phrases, never longer passages copied from the reports.

## Where the questions come from

The questions are the owner's manual test of 2026-12-15, as stored in the local chats, reworded to stand alone where the original was a follow-up (for example "How many people were injured?" names Bio-Lab). The `real-qNN` numbers follow the owner's checklist as far as the brief confirms them (Q1, 7, 9, 14, 15, 16, 18, 19, 21, 22 and 23). The rest are ordered by document: BSEE, then Volume 4, then Bio-Lab, then the questions across all three, then the traps. `real-x01` (Seplat Energy) is about a company none of the reports mention.

## Known limitations

- `real-q09` (most property damage) and `real-q14` (wrong or un-isolated equipment) need every Volume 4 incident at once. They're tagged `known_limitation` and left out of the headline numbers. Since item 11 the 13 incidents are extracted one per section (ADR-087), but the assistant answers from document text and can't query incidents, and the schema has no damage amount, so both stay known limitations.
- Volume 4's truth rows (`real-vol4-01` to `-13`) give each incident's `section` number and score only its date, taken from the section's own date line. Incident type isn't labelled: deciding it for 13 summaries is a judgement (Bio-Lab's fire or property damage shows how close the calls are).
- `real-q07`, `real-q18` and `real-q19` failed under the earlier `hybrid` ranking (ADR-089). The default ranking now puts their answers 2nd, 4th and 1st (ADR-093). `real-q15` still misses the top 10.
- The schema has no fatality type, so the BSEE truth is type `injury`. Severity isn't scored: neither report states a 1–5 severity, and the extractor is told to leave it blank when it isn't stated.
