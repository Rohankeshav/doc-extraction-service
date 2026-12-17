"""The extraction result and the interface every extractor implements.

An extractor takes the text of one receipt and returns an `Extraction`. The
receipt is already a validated `Receipt`, so anything downstream (the eval
harness, later the API) sees the same normalized values as the ground truth.
`error` is set when the model output could not be validated. Callers record
that and keep going; they do not get an exception for a bad model output.
"""

from dataclasses import dataclass
from typing import Protocol

from docextract.schema import Receipt


@dataclass(frozen=True)
class Extraction:
    """One receipt's extraction.

    `receipt` is None only when `error` is set. A receipt whose fields are all
    None is still a successful extraction: the model was asked to leave unknown
    fields empty, and it did.
    """

    receipt: Receipt | None
    error: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0


class Extractor(Protocol):
    """Anything with a `name` and `extract(text) -> Extraction` is an extractor.

    Tests use a fake. The eval harness depends on this interface, not on Claude,
    so a different model is a new class rather than a rewrite.
    """

    name: str

    def extract(self, text: str) -> Extraction: ...
