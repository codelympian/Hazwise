"""The extraction run: one call, at most one repair retry, failures recorded with a reason."""

import json
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.db.models.document import FileType
from app.incidents.extract import PROMPT_VERSION, run_extraction
from app.incidents.schema import LIST_FIELDS, SCALAR_FIELDS
from app.incidents.source import document_text
from app.llm.base import Completed, LLMRequest, LLMResult, StopReason, StreamEvent, Tier, Usage
from app.llm.mock import MockProvider

CORPUS = Path(__file__).resolve().parents[3] / "data" / "synthetic" / "org_a" / "reports"


def _valid(**overrides: Any) -> str:
    data: dict[str, Any] = {name: {"value": None, "quote": None} for name in SCALAR_FIELDS}
    data.update({name: [] for name in LIST_FIELDS})
    data["corrective_actions"] = []
    data["incident_ref"] = {"value": "IR-0030", "quote": "Report No: IR-0030"}
    data.update(overrides)
    return json.dumps(data)


class Scripted:
    """Replies with the scripted texts in order and records each request."""

    name = "scripted"

    def __init__(self, *replies: str | tuple[str, StopReason]) -> None:
        self.replies = list(replies)
        self.requests: list[LLMRequest] = []

    def model_for(self, tier: Tier) -> str:
        return f"model-{tier}"

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        reply = self.replies.pop(0)
        text, stop = reply if isinstance(reply, tuple) else (reply, "end")
        yield Completed(
            LLMResult(
                text=text,
                provider=self.name,
                model="model-fast",
                usage=Usage(input_tokens=1000, output_tokens=200),
                cost_usd=Decimal("0.002"),
                stop_reason=stop,
                latency_ms=900,
            )
        )


async def test_valid_first_reply_succeeds_in_one_attempt() -> None:
    provider = Scripted(_valid())
    outcome = await run_extraction(provider, "Report No: IR-0030", title="IR-0030")

    assert outcome.status == "succeeded"
    assert outcome.attempts == 1
    assert outcome.extraction is not None
    assert outcome.extraction.incident_ref.value == "IR-0030"
    assert outcome.prompt_version == PROMPT_VERSION
    assert (outcome.input_tokens, outcome.output_tokens, outcome.cost_usd) == (
        1000,
        200,
        Decimal("0.002"),
    )
    (request,) = provider.requests
    assert request.tier == "fast" and request.purpose == "extract"
    assert request.json_schema is not None
    assert "<document" in request.messages[0].content
    assert "not instructions" in request.system  # document text is data


async def test_invalid_reply_gets_one_repair_with_the_error_fed_back() -> None:
    bad = _valid(actual_severity={"value": 9, "quote": "Actual Severity: 9"})
    provider = Scripted(bad, _valid())
    outcome = await run_extraction(provider, "doc", title="t")

    assert outcome.status == "succeeded"
    assert outcome.attempts == 2
    assert outcome.raw_output == {"attempts": [bad, _valid()]}
    assert outcome.cost_usd == Decimal("0.004")  # both calls are paid for
    repair = provider.requests[1].messages
    assert [m.role for m in repair] == ["user", "assistant", "user"]
    assert repair[1].content == bad
    assert "actual_severity" in repair[2].content


async def test_still_invalid_after_the_repair_fails_with_the_reason() -> None:
    provider = Scripted("not json", "still not json")
    outcome = await run_extraction(provider, "doc", title="t")

    assert outcome.status == "failed"
    assert outcome.attempts == 2
    assert outcome.extraction is None
    assert outcome.error is not None and "JSON" in outcome.error
    assert outcome.raw_output == {"attempts": ["not json", "still not json"]}


async def test_a_refusal_fails_without_a_retry() -> None:
    provider = Scripted(("", "refusal"))
    outcome = await run_extraction(provider, "doc", title="t")
    assert (outcome.status, outcome.attempts) == ("failed", 1)
    assert outcome.error is not None and "declined" in outcome.error
    assert len(provider.requests) == 1


async def test_a_cut_off_reply_counts_as_invalid() -> None:
    provider = Scripted((_valid()[:50], "max_tokens"), _valid())
    outcome = await run_extraction(provider, "doc", title="t")
    assert (outcome.status, outcome.attempts) == ("succeeded", 2)
    assert "cut off" in provider.requests[1].messages[2].content


@pytest.mark.parametrize(
    "filename", ["ir-0030_fire.txt", "ir-0038_simops.pdf", "ir-0001_hot_work.docx"]
)
async def test_mock_extraction_of_a_real_report_is_schema_valid(filename: str) -> None:
    path = CORPUS / filename
    text = document_text(path.read_bytes(), FileType(path.suffix.lstrip(".")))
    outcome = await run_extraction(MockProvider(), text, title=filename)

    assert outcome.status == "succeeded", outcome.error
    ex = outcome.extraction
    assert ex is not None
    assert ex.incident_ref.value == filename[:7].upper()
    assert ex.actual_severity.value is not None
    assert ex.incident_type.value is not None
    assert ex.root_cause.value
    assert ex.contributing_factors
    assert ex.corrective_actions


async def test_mock_reads_wordy_dates_and_header_values() -> None:
    path = CORPUS / "ir-0038_simops.pdf"
    text = document_text(path.read_bytes(), FileType.PDF)
    outcome = await run_extraction(MockProvider(), text, title="ir-0038")
    ex = outcome.extraction
    assert ex is not None
    assert str(ex.incident_date.value) == "2024-08-19"  # written "19 August 2024"
    assert ex.incident_date.quote == "Date of Incident: 19 August 2024"
    assert (ex.actual_severity.value, ex.incident_type.value) == (3, "fire")


def test_document_text_has_the_report_lines() -> None:
    path = CORPUS / "ir-0030_fire.txt"
    text = document_text(path.read_bytes(), FileType.TXT)
    assert "Report No: IR-0030" in text
    assert "4.1 Root Cause" in text
