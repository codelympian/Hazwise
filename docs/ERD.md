# Hazwise — Data Model (ERD)

**Status:** proposed for the 🔶 sign-off (spec §6). No domain migration is written until this is approved.

`organizations` and `users` already exist (Phase 1, migration `0001`). Everything else here is new. The tables are built across Phases 2–7, but the design is agreed now so later phases don't need to reshape earlier tables.

## Conventions (all tables)
- **IDs:** UUID primary keys (ADR-015).
- **Tenancy:** every tenant-owned table has `org_id → organizations.id` (indexed, `ON DELETE CASCADE`). Every query goes through `OrgScopedRepository` (ADR-018).
- **Timestamps:** `created_at` and `updated_at` (timestamptz). Exceptions: `audit_log` and `feedback` are append-only and have no `updated_at`.
- **Enums:** `VARCHAR` + `CHECK` constraints, not Postgres ENUMs (ADR-015). Severity and likelihood are `SMALLINT CHECK (1–5)`.
- **Synthetic data:** `is_synthetic` on `documents` and `incidents`, so the UI can label it.

---

## 1. Documents and retrieval (Phase 2–3)

```mermaid
erDiagram
    organizations ||--o{ users : has
    organizations ||--o{ documents : owns
    users |o--o{ documents : uploaded
    documents ||--o{ document_chunks : "split into"
    document_chunks ||--o{ chunk_windows : "searched by"

    documents {
        uuid id PK
        uuid org_id FK
        uuid uploaded_by FK "nullable, SET NULL"
        text filename "sanitized original name"
        text storage_key "generated, never user-supplied"
        text file_type "pdf | docx | txt | csv (by magic bytes)"
        bigint size_bytes
        text sha256 "unique per org: duplicate upload detection"
        text status "uploaded | processing | ready | failed"
        text error "failure reason shown in UI"
        text title
        text doc_type "incident_report | near_miss | procedure | permit | jsa | corrective_action_log | incident_log | other"
        date incident_date "promoted for filters, nullable"
        text site "promoted for filters, nullable"
        text category "promoted for filters, nullable"
        smallint severity "promoted for filters, nullable 1-5"
        jsonb metadata "every field + provenance: extracted | inferred | unavailable"
        int page_count
        int chunk_count
        bool is_synthetic
        timestamptz processed_at
    }

    document_chunks {
        uuid id PK
        uuid org_id FK
        uuid document_id FK "CASCADE"
        int chunk_index "unique with document_id"
        text header "e.g. Incident Report IR-0042 > Root Cause"
        text body "chunk text without header"
        text section_path
        int page_start
        int page_end
        int token_count "embedding tokenizer, includes header, < 512"
        vector embedding "vector(384), HNSW cosine index"
        text embedding_model "e.g. BAAI/bge-small-en-v1.5@<revision>"
        tsvector tsv "GENERATED from header+body, GIN index"
        jsonb metadata
    }

    chunk_windows {
        uuid id PK
        uuid org_id FK
        uuid chunk_id FK "with org_id, CASCADE"
        int window_index "unique with chunk_id"
        smallint version "splitter version; 0 = copy made by migration 0014"
        text text "file name, section and about 110 tokens"
        vector embedding "vector(384), HNSW cosine index"
        text embedding_model
    }
```

**Choices to note**
- **Metadata lives twice, on purpose.** `documents.metadata` (JSONB) is the source of truth for every field and its provenance. The five fields the retrieval filters need (doc_type, site, incident_date, category, severity) are also promoted to real indexed columns, so filtering is plain SQL rather than JSON digging.
- **Chunks don't copy the filter fields.** Retrieval joins `document_chunks → documents` on `document_id` and filters on the document's columns. At this scale (~100 documents, a few thousand chunks) the join is cheap, and nothing can drift out of sync.
- **`tsv` is a generated column** (`to_tsvector('english', header || ' ' || body)`), so keyword search can never fall out of step with the text. Glossary expansion happens on the *query* side.
- **`chunk_windows` holds derived data** (ADR-093). Search compares the question with these short pieces and ranks a chunk by its best one; the assistant still reads and cites the chunk. The table can be rebuilt from the chunks at any time with `make embed-windows`. Its foreign key includes `org_id`, so Postgres refuses a window whose organization differs from its chunk's.
- **`sha256` unique per org** gives a clear "already uploaded" error instead of silent duplicates.

