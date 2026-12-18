"""API tests: FastAPI's TestClient calls the app in-process, with fake OCR and extractors."""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from docextract.api.app import build_pipeline, create_app
from docextract.api.settings import Settings
from docextract.extract.base import Extraction
from docextract.extract.claude import AuthenticationFailed
from docextract.extract.keyword import KeywordExtractor
from docextract.ocr.base import OcrLine
from docextract.pipeline import Pipeline
from docextract.schema import Receipt

LINES = [
    OcrLine(text="SAMPLE STORE SDN BHD", box=(10, 10, 200, 30), confidence=0.95),
    OcrLine(text="LOT 1, JALAN A", box=(10, 40, 200, 60), confidence=0.9),
    OcrLine(text="DATE 05/02/2018", box=(10, 70, 200, 90), confidence=0.5),
    OcrLine(text="TOTAL RM 12.50", box=(10, 100, 200, 120), confidence=0.92),
]


class FakeOcr:
    name = "fake-ocr"

    def __init__(self) -> None:
        self.pages_seen = 0

    def read(self, image: Image.Image) -> list[OcrLine]:
        self.pages_seen += 1
        return LINES


class FixedExtractor:
    name = "fixed"

    def __init__(self, extraction: Extraction) -> None:
        self.extraction = extraction

    def extract(self, text: str) -> Extraction:
        return self.extraction


def png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def pdf_bytes(pages: int) -> bytes:
    images = [Image.new("RGB", (72, 72), "white") for _ in range(pages)]
    buffer = io.BytesIO()
    images[0].save(buffer, format="PDF", save_all=True, append_images=images[1:])
    return buffer.getvalue()


def client_with(extractor, ocr=None, **settings) -> TestClient:
    pipeline = Pipeline(ocr=ocr or FakeOcr(), extractor=extractor)
    return TestClient(create_app(pipeline=pipeline, settings=Settings(**settings)))


def upload(client: TestClient, data: bytes, filename: str = "receipt.png"):
    return client.post("/extract", files={"file": (filename, data)})


def test_health():
    assert client_with(KeywordExtractor()).get("/health").json() == {"status": "ok"}


def test_extract_returns_fields_with_confidence_and_sources():
    response = upload(client_with(KeywordExtractor()), png_bytes())

    assert response.status_code == 200
    body = response.json()
    assert body["extractor"] == "keyword-rules"
    assert body["fields"]["company"] == {
        "value": "SAMPLE STORE SDN BHD",
        "confidence": 0.95,
        "needs_review": False,
        "sources": [{"page": 0, "box": [10, 10, 200, 30], "text": "SAMPLE STORE SDN BHD"}],
    }
    assert body["fields"]["total"]["value"] == "12.50"
    assert body["fields"]["date"]["value"] == "2018-02-05"
    # The date line has OCR confidence 0.5, below the 0.8 threshold.
    assert body["fields"]["date"]["needs_review"] is True
    assert body["needs_review"] is True
    assert body["pages"][0][0]["text"] == "SAMPLE STORE SDN BHD"
    assert set(body["timings_ms"]) == {"ocr", "extract"}


def test_missing_field_needs_review():
    client = client_with(FixedExtractor(Extraction(receipt=Receipt(total="12.50"))))
    fields = upload(client, png_bytes()).json()["fields"]
    assert fields["company"]["value"] is None
    assert fields["company"]["needs_review"] is True
    assert fields["total"]["needs_review"] is False


def test_review_threshold_is_configurable():
    client = client_with(KeywordExtractor(), review_threshold=0.4)
    assert upload(client, png_bytes()).json()["needs_review"] is False


def test_pdf_pages_are_capped():
    ocr = FakeOcr()
    response = upload(client_with(KeywordExtractor(), ocr=ocr, max_pages=2), pdf_bytes(3), "a.pdf")
    assert response.status_code == 200
    assert ocr.pages_seen == 2
    assert len(response.json()["pages"]) == 2


@pytest.mark.parametrize(
    ("data", "filename", "status"),
    [
        (b"hello", "notes.txt", 415),
        (b"", "receipt.png", 400),
        (b"not really a png", "receipt.png", 422),
        (b"not really a pdf", "receipt.pdf", 422),
    ],
)
def test_bad_uploads(data, filename, status):
    assert upload(client_with(KeywordExtractor()), data, filename).status_code == status


def test_upload_too_large():
    client = client_with(KeywordExtractor(), max_upload_mb=0.001)  # about 1 KB
    response = upload(client, b"x" * 2000)
    assert response.status_code == 413


def test_invalid_model_output_is_a_502():
    client = client_with(FixedExtractor(Extraction(receipt=None, error="ValidationError: date")))
    response = upload(client, png_bytes())
    assert response.status_code == 502
    assert "ValidationError" in response.json()["detail"]


def test_rejected_api_key_is_a_503_without_details():
    class Rejecting:
        name = "rejecting"

        def extract(self, text: str) -> Extraction:
            raise AuthenticationFailed("Anthropic rejected the API key.")

    response = upload(client_with(Rejecting()), png_bytes())
    assert response.status_code == 503
    assert response.json() == {"detail": "The extraction service is misconfigured."}


def test_claude_pipeline_requires_a_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="DOCEXTRACT_EXTRACTOR=keyword"):
        build_pipeline(Settings(extractor="claude"))


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("DOCEXTRACT_EXTRACTOR", "keyword")
    monkeypatch.setenv("DOCEXTRACT_REVIEW_THRESHOLD", "0.6")
    monkeypatch.setenv("DOCEXTRACT_MAX_UPLOAD_MB", "2")
    settings = Settings.from_env()
    assert (settings.extractor, settings.review_threshold) == ("keyword", 0.6)
    assert settings.max_upload_bytes == 2 * 1024 * 1024


def test_settings_reject_unknown_extractor(monkeypatch):
    monkeypatch.setenv("DOCEXTRACT_EXTRACTOR", "gpt")
    with pytest.raises(ValueError, match="DOCEXTRACT_EXTRACTOR"):
        Settings.from_env()
