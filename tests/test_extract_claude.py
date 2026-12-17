from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from pydantic import ValidationError

from docextract.extract.claude import (
    DEFAULT_MODEL,
    SYSTEM_PROMPT,
    AuthenticationFailed,
    ClaudeExtractor,
    public_error,
)
from docextract.schema import Receipt


class FakeMessages:
    def __init__(self, outcomes: list) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict] = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeClient:
    def __init__(self, outcomes: list) -> None:
        self.messages = FakeMessages(outcomes)


def message(receipt: Receipt | None, stop_reason: str = "end_turn"):
    return SimpleNamespace(
        parsed_output=receipt,
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=12, output_tokens=4),
    )


def extractor(outcomes: list, sleeper=None) -> tuple[ClaudeExtractor, FakeClient]:
    client = FakeClient(outcomes)
    return ClaudeExtractor(client=client, sleeper=sleeper or (lambda _seconds: None)), client


def test_extract_returns_a_validated_receipt_and_sends_the_schema():
    found = Receipt(company="Acme", date="05/02/2018", total="RM 9")
    engine, client = extractor([message(found)])

    extraction = engine.extract("DATE: 05/02/2018\nTOTAL RM 9.00")

    assert extraction.error is None
    assert extraction.receipt == Receipt(company="Acme", date="2018-02-05", total="9.00")
    assert extraction.input_tokens == 12
    assert extraction.output_tokens == 4
    call = client.messages.calls[0]
    assert call["output_format"] is Receipt
    assert call["model"] == DEFAULT_MODEL
    assert call["system"] == SYSTEM_PROMPT
    assert "05/02/2018" in call["messages"][0]["content"]
    assert "sk-ant-" not in SYSTEM_PROMPT


def test_blank_text_does_not_call_the_model():
    engine, client = extractor([AssertionError("should not be called")])

    extraction = engine.extract("  \n")

    assert extraction.receipt == Receipt()
    assert extraction.error is None
    assert client.messages.calls == []


def test_null_fields_stay_null():
    engine, _client = extractor([message(Receipt(company="Acme"))])

    extraction = engine.extract("ACME")

    assert extraction.receipt is not None
    assert extraction.receipt.company == "Acme"
    assert extraction.receipt.date is None
    assert extraction.receipt.total is None


def test_invalid_output_is_an_error_not_an_exception():
    try:
        Receipt(date="not-a-date")
    except ValidationError as exc:
        invalid = exc
    engine, client = extractor([invalid])

    extraction = engine.extract("DATE: not-a-date")

    assert extraction.receipt is None
    assert extraction.error is not None
    assert "ValidationError" in extraction.error
    assert len(client.messages.calls) == 1


def test_refusal_is_an_error_even_when_json_came_back():
    engine, _client = extractor([message(Receipt(company="Acme"), stop_reason="refusal")])

    extraction = engine.extract("ACME")

    assert extraction.receipt is None
    assert extraction.error == "refusal"


def test_transient_failures_are_retried_and_secrets_are_scrubbed():
    class SlowDown(Exception):
        status_code = 429

        def __init__(self) -> None:
            super().__init__("slow down sk-ant-secretvalue")

    delays: list[float] = []
    engine, client = extractor(
        [SlowDown(), SlowDown(), message(Receipt(total="1.00"))],
        sleeper=delays.append,
    )

    extraction = engine.extract("TOTAL 1.00")

    assert extraction.receipt == Receipt(total="1.00")
    assert delays == [1, 2]
    assert len(client.messages.calls) == 3

    engine, _client = extractor([SlowDown(), SlowDown(), SlowDown()])
    failed = engine.extract("TOTAL 1.00")
    assert failed.receipt is None
    assert failed.error is not None
    assert "sk-ant-secretvalue" not in failed.error
    assert "sk-ant-REDACTED" in failed.error


def test_validation_errors_are_not_retried():
    engine, client = extractor([RuntimeError("bad json")])

    extraction = engine.extract("TOTAL 1.00")

    assert extraction.receipt is None
    assert len(client.messages.calls) == 1


def test_rejected_key_raises_without_leaking_it():
    request = httpx2.Request(
        "POST",
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": "sk-ant-secretvalue"},
    )
    response = httpx2.Response(401, request=request)
    denied = anthropic.AuthenticationError(
        "invalid x-api-key sk-ant-secretvalue", response=response, body=None
    )
    engine, _client = extractor([denied])

    with pytest.raises(AuthenticationFailed) as caught:
        engine.extract("TOTAL 1.00")

    assert "sk-ant-secretvalue" not in str(caught.value)


def test_public_error_redacts_a_key_and_truncates():
    text = public_error(RuntimeError("sk-ant-secretvalue " + "x" * 400))
    assert "sk-ant-secretvalue" not in text
    assert "sk-ant-REDACTED" in text
    assert len(text) <= 300