---

## 2. Incident intelligence (Phase 5)

```mermaid
erDiagram
    incidents ||--o{ incident_sources : "found in"
    documents ||--o{ incident_sources : contains
    documents ||--o{ incident_extractions : "extracted from"
    incidents |o--o{ incident_extractions : "produced"
    incidents ||--o{ corrective_actions : has
    sites |o--o{ incidents : "normalised to"

    sites {
        uuid id PK
        uuid org_id FK
        text name "canonical, unique per org"
        text_array aliases "e.g. site code KBR; admin-maintained"
    }

    incidents {
        uuid id PK
        uuid org_id FK
        text incident_ref "e.g. IR-0042, unique per org when present"
        text title "built from type, activity and site"
        text summary "what happened; shown in the library and embedded"
        date incident_date "nullable: never fabricated"
        text site "canonical name when matched, else as written"
        uuid site_id FK "nullable: unmatched sites are flagged for review"
        text department
        text activity "free text as written"
        text equipment
        text incident_type "injury | near_miss | property_damage | environmental | fire | gas_release | other"
        text hazard_category
        text actual_consequence
        text potential_consequence
        smallint actual_severity "1-5"
        smallint potential_severity "1-5"
        text_array contributing_factors
        text root_cause
        text_array unsafe_conditions
        text_array unsafe_acts
        text lessons_learned
        text_array activity_codes "taxonomy codes, GIN index added in Phase 6"
        text_array hazard_codes "taxonomy codes, GIN index added in Phase 6"
        vector summary_embedding "vector(384) for semantic similarity"
        jsonb field_evidence "field: source, extraction_id, quote, page, confidence"
        jsonb review_flags "what a reviewer should check: conflicts, unmatched site"
        text review_status "unreviewed | verified | corrected"
        uuid reviewed_by FK
        timestamptz reviewed_at
        bool is_synthetic
    }

    incident_sources {
        uuid incident_id PK,FK
        uuid document_id PK,FK
        uuid org_id FK
        int csv_row "row number when the source is a CSV log"
    }

    incident_extractions {
        uuid id PK
        uuid org_id FK
        uuid document_id FK
        uuid incident_id FK "nullable: null when extraction failed"
        int source_row "CSV data row, for CSV imports"
        text status "succeeded | failed"
        text provider "LLM provider, or csv"
        text model
        text prompt_version
        int attempts "1, or 2 after one repair retry; 0 for CSV imports"
        jsonb raw_output "exactly what the LLM returned"
        jsonb validated_output "schema-valid values, NEVER edited"
        jsonb field_evidence "field: quote, chunk_id, page, confidence"
        text error
        int input_tokens
        int output_tokens
        numeric cost_usd
        int latency_ms
    }

    corrective_actions {
        uuid id PK
        uuid org_id FK
        uuid incident_id FK
        text action_ref "e.g. CA-0001 from the CSV log, unique per org when present"
        text description
        text owner
        date due_date
        text status "open | in_progress | closed; null when no source states it"
        text source "extracted | csv | manual"
        uuid document_id FK "provenance; set null if the document is deleted"
    }
```

**Choices to note**
- **The original extraction is immutable.** `incident_extractions.validated_output` is never edited. Reviewers correct the `incidents` row, every correction is written to `audit_log` (before/after), and `review_status` becomes `corrected`. The extraction eval compares `validated_output` with the ground truth, so corrections can't inflate the scores.
- **Confidence is computed, not self-reported** (spec §5.5). It's stored per field inside `field_evidence`.
- **`sites` was added in Phase 5 (ADR-042)**, after the ERD was approved: reports spell sites inconsistently, which would split filters and charts. The site as written stays in the extraction evidence.
- **`activity_codes` / `hazard_codes` stay empty until Phase 6** (ADR-043): Phase 5 matches incidents on the extracted text fields plus `summary_embedding`; Phase 6 fills the codes from the taxonomy and adds their GIN indexes with that data.
- **Two foreign keys deliberately have no `ON DELETE`:** a site still used by incidents can't be deleted (merge or rename it instead), and an incident can't be deleted while extractions point at it, because extractions are the audit trail and the eval's input.
- **CSV rows are extractions too** (`provider = csv`, `attempts = 0`), so every incident value traces back to a stored source, whether a report quote or a log row.
- **`activity_codes` / `hazard_codes` are text arrays, not junction tables.** Similar-incident matching needs set overlap with a job's activities, which `&&` on a GIN-indexed array does in one query. The trade-off is that Postgres can't enforce a foreign key on array elements, so the application validates codes against the taxonomy.

