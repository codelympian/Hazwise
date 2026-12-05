"""Render the README results tables from eval/results/published/*.json.

    python scripts/render_eval_table.py            # print markdown
    python scripts/render_eval_table.py --write    # also write eval/RESULTS.md

Standalone: standard library only, so it runs anywhere.
"""

import argparse
import json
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
}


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
    ]
    header = "| Metric | " + " | ".join(
        f"{reports[n]['config']['provider']} `{reports[n]['config']['model_strong']}`" for n in names
    ) + " |"
    lines = [header, "|---" * (len(names) + 1) + "|"]
    for label, cell in rows:
        lines.append(f"| {label} | " + " | ".join(cell(reports[n]["metrics"]) for n in names) + " |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    reports = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(PUBLISHED.glob("*.json"))]
    retrieval = {r["name"]: r for r in reports if r["kind"] == "retrieval"}
    models = {r["name"]: r for r in reports if r["kind"] == "models"}
    assistant = {r["name"]: r for r in reports if r["kind"] == "assistant"}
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
        parts += [
            "## HSE Assistant",
            "",
            f"{d['answerable']} answerable + {d['unanswerable']} unanswerable questions + {d['injection']} prompt-injection "
            f"questions, answered end to end by the production pipeline ({c['retrieval_mode']} retrieval, "
            f"{c['sources_per_answer']} sources per answer, prompt `{c['prompt_version']}`). Faithfulness and citation "
            f"support are graded claim by claim by an LLM judge (`{c['judge_model']}`, rubric `{c['judge_prompt_version']}`), "
            "so they carry the judge's own error. Citation validity is a deterministic check.",
            "",
            assistant_table(assistant),
            "",
        ]
    parts += [
        "> **Caveat:** the corpus and questions are synthetic and templated, so these numbers are likely optimistic "
        "compared with real-world HSE documents.",
        "",
    ]
    markdown = "\n".join(parts)
    print(markdown)
    if args.write:
        OUT.write_text(markdown, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
