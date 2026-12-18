"""The /documents endpoints, against an in-memory SQLite database."""

import io

import pytest
from fakes import FakeOcr, pdf_bytes, png_bytes
from fastapi.testclient import TestClient
from PIL import Image

from docextract.api.app import create_app
from docextract.api.settings import Settings
from docextract.db import Document
from docextract.extract.keyword import KeywordExtractor
from docextract.pipeline import Pipeline


@pytest.fixture
def client(session_factory) -> TestClient:
    pipeline = Pipeline(ocr=FakeOcr(), extractor=KeywordExtractor())
    app = create_app(pipeline=pipeline, settings=Settings(), session_factory=session_factory)
    return TestClient(app)


def create(client: TestClient, data: bytes | None = None, filename: str = "receipt.png") -> dict:
    response = client.post("/documents", files={"file": (filename, data or png_bytes())})
    assert response.status_code == 201, response.text
    return response.json()


def test_upload_is_stored_with_status_and_fields(client, session_factory):
    body = create(client)

    assert body["id"] == 1
    # FakeOcr's date line has confidence 0.5, so the document needs review.
    assert body["status"] == "needs_review"
    assert body["fields_needing_review"] == ["date"]
    assert body["values"]["total"] == "12.50"
    assert body["fields"]["company"]["sources"][0]["box"] == [10, 10, 200, 30]
    assert body["pages"][0][0]["text"] == "SAMPLE STORE SDN BHD"
    assert body["reviewed_fields"] is None
    with session_factory() as session:
        stored = session.get(Document, 1)
        assert stored.file_data == png_bytes()
        assert len(stored.content_sha256) == 64


def test_confident_document_is_auto_approved(session_factory):
    pipeline = Pipeline(ocr=FakeOcr(), extractor=KeywordExtractor())
    app = create_app(
        pipeline=pipeline, settings=Settings(review_threshold=0.4), session_factory=session_factory
    )
    assert create(TestClient(app))["status"] == "auto_approved"


def test_bad_upload_is_not_stored(client, session_factory):
    response = client.post("/documents", files={"file": ("notes.txt", b"hi")})
    assert response.status_code == 415
    assert client.get("/documents").json()["total"] == 0


def test_list_is_newest_first_and_filters_by_status(client):
    first = create(client)
    second = create(client)
    client.put(
        f"/documents/{first['id']}/review",
        json={"company": "A", "date": "2018-02-05", "address": None, "total": "1"},
    )

    everything = client.get("/documents").json()
    assert everything["total"] == 2
    assert [item["id"] for item in everything["items"]] == [second["id"], first["id"]]

    approved = client.get("/documents", params={"status": "approved"}).json()
    assert [item["id"] for item in approved["items"]] == [first["id"]]
    assert client.get("/documents", params={"status": "nope"}).status_code == 422


def test_pagination(client):
    for _ in range(3):
        create(client)
    page = client.get("/documents", params={"limit": 2, "offset": 2}).json()
    assert page["total"] == 3
    assert [item["id"] for item in page["items"]] == [1]


def test_read_document_and_404(client):
    created = create(client)
    assert client.get(f"/documents/{created['id']}").json()["filename"] == "receipt.png"
    assert client.get("/documents/999").status_code == 404


def test_page_image_is_a_png(client):
    created = create(client, pdf_bytes(2), "invoice.pdf")
    response = client.get(f"/documents/{created['id']}/pages/1")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    image = Image.open(io.BytesIO(response.content))
    assert image.size == (300, 300)  # 72 pt page rendered at 300 DPI
    assert client.get(f"/documents/{created['id']}/pages/2").status_code == 404


def test_review_normalizes_values_and_approves(client):
    created = create(client)
    response = client.put(
        f"/documents/{created['id']}/review",
        json={
            "company": "  Sample   Store SDN BHD ",
            "date": "05/02/2018",
            "address": None,
            "total": "RM 12.5",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "approved"
    assert body["reviewed_fields"] == {
        "company": "Sample Store SDN BHD",
        "date": "2018-02-05",
        "address": None,
        "total": "12.50",
    }
    assert body["values"] == body["reviewed_fields"]
    assert body["reviewed_at"] is not None
    # The original extraction is kept, so corrections can be compared with it later.
    assert body["fields"]["total"]["value"] == "12.50"


def test_invalid_review_is_rejected_with_field_errors(client):
    created = create(client)
    response = client.put(
        f"/documents/{created['id']}/review",
        json={"company": "X", "date": "not a date", "address": None, "total": "lots"},
    )
    assert response.status_code == 422
    errors = {error["field"]: error["message"] for error in response.json()["detail"]}
    assert errors == {
        "date": "unrecognized date format: 'not a date'",
        "total": "not a money amount: 'lots'",
    }
    assert client.get(f"/documents/{created['id']}").json()["status"] == "needs_review"


def test_review_requires_every_field_and_no_extras(client):
    created = create(client)
    url = f"/documents/{created['id']}/review"
    assert client.put(url, json={"company": "X"}).status_code == 422
    full = {"company": "X", "date": None, "address": None, "total": None}
    assert client.put(url, json={**full, "tax": "1"}).status_code == 422
