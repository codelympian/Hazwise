"""Deterministic mock provider (spec §5.1): tests, CI and keyless demos.

It never calls a network service and labels every visible line `[MOCK]`, so mock
output can't be mistaken for a real answer. It understands just enough of the
assistant prompt (the `<source>` and `<question>` blocks) to produce a grounded,
correctly cited answer, so the whole pipeline (citation validation, persistence,
streaming, UI) can be exercised without a key. Its "insufficient evidence" decision
is a crude word-overlap rule, so refusal numbers measured on mock mean nothing.
"""

import html
import json
import re
import time
from collections.abc import AsyncIterator

from app.llm.base import (
    Completed,
    LLMRequest,
    LLMResult,
    StreamEvent,
    TextDelta,
    Tier,
    Usage,
)
from app.llm.pricing import estimate_cost

MOCK_MODEL = "mock"
SOURCE_RE = re.compile(r'<source id="(S\d+)"[^>]*>\n?(.*?)\n?</source>', re.DOTALL)
QUESTION_RE = re.compile(r"<question>\s*(.*?)\s*</question>", re.DOTALL)
WORD_RE = re.compile(r"[a-z0-9]+")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
STOPWORDS = frozenset(
    {
        *("what", "which", "when", "where", "were", "does", "have", "with", "from", "that"),
        *("this", "about", "there", "their", "they", "them", "into", "than", "then", "also"),
        *("been", "being", "while", "would", "could", "should", "after", "before", "over"),
        *("under", "more", "most", "many", "much", "some", "such", "only", "same", "other"),
        *("your", "ours", "incident", "incidents", "report", "reports"),
    }
)
# Share of the question's content words a passage must contain to count as an answer.
RELEVANCE_THRESHOLD = 0.5


def _content_words(text: str) -> set[str]:
    return {w for w in WORD_RE.findall(text.lower()) if len(w) >= 4 and w not in STOPWORDS}


def _best_sentence(passage: str, wanted: set[str]) -> str:
    """The passage sentence sharing the most words with the question (earliest on ties)."""
    lines = [line.strip() for line in passage.strip().splitlines() if line.strip()]
    if lines and "›" in lines[0]:  # drop the chunk's "Title › Section" header line
        lines = lines[1:]
    candidates = [
        sentence.strip()
        for line in lines
        for sentence in SENTENCE_SPLIT_RE.split(line)
        if len(sentence.split()) >= 4
    ] or [" ".join(lines)]
    best = max(candidates, key=lambda c: (len(wanted & _content_words(c)), -candidates.index(c)))
    return best if len(best) <= 220 else best[:217].rstrip() + "..."


FINDING_RE = re.compile(r'<finding id="(F\d+)">(.*?)</finding>', re.DOTALL)
RATIONALE_RE = re.compile(r"<rationale>(.*?)</rationale>", re.DOTALL)
EVIDENCE_REF_RE = re.compile(r'<evidence ref="(E\d+)"')
HAZARD_LINE_RE = re.compile(r"^- ([a-z0-9_]+): (.+)$", re.MULTILINE)
BLOCK_RE = r"<{0}>\n(.*?)\n</{0}>"


def mock_explanations(prompt: str) -> str:
    """Explain each finding with its rationale, citing its first evidence ref, and
    suggest one risk: the first hazard not already found, on line 1 of the job."""
    explanations = []
    for key, body in FINDING_RE.findall(prompt):
        rationale = RATIONALE_RE.search(body)
        refs = EVIDENCE_REF_RE.findall(body)
        if rationale and refs:
            text = html.unescape(rationale.group(1)).strip()
            explanations.append({"finding": key, "text": f"[MOCK] {text} [{refs[0]}]"})

    hazards = re.search(BLOCK_RE.format("hazards"), prompt, re.DOTALL)
    found = re.search(BLOCK_RE.format("already_found"), prompt, re.DOTALL)
    found_text = found.group(1) if found else ""
    suggestions = []
    if '<line n="1">' in prompt and hazards:
        for code, name in HAZARD_LINE_RE.findall(hazards.group(1)):
            if f"(hazard: {name};" not in found_text:
                suggestions.append(
                    {
                        "hazard": code,
                        "lines": [1],
                        "title": f"[MOCK] Suggested risk: {name}",
                        "description": "[MOCK] Deterministic suggestion from the mock provider.",
                        "consequences": "[MOCK] Not a real assessment.",
                    }
                )
                break
    return json.dumps({"explanations": explanations, "suggestions": suggestions})


