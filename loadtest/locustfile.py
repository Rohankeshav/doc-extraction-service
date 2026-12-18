"""Locust scenario: people uploading receipts while reviewers browse the queue.

Each simulated user waits 0.5-1.5 s between actions and, on average, does:
    1 x POST /documents          upload a real SROIE receipt (OCR + extraction + DB write)
    3 x GET  /documents          the review queue
    3 x GET  /documents/{id}     open one document

Run with `loadtest/run.py`, or directly:
    uv run --group loadtest locust -f loadtest/locustfile.py --host http://localhost:8000
"""

import random
from pathlib import Path

from locust import HttpUser, between, task

ROOT = Path(__file__).parent.parent
SAMPLE_COUNT = 20


def sample_receipts() -> list[tuple[str, bytes]]:
    """Real SROIE test receipts if downloaded, else the tiny committed fixtures."""
    images = sorted((ROOT / "data/sroie/test/images").glob("*.jpg"))[:SAMPLE_COUNT]
    if not images:
        images = sorted((ROOT / "tests/fixtures/sroie").glob("*/images/*.jpg"))
    return [(path.name, path.read_bytes()) for path in images]


RECEIPTS = sample_receipts()


class ReceiptUser(HttpUser):
    wait_time = between(0.5, 1.5)

    def on_start(self) -> None:
        self.document_ids: list[int] = []

    @task(1)
    def upload(self) -> None:
        filename, data = random.choice(RECEIPTS)
        with self.client.post(
            "/documents",
            files={"file": (filename, data)},
            name="POST /documents",
            catch_response=True,
        ) as response:
            if response.status_code == 201:
                self.document_ids.append(response.json()["id"])
            else:
                response.failure(f"status {response.status_code}")

    @task(3)
    def review_queue(self) -> None:
        self.client.get("/documents?status=needs_review", name="GET /documents")

    @task(3)
    def open_document(self) -> None:
        if self.document_ids:
            document_id = random.choice(self.document_ids)
            self.client.get(f"/documents/{document_id}", name="GET /documents/{id}")
