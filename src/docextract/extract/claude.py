"""Extract a `Receipt` from OCR text with Claude Haiku structured outputs.

The model must return JSON matching the `Receipt` schema (the same Pydantic
model the dataset labels use). The Anthropic SDK sends that schema as a JSON
schema and parses the response back into a `Receipt`, so a prediction and a
label go through one set of validators.

What the schema cannot express is left to the prompt: which of several amounts
is the total, and that Malaysian numeric dates are day-first. Those rules were
read off the dev split (see `docs/WALKTHROUGH_M3.md`); the test split was not
used to write them.

The API key is read by the SDK from `ANTHROPIC_API_KEY`. This module never
accepts the key as an argument, and error text is scrubbed before it is stored.
"""

import re
import time
from collections.abc import Callable
from typing import Any

import anthropic
from pydantic import ValidationError

from docextract.extract.base import Extraction
from docextract.schema import Receipt, clean_text

DEFAULT_MODEL = "claude-haiku-4-5"
MAX_TOKENS = 1024
MAX_ATTEMPTS = 3
# Status codes worth another try. 401/403 are not here: a bad key will not
# start working on the next attempt, and retrying it just repeats the failure.
TRANSIENT_STATUS = frozenset({408, 409, 429, 500, 502, 503, 529})

# The current Messages API (SDK 2.x) has no temperature parameter, so a run
# uses the model's default sampling. Scores can move slightly between runs.
SYSTEM_PROMPT = """\
Extract four fields from the OCR text of one Malaysian receipt.

Use null for a field that is missing or too garbled to read. Do not guess a
value that is not printed. Copy the spelling that is printed, except for the
rules below.

company: the shop's name. Join a name that is split across consecutive lines.
Copy the spelling that is printed; do not correct letters. When a legal name
is printed (it contains SDN BHD, SDN. BHD. or S/B), use that name and do not
prepend a brand or a person's name above it. Leave out the company
registration number. A registration number looks like "(519537-X)",
"(139386 X)" or a line that is only that code.

date: the date the receipt was issued. Ignore the time of day. Numeric dates
are day/month/year, so 05/02/2018 is 5 February 2018.

address: the shop's address as one line. Join the address lines with a single
space and otherwise copy them unchanged: do not add spaces after commas, and
keep a period that is printed at the end of a line. Include the street, area,
postcode and state. Leave out telephone, fax, email and tax numbers.

total: the final amount payable, after rounding. When the receipt prints both
a total and a rounded total, use the rounded amount. Do not use cash tendered,
change, a tax-only amount, or a single item's price. Keep a leading minus
when the amount is negative.
"""

_SECRET = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")


class AuthenticationFailed(Exception):
    """The API rejected the credentials. The message is fixed and contains no key."""


def public_error(exc: BaseException) -> str:
    """A short error string that is safe to write to disk and to print."""
    text = _SECRET.sub("sk-ant-REDACTED", f"{type(exc).__name__}: {exc}")
    return text[:300]


def is_transient(exc: BaseException) -> bool:
    if isinstance(exc, anthropic.APIConnectionError):
        return True
    return getattr(exc, "status_code", None) in TRANSIENT_STATUS


def build_user_message(text: str) -> str:
    return "Receipt text:\n\n" + text


class ClaudeExtractor:
    """Call Claude and return a validated `Receipt`, or an error. Never raises
    for a bad model output. Raises `AuthenticationFailed` when the key is rejected,
    so a run stops instead of recording hundreds of identical failures.
    """

    def __init__(
        self,
        *,
        client: Any = None,
        model: str = DEFAULT_MODEL,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        # The SDK reads ANTHROPIC_API_KEY itself. We never take the key as an argument.
        if client is None:
            client = anthropic.Anthropic(max_retries=2)
        self._client = client
        self.model = model
        self._sleep = sleeper

    @property
    def name(self) -> str:
        return self.model

    def extract(self, text: str) -> Extraction:
        if clean_text(text) is None:
            return Extraction(receipt=Receipt())

        last_error = "no attempt"
        for attempt in range(MAX_ATTEMPTS):
            try:
                message = self._client.messages.parse(
                    model=self.model,
                    max_tokens=MAX_TOKENS,
                    system=SYSTEM_PROMPT,
                    messages=[{"role": "user", "content": build_user_message(text)}],
                    output_format=Receipt,
                )
            except anthropic.AuthenticationError:
                # `from None` drops the SDK's exception, whose text can quote the request.
                raise AuthenticationFailed(
                    "Anthropic rejected the API key. The key was not recorded."
                ) from None
            except Exception as exc:
                last_error = public_error(exc)
                if is_transient(exc) and attempt < MAX_ATTEMPTS - 1:
                    self._sleep(2**attempt)
                    continue
                return Extraction(receipt=None, error=last_error)
            return _from_message(message)
        return Extraction(receipt=None, error=last_error)


def _token_counts(message: Any) -> tuple[int, int]:
    usage = getattr(message, "usage", None)
    return (
        int(getattr(usage, "input_tokens", 0) or 0),
        int(getattr(usage, "output_tokens", 0) or 0),
    )


def _from_message(message: Any) -> Extraction:
    input_tokens, output_tokens = _token_counts(message)
    # A refusal is not a receipt, even if some JSON came back with it.
    if getattr(message, "stop_reason", None) == "refusal":
        return Extraction(None, "refusal", input_tokens, output_tokens)
    parsed = getattr(message, "parsed_output", None)
    if parsed is None:
        reason = getattr(message, "stop_reason", None) or "empty"
        return Extraction(None, f"no output ({reason})", input_tokens, output_tokens)
    try:
        receipt = parsed if isinstance(parsed, Receipt) else Receipt.model_validate(parsed)
    except (ValidationError, TypeError, ValueError) as exc:
        return Extraction(None, public_error(exc), input_tokens, output_tokens)
    return Extraction(receipt, None, input_tokens, output_tokens)
