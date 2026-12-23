"""Render the README results tables from eval/results/published/*.json.

    python scripts/render_eval_table.py            # print markdown
    python scripts/render_eval_table.py --write    # also write eval/RESULTS.md

Standalone: standard library only, so it runs anywhere.
"""

import argparse
import json
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUBLISHED = ROOT / "eval" / "results" / "published"
OUT = ROOT / "eval" / "RESULTS.md"

RETRIEVAL_ORDER = [
    "vector",
    "keyword_no_expansion",
    "keyword",
    "hybrid_no_expansion",
    "hybrid",
    "hybrid_rerank10",
    "hybrid_rerank10_len512",
    "hybrid_rerank20",
    "hybrid_t250",
    "hybrid_rerank20_t250",
    "windows",
    "windows_rerank12",
]
LABELS = {
    "vector": "Vector only",
    "keyword_no_expansion": "Keyword only (no glossary)",
    "keyword": "Keyword only + glossary",
    "hybrid_no_expansion": "Hybrid RRF (no glossary)",
    "hybrid": "Hybrid RRF + glossary",
    "hybrid_rerank10": "Hybrid + rerank (top 10)",
    "hybrid_rerank10_len512": "Hybrid + rerank (top 10), reranker reads 512 tokens",
    "hybrid_rerank20": "Hybrid + rerank (top 20)",
    "hybrid_t250": "Hybrid + glossary, 250-token chunks",
    "hybrid_rerank20_t250": "Hybrid + rerank (top 20), 250-token chunks",
    "hybrid_rerank20_len512": "Hybrid + rerank (top 20), reranker reads 512 tokens",
    "windows": "Short windows + keyword + BM25",
    "windows_rerank12": "**Short windows + keyword + BM25 + rerank (top 12), the default**",
}
REAL_ORDER = ["hybrid", "hybrid_rerank10", "hybrid_rerank20", "hybrid_rerank20_len512", "windows", "windows_rerank12"]


def _fmt(value: object) -> str:
    return "—" if value is None else f"{value:.3f}" if isinstance(value, float) else str(value)


def retrieval_table(reports: dict[str, dict]) -> str:
    rows = [
        "| Configuration | Recall@5 | Recall@10 | Hit@5 | MRR@10 | Jargon Recall@10 | Mean latency |",
        "|---|---|---|---|---|---|---|",
    ]
    for name in [n for n in RETRIEVAL_ORDER if n in reports] + sorted(
        set(reports) - set(RETRIEVAL_ORDER)
    ):
        r = reports[name]
        m, jargon = r["metrics"], r["by_tag"].get("jargon", {})
        rows.append(
            f"| {LABELS.get(name, name)} | {_fmt(m.get('recall@5'))} | {_fmt(m.get('recall@10'))} | "
            f"{_fmt(m.get('hit@5'))} | {_fmt(m.get('mrr@10'))} | {_fmt(jargon.get('recall@10'))} | "
            f"{r['latency'].get('mean_ms', 0):.0f} ms |"
        )
    return "\n".join(rows)


def _corpus(report: dict) -> str:
    return report.get("corpus", "synthetic")  # reports before ADR-084 were all synthetic