---

## 3. Risk knowledge engine and job analysis (Phases 6–7)

```mermaid
erDiagram
    activities ||--o{ activity_hazards : "can cause"
    hazards ||--o{ activity_hazards : ""
    hazards ||--o{ risk_rules : "rule hazard"
    organizations ||--o{ safety_controls : has
    organizations ||--|| risk_matrix_config : has
    job_assessments ||--o{ job_activities : includes
    activities |o--o{ job_activities : "mapped to"
    job_assessments ||--o{ risk_findings : produces
    risk_rules |o--o{ risk_findings : fired
    hazards |o--o{ risk_findings : about
    risk_findings ||--o{ finding_evidence : "supported by"
    incidents |o--o{ finding_evidence : ""
    document_chunks |o--o{ finding_evidence : ""

    activities {
        uuid id PK
        uuid org_id FK
        text code "e.g. hot_work, unique per org"
        text name
        text description
        text_array synonyms "for string-match normalization"
    }
    hazards {
        uuid id PK
        uuid org_id FK
        text code "e.g. flammable_atmosphere, unique per org"
        text name
        text description
        text_array synonyms "for matching incident text (ADR-051)"
    }
    activity_hazards {
        uuid activity_id PK,FK
        uuid hazard_id PK,FK
        uuid org_id FK
        text rationale
    }
    safety_controls {
        uuid id PK
        uuid org_id FK
        text code "e.g. isolation_verified, unique per org (ADR-048)"
        text name
        text description
    }
    risk_rules {
        uuid id PK
        uuid org_id FK
        text code "e.g. R-HW-FUEL-01, unique per org"
        text name
        uuid hazard_id FK
        jsonb conditions "activities_all, activities_any, any_other_activity, controls_missing_any, same_zone, time_overlap"
        smallint base_severity
        smallint base_likelihood
        text rationale
        jsonb suggested_controls
        bool is_active
        int version
    }
    risk_matrix_config {
        uuid id PK
        uuid org_id FK "unique: one matrix per org"
        jsonb severity_definitions "people / environment / asset per level"
        jsonb likelihood_definitions
        jsonb bands "score ranges to Low | Medium | High | Critical"
        int version
    }
    job_assessments {
        uuid id PK
        uuid org_id FK
        uuid created_by FK
        text title
        text description
        text site
        timestamptz planned_start
        timestamptz planned_end
        text existing_controls
        text_array controls_in_place "safeguard check codes ticked (ADR-048)"
        jsonb permits
        text status "draft | in_review | reviewed"
        uuid reviewer_id FK
        timestamptz reviewed_at
        text sign_off_note
        int llm_input_tokens
        int llm_output_tokens
        numeric llm_cost_usd
    }
    job_activities {
        uuid id PK
        uuid org_id FK
        uuid assessment_id FK "CASCADE"
        text raw_text "what the user typed"
        uuid activity_id FK "nullable until mapped"
        text mapping_method "exact | synonym | llm | manual"
        bool mapping_confirmed
        text zone
        timestamptz start_time
        timestamptz end_time
        text notes
    }
    risk_findings {
        uuid id PK
        uuid org_id FK
        uuid assessment_id FK "CASCADE"
        text source "rule | taxonomy | ai_suggested"
        uuid rule_id FK "nullable"
        uuid hazard_id FK "nullable"
        text title
        text description "LLM explanation, cited"
        jsonb why_flagged "rule code + conditions met"
        uuid_array job_activity_ids
        text potential_consequences
        smallint inherent_severity
        smallint inherent_likelihood
        smallint inherent_score
        text inherent_level
        smallint residual_severity "reviewer only, with reason"
        smallint residual_likelihood
        smallint residual_score
        text residual_level
        text residual_reason
        jsonb suggested_controls "labelled proposed, not approved"
        text evidence_strength "strong | some | none"
        text confidence "AI-suggested start at low"
        text review_status "pending | accepted | edited | rejected"
        uuid reviewed_by FK
        timestamptz reviewed_at
        text reviewer_note
    }
    finding_evidence {
        uuid id PK
        uuid org_id FK
        uuid finding_id FK "CASCADE"
        text evidence_type "incident | chunk"
        uuid incident_id FK "nullable"
        uuid chunk_id FK "nullable"
        real score
        text explanation "computed: e.g. same activity: confined-space entry"
    }
```