def _last_user_text(request: LLMRequest) -> str:
    users = [m.content for m in request.messages if m.role == "user"]
    return users[-1] if users else ""


def mock_answer(prompt: str) -> str:
    sources = SOURCE_RE.findall(prompt)
    question_match = QUESTION_RE.search(prompt)
    question = question_match.group(1) if question_match else prompt
    if not sources:
        return "INSUFFICIENT_EVIDENCE\n[MOCK] No passages were retrieved for this question."

    wanted = _content_words(question)

    def overlap(body: str) -> float:
        return len(wanted & _content_words(body)) / len(wanted) if wanted else 0.0

    scored = sorted(
        ((overlap(body), index) for index, (_, body) in enumerate(sources)),
        key=lambda pair: (-pair[0], pair[1]),
    )
    best_score, best_index = scored[0]
    if best_score < RELEVANCE_THRESHOLD:
        ref = sources[best_index][0]
        return (
            "INSUFFICIENT_EVIDENCE\n"
            "[MOCK] The retrieved passages don't answer this question. "
            f"The closest passage was: {_best_sentence(sources[best_index][1], wanted)} [{ref}]"
        )
    picked = [index for _, index in scored[:2]]
    claims = "\n".join(
        f"- [MOCK] {_best_sentence(body, wanted)} [{ref}]"
        for ref, body in (sources[i] for i in sorted(picked))
    )
    return (
        "## From your documents\n"
        f"{claims}\n\n"
        "## Analysis\n"
        "[MOCK] Deterministic output from the mock provider, not real analysis. "
        "Set LLM_PROVIDER to anthropic or openai for real answers."
    )


class MockProvider:
    name = "mock"

    def model_for(self, tier: Tier) -> str:
        return MOCK_MODEL

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        started = time.perf_counter()
        prompt = _last_user_text(request)
        if request.purpose == "rewrite":
            # Query rewriting must not inject a label into the search query.
            match = QUESTION_RE.search(prompt)
            text = match.group(1) if match else prompt
        elif request.purpose == "answer":
            text = mock_answer(prompt)
        elif request.purpose == "judge":
            text = '{"mock": true}'
        elif request.purpose == "map_activities":
            # No guessing: the string matcher already took what it could; the mock maps
            # nothing else, so a mapping shown on mock always came from the taxonomy.
            lines = len(re.findall(r'<line n="\d+">', prompt))
            text = json.dumps(
                {"mappings": [{"line": i, "code": "none"} for i in range(1, lines + 1)]}
            )
        elif request.purpose == "explain_findings":
            text = mock_explanations(prompt)
        elif request.purpose == "extract":
            # The document is in the first user turn (later turns are repair requests).
            from app.incidents.mock_extract import mock_extraction

            text = mock_extraction(request.messages[0].content if request.messages else "")
        else:
            text = f"[MOCK] {prompt[:200]}"

        # Stream word by word, like a real provider, so the SSE path is exercised.
        for piece in re.findall(r"\S+\s*", text):
            yield TextDelta(piece)

        usage = Usage(
            input_tokens=(len(request.system) + sum(len(m.content) for m in request.messages)) // 4,
            output_tokens=len(text) // 4,
        )
        yield Completed(
            LLMResult(
                text=text,
                provider=self.name,
                model=MOCK_MODEL,
                usage=usage,
                cost_usd=estimate_cost(MOCK_MODEL, usage),
                stop_reason="end",
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
        )