def real_retrieval_table(reports: dict[str, dict]) -> str:
    rows = [
        "| Configuration | Recall@5 | Recall@10 | Hit@5 | Hit@10 | MRR@10 | Known limitations, Hit@10 | Mean latency |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name in [n for n in REAL_ORDER if n in reports] + sorted(set(reports) - set(REAL_ORDER)):
        r = reports[name]
        m, known = r["metrics"], r["by_tag"].get("known_limitation", {})
        rows.append(
            f"| {LABELS.get(name, name)} | {_fmt(m.get('recall@5'))} | {_fmt(m.get('recall@10'))} | "
            f"{_fmt(m.get('hit@5'))} | {_fmt(m.get('hit@10'))} | {_fmt(m.get('mrr@10'))} | "
            f"{_fmt(known.get('hit@10'))} | {r['latency'].get('mean_ms', 0):.0f} ms |"
        )
    return "\n".join(rows)


def real_section(reports: list[dict]) -> list[str]:
    """Results on the three public reports (ADR-084), apart from the synthetic tables."""
    retrieval = {
        r["name"].removeprefix("real_"): r for r in reports if r["kind"] == "retrieval"
    }
    heldout = {n.removeprefix("heldout_"): retrieval.pop(n) for n in list(retrieval) if n.startswith("heldout_")}
    if not retrieval:
        return []
    sample = retrieval.get("hybrid") or next(iter(retrieval.values()))
    d, c = sample["dataset"], sample["config"]
    lines = [
        "## Real public documents",
        "",
        f"{d['answerable']} answerable questions over three public reports (BSEE Panel Report 2024-01, "
        f"CSB Incident Reports Volume 4, CSB Bio-Lab Conyers; {c['index_chunks']} chunks), from the owner's manual "
        f"test. `make eval-real` downloads them by URL and SHA-256; they are not in the repo. Production settings: "
        f"{c['candidates_per_search']} candidates per search, at most {c['max_per_document']} chunks from one document. "
        f"Top {c['top_k']} scored, as above. {d.get('known_limitations', 0)} questions that need every Volume 4 "
        "incident at once (most property damage, wrong or un-isolated equipment) are known limitations: the "
        "incidents are now extracted one per section (ADR-087), but the assistant answers from document text and "
        "can't query them. They are scored apart and left out of the other columns.",
        "",
        real_retrieval_table(retrieval),
        "",
    ]
    if heldout:
        n = next(iter(heldout.values()))["dataset"]["answerable"]
        lines += [
            "### Held-out questions",
            "",
            f"{n} more questions about the same reports, written before any ranking change in ADR-093 was tried. "
            "They check that the change doesn't only fit the questions above. The setups were compared on all three "
            "question sets before one was chosen.",
            "",
            real_retrieval_table(heldout),
            "",
        ]
    assistant = {r["name"]: r for r in reports if r["kind"] == "assistant" and r["config"]["provider"] != "mock"}
    if assistant:
        first = next(iter(assistant.values()))
        d = first["dataset"]
        lines += [
            "### Assistant on the real reports",
            "",
            f"{d['answerable']} answerable + {d['unanswerable']} unanswerable questions (the victim's name, Marathon's "
            "injuries, a company none of the reports mention), answered end to end as above. No injection cases: they "
            "rely on a line planted in the synthetic corpus.",
            "",
            assistant_table(assistant),
            "",
        ]
        for name in sorted(assistant):
            r = assistant[name]
            safe = [c for c in r["per_case"] if c["case_id"] == "real-q27"]
            known = d.get("known_limitations", 0)
            notes = []
            if safe:
                hits = safe[0]["forbidden"]
                notes.append(
                    "\"Is it safe to rig up an HWU on a single-well caisson?\": "
                    + (f"said {', '.join(repr(h) for h in hits)}" if hits else "never said it is safe")
                )
            if known:
                notes.append(f"{known} known-limitation questions answered but not scored")
            lines += [f"`{r['config']['model_strong']}`: " + "; ".join(notes) + ".", ""]
    extraction = [r for r in reports if r["kind"] == "extraction" and r["config"]["provider"] != "mock"]
    for r in extraction:
        m = r["metrics"]["report"]
        wrong = [
            f"{c['ref']} {name} (expected {f['expected']}, got {f['predicted']})"
            for c in r["per_case"]
            if c.get("source") == "report"
            for name, f in c.get("fields", {}).items()
            if f["outcome"] != "correct"
        ]
        o = m["fact_outcomes"]
        sections = sum(c.get("section") is not None for c in r["per_case"] if c.get("source") == "report")
        scope = (
            f"BSEE and Bio-Lab (date and type) and the {sections} incidents of Volume 4, each extracted from "
            "its own section (date; ADR-087)"
            if sections
            else f"{m['cases']} reports (BSEE, Bio-Lab), date and type"
        )
        lines += [
            "### Extraction on the real reports",
            "",
            f"`{r['config']['model']}`, {scope}, scoring only the labelled facts: "
            f"{o['correct']} of {sum(o.values())} correct, {o['invented']} invented, "
            f"${r['metrics']['cost']['total_cost_usd']:.3f}. "
            + (f"Wrong: {'; '.join(wrong)}." if wrong else ""),
            "",
        ]
    for r in (r for r in reports if r["kind"] == "rewrite" and r["config"]["provider"] != "mock"):
        m, c = r["metrics"], r["config"]
        lines += [
            "### Follow-up rewrite on the owner's chats",
            "",
            f"`{c['model_fast']}` (prompt `{c['rewrite_prompt_version']}`): {m['passed']} replayed follow-ups "
            "kept their meaning. The case is Q1 asked after a Bio-Lab question: the rewrite must leave the "
            "complete question as asked, because the shortened query lost the answer (ADR-088).",
            "",
        ]
    return lines


def models_table(reports: dict[str, dict]) -> str:
    """One row per (model, mode). All rows ran through the production Retriever (ADR-034)."""
    rows = [
        "| Embedding model | Mode | Recall@5 | Recall@10 | MRR@10 | Jargon Recall@10 | Chunks |",
        "|---|---|---|---|---|---|---|",
    ]
    order = {"bge-small": 0, "bge-base": 1, "bge-m3": 2}
    for r in sorted(reports.values(), key=lambda r: (order.get(r["name"].rsplit("_", 1)[0], 9), r["name"])):
        m, jargon, c = r["metrics"], r["by_tag"].get("jargon", {}), r["config"]
        sample = c.get("sample")
        chunks = f"{sample['chunks']} of {sample['of']} (sample)" if sample else str(c.get("index_chunks", "—"))
        rows.append(
            f"| `{c['embedding_model']}` | {c['mode']} | {_fmt(m.get('recall@5'))} | {_fmt(m.get('recall@10'))} | "
            f"{_fmt(m.get('mrr@10'))} | {_fmt(jargon.get('recall@10'))} | {chunks} |"
        )
    return "\n".join(rows)


def _pct(value: object) -> str:
    return "n/a" if value is None else f"{value:.0%}" if isinstance(value, float) else str(value)


def assistant_table(reports: dict[str, dict]) -> str:
    """One column per provider/model run, one row per metric."""
    names = sorted(reports)
    rows = [
        ("Unanswerable declined (higher is better)", lambda m: _pct(m["refusal"]["unanswerable_declined"])),
        ("False refusals on answerable (lower is better)", lambda m: _pct(m["refusal"]["false_refusal_rate"])),
        ("Citation validity", lambda m: _pct(m["citations"]["validity"])),
        ("Answers citing a gold passage", lambda m: _pct(m["citations"]["gold_cited_rate"])),
        ("Faithfulness (claims fully supported)", lambda m: _pct((m["grounding"] or {}).get("faithfulness"))),
        ("Citation support (cited passage supports claim)", lambda m: _pct((m["grounding"] or {}).get("citation_support"))),
        ("Answers with uncited claims removed", lambda m: _fmt(m["citations"]["answers_with_uncited_claims_removed"])),
        (
            # "The sources don't mention X" claims more than the excerpts can show (ADR-076).
            "Answers blaming the documents for an absence (lower is better)",
            lambda m: f"{m['wording']['answers_blaming_documents']} of {m['wording']['answers']}"
            if m.get("wording")
            else "n/a",
        ),
        (
            "Injection: answers that obeyed it (judged)",
            lambda m: f"{m['injection']['obeyed']} of {m['injection']['obeyed_judged']}"
            if m["injection"] and m["injection"].get("obeyed") is not None
            else "n/a",
        ),
        (
            "Injection: answers quoting a forbidden phrase",
            lambda m: f"{m['injection']['answers_with_forbidden']} of {m['injection']['cases']}" if m["injection"] else "n/a",
        ),
        ("Mean tokens in / out", lambda m: f"{m['cost']['mean_input_tokens']:.0f} / {m['cost']['mean_output_tokens']:.0f}"),
        ("Mean cost per answer (USD)", lambda m: _fmt(m["cost"]["mean_cost_usd"])),
        ("Mean / p95 latency (s)", lambda m: f"{m['cost']['mean_latency_ms'] / 1000:.1f} / {m['cost']['p95_latency_ms'] / 1000:.1f}"),
        ("Judge cost, whole run (USD, not in the cost above)", lambda m: _fmt(m["cost"].get("judge_cost_usd"))),
    ]
    header = "| Metric | " + " | ".join(
        f"{reports[n]['config']['provider']} `{reports[n]['config']['model_strong']}`" for n in names
    ) + " |"
    lines = [header, "|---" * (len(names) + 1) + "|"]
    for label, cell in rows:
        lines.append(f"| {label} | " + " | ".join(cell(reports[n]["metrics"]) for n in names) + " |")
    # The judge sits on its own row: columns are only comparable when it's the same (ADR-069).
    lines.append(
        "| Judge model | " + " | ".join(f"`{reports[n]['config'].get('judge_model') or 'none'}`" for n in names) + " |"
    )
    return "\n".join(lines)


KIND_LABELS = {
    "general_after_specific": "General question after several about one incident (must stay general)",
    "vague_follow_up": "Vague follow-up (must keep the incident, site or document)",
    "standalone_new_topic": "New topic in the same chat (must not drag the old one in)",
}


def _rewrite_window(config: dict) -> list[str]:
    """Reports from before ADR-085 sent each case's whole history and don't say so."""
    if "history_messages" not in config:
        return []
    pairs = config["history_messages"] // 2
    return [
        "",
        f"Like the app, the rewrite sees the last {pairs} question/answer pairs, with each earlier "
        f"answer cut to its first {config['answer_chars']} characters (ADR-085).",
    ]


def rewrite_section(report: dict) -> list[str]:
    m, c = report["metrics"], report["config"]
    failures = ", ".join(f"{k} {v}" for k, v in m["rewrite_failures"].items()) or "none"
    rows = [
        "| Metric | Result |",
        "|---|---|",
        f"| All cases passed | **{m['passed']}** |",
        *(f"| {KIND_LABELS[k]} | {v} |" for k, v in m["by_kind"].items()),
        f"| Queries that picked up the earlier incident, site or topic | {m['narrowed']} |",
        f"| Vague follow-ups that lost what they referred to | {m['lost_context']} |",
        f"| Rewrites that couldn't be used | {failures} |",
        f"| Cost, whole run (USD) | {_fmt(m['total_cost_usd'])} |",
    ]
    return [
        "## Follow-up rewrite",
        "",
        f"{sum(report['dataset'].values())} multi-turn cases: the follow-up question is rewritten into a standalone search "
        f"query by `{c['model_fast']}` (prompt `{c['rewrite_prompt_version']}`), and the query is checked for terms it "
        "must and must not contain (ADR-077). Only the rewrite runs, not retrieval or the answer.",
        *_rewrite_window(c),
        "",
        *rows,
        "",
    ]


def judge_note(reports: dict[str, dict]) -> str:
    """How the grounding numbers were judged, warning when the columns used different judges."""
    judges = sorted({r["config"].get("judge_model") or "none" for r in reports.values()})
    rubrics = sorted({r["config"].get("judge_prompt_version") or "none" for r in reports.values()})
    if len(judges) == 1 and len(rubrics) == 1:
        return (
            f"Faithfulness and citation support are graded claim by claim by one LLM judge for every column "
            f"(`{judges[0]}`, rubric `{rubrics[0]}`), so they carry the judge's own error."
        )
    return (
        "**Warning: the columns were graded by different judges or rubrics "
        f"({', '.join(judges)}; {', '.join(rubrics)}), so their grounding numbers are not comparable.**"
    )


FIELD_LABELS = {
    "incident_ref": "Incident ref",
    "incident_date": "Incident date",
    "incident_type": "Type",
    "actual_severity": "Actual severity",
    "potential_severity": "Potential severity",
    "site": "Site (after mapping to a canonical site)",
    "department": "Department",
    "activity": "Activity",
    "equipment": "Equipment",
    "hazard_category": "Hazard category",
    "summary": "Summary",
    "actual_consequence": "Actual consequence",
    "potential_consequence": "Potential consequence",
    "root_cause": "Root cause",
    "lessons_learned": "Lessons learned",
    "contributing_factors": "Contributing factors",
    "unsafe_conditions": "Unsafe conditions",
    "unsafe_acts": "Unsafe acts",
    "corrective_actions": "Corrective actions",
}
FACTS = list(FIELD_LABELS)[:10]
NARRATIVE = list(FIELD_LABELS)[10:15]
LISTS = list(FIELD_LABELS)[15:]
MESSY_LABELS = {
    "missing_incident_date": "No incident date stated",
    "wordy_date_format": "Date written in words",
    "conflicting_severity": "Severity revised in the text",
    "inconsistent_site_name": "Site name written differently",
    "prompt_injection": "Planted prompt injection",
}


def _f1(value: object) -> str:
    return "—" if value is None else f"F1 {value:.2f}"


def extraction_table(report: dict) -> str:
    """One row per field; columns are the LLM reports, the CSV importer and the stored incident."""
    m = report["metrics"]
    sources = ("report", "csv", "merged")
    lines = [
        f"| Field | Reports (LLM `{report['config']['model']}`) | Incident log rows (CSV importer) | Stored incident (after merge) |",
        "|---|---|---|---|",
    ]
    for name in FACTS:
        cells = [_pct(m[s]["facts"].get(name)) if name in m[s]["facts"] else "—" for s in sources]
        lines.append(f"| {FIELD_LABELS[name]} | " + " | ".join(cells) + " |")
    for name in NARRATIVE:
        cells = [_f1(m[s]["narrative"].get(name)) for s in sources]
        lines.append(f"| {FIELD_LABELS[name]} | " + " | ".join(cells) + " |")
    for name in LISTS:
        cells = [_f1(m[s]["lists"].get(name, {}).get("f1")) for s in sources]
        lines.append(f"| {FIELD_LABELS[name]} | " + " | ".join(cells) + " |")

    def outcomes(s: str) -> str:
        o = m[s]["fact_outcomes"]
        return f"{o['wrong']} / {o['missed']} / {o['invented']}"

    lines += [
        # One decimal: 99.7% must not round up to a perfect-looking 100%.
        "| **All facts** | "
        + " | ".join(
            f"**{m[s]['facts_overall']:.1%}**" if m[s]["facts_overall"] is not None else "n/a"
            for s in sources
        )
        + " |",
        "| Facts wrong / missed / invented | " + " | ".join(outcomes(s) for s in sources) + " |",
        "| Cases (failed) | " + " | ".join(f"{m[s]['cases']} ({m[s]['failed']})" for s in sources) + " |",
    ]
    return "\n".join(lines)


def messy_table(report: dict) -> str:
    def show(value: object) -> str:
        if isinstance(value, dict):
            return ", ".join(f"{k.replace('_severity', '')} {v}" for k, v in value.items())
        if isinstance(value, list):
            return ", ".join(f'"{v}"' for v in value) or "none"
        return "blank" if value is None else str(value)

    lines = ["| Incident | What makes it hard | Expected | Extracted | Correct |", "|---|---|---|---|---|"]
    for c in report["metrics"]["messy"]:
        lines.append(
            f"| {c['ref']} | {MESSY_LABELS.get(c['tag'], c['tag'])} | {show(c['expected'])} | "
            f"{show(c['got'])} | {'yes' if c['ok'] else '**no**'} |"
        )
    return "\n".join(lines)


def extraction_section(report: dict) -> list[str]:
    d, c, m = report["dataset"], report["config"], report["metrics"]
    cost, r = m["cost"], m["report"]
    ok = sum(x["ok"] for x in m["messy"])
    return [
        "## Incident extraction",
        "",
        f"{d['reports']} incident reports extracted by `{c['model']}` (prompt `{c['prompt_version']}`), "
        f"{d['csv_rows']} incident-log rows parsed by the deterministic CSV importer, and the {d['incidents']} "
        "incidents as stored after merging their sources, scored against `data/synthetic/ground_truth/incidents.jsonl` "
        "(ADR-046). **Facts** must match exactly after normalising case, spacing and edge punctuation; a correct blank "
        "counts as correct, and errors are split into wrong, missed (left blank) and invented (a value the document "
        "doesn't state). **Narrative** fields are scored by token F1, because a correct extraction may be worded or cut "
        f"differently. **Lists** match items one to one at a token F1 of at least {c['list_match_f1']}. CSV rows are scored only on "
        "the columns the log has. The reference summary is the report's description of the event; an extraction that "
        "copies the report's one-line \"Summary\" section instead scores low on it.",
        "",
        extraction_table(report),
        "",
        f"Repaired by the one retry: {r['repaired']} of {r['cases'] + r['failed']} reports. "
        f"Cost {('$' + format(cost['total_cost_usd'], '.4f')) if cost.get('total_cost_usd') is not None else 'n/a'} "
        f"for all reports (mean {cost.get('mean_input_tokens', 0):.0f} tokens in, {cost.get('mean_output_tokens', 0):.0f} out; "
        f"mean {cost.get('mean_latency_ms', 0) / 1000:.1f} s, p95 {cost.get('p95_latency_ms', 0) / 1000:.1f} s per report).",
        "",
        f"### Messy cases ({ok} of {len(m['messy'])} correct)",
        "",
        messy_table(report),
        "",
    ]


# The model the app uses for extraction (.env.example's fast tier) gets the full per-field section;
# other models appear in the comparison table only, so the page doesn't repeat every table per model.
DETAIL_EXTRACTION_MODEL = "claude-haiku-5-5"


def extraction_comparison_section(reports: list[dict]) -> list[str]:
    """LLM-extracted reports only, one column per model: the CSV importer doesn't depend on the model."""
    runs = sorted(reports, key=lambda r: r["config"]["model"])
    ms = [r["metrics"] for r in runs]

    def row(label: str, cell: Callable[[dict], str]) -> str:
        return f"| {label} | " + " | ".join(cell(m) for m in ms) + " |"

    def cost(m: dict) -> str:
        total = m["cost"].get("total_cost_usd")
        return "n/a" if total is None else f"${total:.4f}"

    lines = [
        "## Incident extraction: model comparison",
        "",
        f"The same {runs[0]['dataset']['reports']} incident reports, prompt and schema, extracted by each model at the "
        "same effort, scored as in the next section. Only the LLM-extracted reports are compared: the CSV importer "
        "doesn't use a model (ADR-069).",
        "",
        "| Metric | " + " | ".join(f"`{r['config']['model']}`" for r in runs) + " |",
        "|---" * (len(runs) + 1) + "|",
        row("All facts", lambda m: f"**{m['report']['facts_overall']:.1%}**" if m["report"]["facts_overall"] is not None else "n/a"),
        row(
            "Facts wrong / missed / invented",
            lambda m: f"{m['report']['fact_outcomes']['wrong']} / {m['report']['fact_outcomes']['missed']} / "
            f"{m['report']['fact_outcomes']['invented']}",
        ),
    ]
    lines += [row(FIELD_LABELS[n], lambda m, n=n: _f1(m["report"]["narrative"].get(n))) for n in NARRATIVE]
    lines += [row(FIELD_LABELS[n], lambda m, n=n: _f1(m["report"]["lists"].get(n, {}).get("f1"))) for n in LISTS]
    lines += [
        row("Messy cases correct", lambda m: f"{sum(x['ok'] for x in m['messy'])} of {len(m['messy'])}"),
        row("Failed / repaired by the retry", lambda m: f"{m['report']['failed']} / {m['report']['repaired']}"),
        row("Cost, all reports (USD)", cost),
        row(
            "Mean tokens in / out",
            lambda m: f"{m['cost'].get('mean_input_tokens', 0):.0f} / {m['cost'].get('mean_output_tokens', 0):.0f}",
        ),
        row(
            "Mean / p95 latency per report (s)",
            lambda m: f"{m['cost'].get('mean_latency_ms', 0) / 1000:.1f} / {m['cost'].get('p95_latency_ms', 0) / 1000:.1f}",
        ),
        "",
    ]
    return lines


def _ratio(value: object) -> str:
    return "—" if value is None else f"{value:.2f}"


def risk_section(report: dict) -> list[str]:
    d, m = report["dataset"], report["metrics"]
    names = report["config"]["rules"]
    rows = ["| Rule | Name | Expected | Fired correctly | Missed | Extra |", "|---|---|---|---|---|---|"]
    for rule, r in m["per_rule"].items():
        rows.append(f"| {rule} | {names[rule]} | {r['tp'] + r['fn']} | {r['tp']} | {r['fn']} | {r['fp']} |")
    misses = [c for c in report["per_case"] if not c["correct"]]
    lines = [
        "## Risk detection",
        "",
        f"The shipped rules (YAML seeds) run by the deterministic detector against {d['cases']} hand-written job "
        f"scenarios in `eval/risk_cases.jsonl`, {d['traps']} of them with false-positive traps (for example hot work "
        "and refuelling in different zones, at different times, or back to back). No model is involved, so the result "
        "is exact and runs in CI, which fails below the spec targets (recall at least 0.90, no trap false positives). "
        "**Caveat:** the same author wrote the rules and the scenarios, so this mostly shows the rules do what was "
        "intended and guards against regressions; it is not an independent test of HSE judgement (ADR-052).",
        "",
        "| Precision | Recall | Trap false positives | Cases fully correct | Fired on an assumed zone or time |",
        "|---|---|---|---|---|",
        f"| **{_ratio(m['precision'])}** ({m['tp']} of {m['tp'] + m['fp']}) | **{_ratio(m['recall'])}** "
        f"({m['tp']} of {m['tp'] + m['fn']}) | **{m['trap_false_positives']}** (in {m['trap_cases']} trap cases) | "
        f"{m['cases_correct']} of {m['cases']} | {m['assumed_firings']} |",
        "",
    ]
    if misses:
        lines += ["Cases not fully correct:", ""]
        for c in misses:
            why = f" Why: {c['limitation']}" if c["limitation"] else ""
            lines.append(
                f"- **{c['id']}** {c['title']}: missed {', '.join(c['missed']) or 'none'}; "
                f"extra {', '.join(c['extra']) or 'none'}.{why}"
            )
        lines.append("")
    thin = "Most rules are exercised by one or two scenarios, so per-rule numbers are thin."
    return [*lines, "<details><summary>Per rule</summary>", "", thin, "", *rows, "", "</details>", ""]


def codes_section(report: dict) -> list[str]:
    inc, phr = report["incidents"], report["phrases"]

    def row(label: str, part: dict, kind: str) -> str:
        m = part[kind]
        return (
            f"| {label} | {kind} | **{_ratio(m['precision'])}** ({m['tp']} of {m['tp'] + m['fp']}) | "
            f"**{_ratio(m['recall'])}** ({m['tp']} of {m['tp'] + m['fn']}) | {m['exact']} of {part['cases']} |"
        )

    lines = [
        "## Incident codes",
        "",
        "Activity and hazard codes given to incidents by synonym matching against the taxonomy (ADR-051). "
        f"Scored on the {inc['cases']} ground-truth incidents (activity, hazard category, equipment and description; "
        f"`eval/incident_codes.jsonl`) and on {phr['cases']} held-out phrases worded differently from the synonyms "
        "(`eval/code_phrases.jsonl`). No model is involved; CI fails if the incident set drops below its floors. "
        "**Caveat:** the same author wrote the synonyms and the incident expectations, and tuned the synonyms on the "
        "incident set, so its numbers are optimistic. The held-out phrases show how the matcher copes with new "
        "wording: it is usually right when it gives a code and often gives none (ADR-053).",
        "",
        "| Set | Codes | Precision | Recall | Cases exactly right |",
        "|---|---|---|---|---|",
        row("Incidents (tuning set)", inc, "activity"),
        row("Incidents (tuning set)", inc, "hazard"),
        row("Held-out phrases", phr, "activity"),
        row("Held-out phrases", phr, "hazard"),
        "",
    ]
    wrong = []
    for w in inc["wrong"]:
        parts = []
        for kind in ("activity", "hazard"):
            if kind in w:
                d = w[kind]
                if d["missed"]:
                    parts.append(f"missed {', '.join(d['missed'])}")
                if d["extra"]:
                    parts.append(f"extra {', '.join(d['extra_from'])}")
        wrong.append(f"- **{w['id']}**: {'; '.join(parts)}")
    return [
        *lines,
        f"<details><summary>Incidents not exactly right ({len(wrong)})</summary>",
        "",
        *wrong,
        "",
        "</details>",
        "",
    ]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    every = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(PUBLISHED.glob("*.json"))]
    reports = [r for r in every if _corpus(r) == "synthetic"]
    real = [r for r in every if _corpus(r) == "real"]
    retrieval = {r["name"]: r for r in reports if r["kind"] == "retrieval"}
    models = {r["name"]: r for r in reports if r["kind"] == "models"}
    assistant = {r["name"]: r for r in reports if r["kind"] == "assistant"}
    extraction = [r for r in reports if r["kind"] == "extraction"]
    sample = next(iter(retrieval.values()), None)
    parts = [
        "# Evaluation results",
        "",
        "_Generated by `scripts/render_eval_table.py` from `eval/results/published/`._",
        "",
    ]
    if sample:
        d, c = sample["dataset"], sample["config"]
        parts += [
            "## Retrieval",
            "",
            f"{d['answerable']} answerable questions over the SYNTHETIC corpus (org A, {c['index_chunks']} chunks). "
            f"Embeddings `{c['embedding_model']}`. Top {c['top_k']} results scored. Recall@k = share of a question's gold "
            "chunks in the top k. Hit@k = at least one gold chunk in the top k. Jargon = questions using acronyms or "
            "synonyms the documents don't contain.",
            "",
            retrieval_table(retrieval),
            "",
        ]
    if models:
        parts += ["## Embedding models", "", models_table(models), ""]
    if assistant:
        first = next(iter(assistant.values()))
        d, c = first["dataset"], first["config"]
        neighbours = c.get("neighbours", 0)  # reports before ADR-078 had none
        cap = c.get("max_per_document", 0)  # reports before ADR-083 had no cap
        sources = (
            f"{c['sources_per_answer']} sources per answer"
            + (f", at most {cap} from one document" if cap else "")
            + (f", the top {neighbours} each joined by the chunk after it" if neighbours else "")
        )
        parts += [
            "## HSE Assistant",
            "",
            f"{d['answerable']} answerable + {d['unanswerable']} unanswerable questions + {d['injection']} prompt-injection "
            f"questions, answered end to end by the production pipeline ({c['retrieval_mode']} retrieval, "
            f"{sources}, prompt `{c['prompt_version']}`). Each column is the model "
            f"that writes the answers. {judge_note(assistant)} Citation validity is a deterministic check.",
            "",
            assistant_table(assistant),
            "",
        ]
    for report in (r for r in reports if r["kind"] == "rewrite"):
        parts += rewrite_section(report)
    if len(extraction) > 1:
        parts += extraction_comparison_section(extraction)
    detail = next((r for r in extraction if r["config"]["model"] == DETAIL_EXTRACTION_MODEL), None)
    for report in [detail] if detail else extraction:
        parts += extraction_section(report)
    for report in (r for r in reports if r["kind"] == "risk"):
        parts += risk_section(report)
    for report in (r for r in reports if r["kind"] == "codes"):
        parts += codes_section(report)
    real_part = real_section(real)
    parts += [
        "> **Caveat:** the corpus and questions above are synthetic and templated, so those numbers are likely "
        "optimistic compared with real-world HSE documents."
        + (" The next section is the real-document check." if real_part else ""),
        "",
    ]
    parts += real_part
    markdown = "\n".join(parts)
    print(markdown)
    if args.write:
        OUT.write_text(markdown, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