**Choices to note**
- **Taxonomy, rules and matrix are per organization** (copied from the YAML seeds when an org is created). The spec lets admins edit rules and the matrix, so an edit in org A must not change org B. A global taxonomy would be simpler, but it would make admin edits a cross-tenant problem.
- **Rule conditions are JSONB data** that mirror the spec's YAML (`activities_all`, `activities_any`, `same_zone`, `time_overlap`). Changing a rule never needs a code change (spec §7.2). Phase 6 added `any_other_activity` (ADR-049) and `controls_missing_any` (ADR-048).
- **`safety_controls`** (added in Phase 6, ADR-048): the safeguard checks a job can confirm. Rules fire when a listed check is missing; a job stores the ticked checks as `controls_in_place`.
- **`source` gains a third value, `taxonomy`,** for single-activity hazards (spec §7.4 step 2). These are deterministic, but they don't come from an interaction rule. The spec lists only `rule | ai_suggested`. Tell me if you'd rather fold these into `rule`.
- **Residual risk columns are reviewer-only.** The API refuses to let the LLM path write them (spec §7.3).
- **`finding_evidence`** points at exactly one of an incident or a chunk (`CHECK` that exactly one is non-null).

---

## 4. Assistant, feedback and audit (Phase 4, used throughout)

```mermaid
erDiagram
    users ||--o{ conversations : owns
    conversations ||--o{ messages : contains
    messages ||--o{ feedback : receives
    users ||--o{ audit_log : performed

    conversations {
        uuid id PK
        uuid org_id FK
        uuid user_id FK "private to its owner"
        text title
    }
    messages {
        uuid id PK
        uuid org_id FK
        uuid conversation_id FK "CASCADE"
        text role "user | assistant"
        text content
        text answer_status "answered | insufficient_evidence | error"
        jsonb citations "validated chunk ids + flags for removed ones"
        jsonb retrieved_chunk_ids "what the model saw (eval + debugging)"
        text provider
        text model
        int input_tokens
        int output_tokens
        numeric cost_usd
        int latency_ms
    }
    feedback {
        uuid id PK
        uuid org_id FK
        uuid message_id FK
        uuid user_id FK
        text rating "up | down"
        text comment
    }
    audit_log {
        uuid id PK
        uuid org_id FK
        uuid actor_id FK "nullable for system actions"
        text action "e.g. incident.corrected, finding.accepted"
        text entity_type
        uuid entity_id
        jsonb before
        jsonb after
        text request_id "links to the API log line"
        timestamptz created_at
    }
```

**Choices to note**
- **Conversations are private to their user** within the org, not shared org-wide.
- **`retrieved_chunk_ids`** is stored with every answer, so a bad answer can be traced to what the model was actually given. The grounding eval uses it too.
- **`audit_log.request_id`** joins an audit entry to the exact API request in the JSON logs.

---

## Build order

| Phase | Migration adds |
|---|---|
| 2 | `documents`, `document_chunks` (vector(384) + HNSW, tsvector + GIN) |
| 4 | `conversations`, `messages`, `feedback`, `audit_log` |
| 5 | `sites`, `incidents`, `incident_sources`, `incident_extractions`, `corrective_actions` |
| 6 | `activities`, `hazards`, `activity_hazards`, `safety_controls`, `risk_rules`, `risk_matrix_config`; GIN indexes on incident codes |
| 7 | `job_assessments`, `job_activities`, `risk_findings`, `finding_evidence` |
| After 9 | `chunk_windows` (migration 0014, ADR-093) |

One migration per phase keeps each one small and reviewable.
