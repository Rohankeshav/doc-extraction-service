# doc-extraction-service

A document-extraction service for receipts and invoices. It takes a PDF or scanned image, runs
OCR and an LLM with structured outputs, and returns validated JSON. An eval harness scores every
change against labelled data, so "better" is measured rather than guessed.

The first dataset is [SROIE 2019](https://rrc.cvc.uab.es/?ch=13) (scanned Malaysian receipts),
task 3: extract **company**, **date**, **address** and **total**.

## Roadmap

| Milestone | Scope | Status |
|-----------|-------|--------|
| **M1** | Project skeleton, SROIE downloader + loader, Pydantic receipt schema with normalization, tests | done |
| **M2** | OCR pipeline with Tesseract (PDF/image to text lines with boxes and confidence), OCR eval on SROIE | done |
| **M3** | LLM extraction with structured outputs, plus an eval harness (field-level precision/recall/F1) | done |
| **M4** | FastAPI service: `POST /extract` with per-field confidence and review flags, keyword baseline | done |
| **M5** | Postgres persistence (documents, reviews), Alembic migrations, Dockerfile + docker-compose | done |
| **M6** | React + TypeScript review UI: highlights where each value came from, flags low-confidence fields, saves corrections | done |
| **M7** | GitHub Actions CI (backend, frontend, Docker smoke test) and an eval-regression gate on dev-split F1 | done |
| **M8** | Locust load test; found and fixed a Tesseract threading collapse under concurrency | done |

## Running M1

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/)
(`curl -LsSf https://astral.sh/uv/install.sh | sh`).

```bash
uv sync                          # create .venv and install dependencies from uv.lock
uv run pytest                    # tests use a tiny committed fixture, no download needed
uv run ruff check . && uv run ruff format --check .

uv run docextract-download-sroie # ~480 MB download into data/sroie/ (git-ignored)
```

The download unpacks to `data/sroie/{train,test}/` (626 train and 347 test receipts). Then:

```python
from docextract.sroie import load_split

records = load_split("train")
record = records[0]
record.image_path  # data/sroie/train/images/X00016469612.jpg
record.ocr_text  # the dataset's OCR lines joined with newlines
record.ground_truth.to_comparable()
# {'company': 'BOOK TA .K (TAMAN DAYA) SDN BHD', 'date': '2018-12-25',
#  'address': 'NO.53 55,57 & 59, JALAN SAGU 18, TAMAN DAYA, 81100 JOHOR BAHRU, JOHOR.',
#  'total': '9.00'}
```

## Running M2 (OCR)

M2 also needs the Tesseract program: `sudo apt install tesseract-ocr` (Ubuntu/Debian) or
`brew install tesseract` (macOS). Without it, the two Tesseract integration tests are skipped.

```bash
uv run docextract-ocr path/to/receipt.pdf     # print each text line with its confidence
uv run docextract-ocr-eval --split test --output data/ocr/tesseract-test.jsonl
```

```python
from docextract.ocr import TesseractEngine, read_document

pages = read_document("data/sroie/test/images/X00016469670.jpg", TesseractEngine())
pages[0][2]  # OcrLine(text='OJC MARKETING SDN BHD', box=(90, 123, 325, 137), confidence=0.8925)
```

Tesseract (psm 6) on the SROIE test split, against the dataset's human-checked text:

| | Tesseract | Dataset's text |
|---|---|---|
| Word F1 | 70.3% | 100% (reference) |
| Total found verbatim | 79.5% | 100.0% |
| Date found verbatim | 78.4% | 98.9% |
| Company found verbatim | 55.0% | 97.7% |

See `docs/WALKTHROUGH_M2.md` for how these are measured and how the settings were chosen.

## Running M3 (LLM extraction)

M3 calls Claude Haiku (`claude-haiku-4-5`) and asks it to return JSON matching the
`Receipt` schema. Set `ANTHROPIC_API_KEY` in the environment. The code never takes the key as
an argument and does not print it. The tests use a fake model, so they need no key and no network.

```bash
uv run docextract-extract-eval --split dev --source dataset --workers 8
uv run docextract-extract-eval --split dev --source tesseract --workers 8
# only after the prompt is frozen:
uv run docextract-extract-eval --split test --source dataset --workers 8
uv run docextract-extract-eval --split test --source tesseract --workers 8
```

`dev` is every 5th training receipt by sorted id (126 of 626). Change the prompt against dev.
`test` is the official split; the numbers below are from one run of the frozen prompt.
`--source dataset` uses the dataset's own text. `--source tesseract` uses
`data/ocr/tesseract-{train,test}.jsonl`, and runs `docextract-ocr-eval` to create that file if
it is missing. Receipts that do not match are written to
`data/extract/<split>-<source>-errors.jsonl` as prediction versus ground truth.

```python
from docextract.extract import ClaudeExtractor

extraction = ClaudeExtractor().extract(record.ocr_text)
extraction.error  # None when the model's JSON validated as a Receipt
extraction.receipt  # None only when error is set; unknown fields are None
extraction.receipt.to_comparable()
```

Field F1 for Claude Haiku 4.5. On the dataset's text, precision and recall equal F1, because
every mistake was a wrong value rather than a blank. On Tesseract text they differ slightly;
this table is F1.

| Field | Dev, dataset text | Dev, Tesseract | Test, dataset text | Test, Tesseract |
|---|---:|---:|---:|---:|
| company | 84.1% | 61.3% | 91.6% | 64.2% |
| date | 100% | 86.1% | 99.4% | 85.3% |
| address | 66.7% | 30.5% | 70.6% | 37.3% |
| total | 100% | 81.9% | 97.7% | 85.2% |
| **overall** | **87.7%** | **64.8%** | **89.8%** | **68.0%** |

No model output failed validation. The gap between the two text sources is the cost of our OCR.
See `docs/WALKTHROUGH_M3.md`.

## Running M4 (API)

```bash
uv run docextract-api                                  # needs ANTHROPIC_API_KEY
DOCEXTRACT_EXTRACTOR=keyword uv run docextract-api     # rules-based, no key needed
curl -F file=@data/sroie/test/images/X00016469670.jpg http://127.0.0.1:8000/extract
```

Interactive docs are at http://127.0.0.1:8000/docs. Each field comes back with a normalized
`value`, a `confidence` (the OCR confidence of the lines the value was found in, 0 if it is not in
the document), `needs_review` (missing or below `DOCEXTRACT_REVIEW_THRESHOLD`, default 0.8) and
the `sources` boxes. See `docs/WALKTHROUGH_M4.md`.

The rules-based extractor is also a baseline (`docextract-extract-eval --extractor keyword`).
On the test split it scores 67.2% overall F1 on the dataset's text and 46.9% on Tesseract text,
against 89.8% and 68.0% for Claude.

## Running M5 (Postgres + Docker)

```bash
docker compose up --build        # Postgres + API on http://localhost:8000 (migrations run automatically)
curl -F file=@data/sroie/test/images/X00016469670.jpg http://localhost:8000/documents
curl "http://localhost:8000/documents?status=needs_review"
```

Without an API key the container uses the keyword extractor. For Claude, copy `.env.example` to
`.env` and set `DOCEXTRACT_EXTRACTOR=claude` and `ANTHROPIC_API_KEY`.

Without Docker, `uv run alembic upgrade head && uv run docextract-api` stores documents in
`data/docextract.db` (SQLite). Endpoints: `POST /documents`, `GET /documents`,
`GET /documents/{id}`, `GET /documents/{id}/pages/{page}` (PNG), `PUT /documents/{id}/review`.
See `docs/WALKTHROUGH_M5.md`.

## Running M6 (review UI)

```bash
docker compose up --build        # UI on http://localhost:3000 (API and Postgres included)
```

For UI development with hot reload, run the API (`uv run docextract-api` or compose) and:

```bash
cd frontend && npm install && npm run dev     # http://localhost:5173, proxies /api to :8000
npm test && npm run lint && npm run typecheck
```

Upload a receipt, then fix the fields marked amber. Hovering a field highlights the OCR line it
came from. **Approve** (or Ctrl/⌘ + Enter) saves the corrections through the same `Receipt`
validators and opens the next receipt that needs review. See `docs/WALKTHROUGH_M6.md`.

## M7: CI and the eval gate

Every pull request runs `CI` (ruff, migrations check, pytest with Tesseract and Postgres; frontend
lint, types, tests, build; a `docker compose` smoke test) and `Eval gate`, which re-scores
extraction on the dev split and fails if F1 drops below `evals/baseline.json`:

```bash
uv run docextract-extract-eval --extractor keyword --split dev --source dataset
uv run docextract-eval-gate keyword-dev-dataset data/extract/keyword-dev-dataset-metrics.json
# after a genuine improvement, accept the new scores:
uv run docextract-eval-gate keyword-dev-dataset data/extract/keyword-dev-dataset-metrics.json --update
```

The Claude gate runs when extraction code changes and the repository has an `ANTHROPIC_API_KEY`
Actions secret. See `docs/WALKTHROUGH_M7.md`.

## M8: load test

```bash
docker compose up -d --build
uv run --group loadtest python loadtest/run.py --label mytest --users 1 4 8 16 --seconds 45
```

The first run found a congestion collapse: with 8+ concurrent users no upload completed, because
every Tesseract job used OpenMP threads on all cores (40 jobs x 4 threads on 4 cores). Running
Tesseract single-threaded fixed it. At 16 users uploads went from 0 completed to 2.2/s with p95
under 1 s; at 64 users the 4-vCPU box saturates around 6-7 uploads/s with zero failures. See
`docs/WALKTHROUGH_M8.md` and `loadtest/results/`.

## Layout

```
src/docextract/schema.py           Receipt model + normalization rules (shared by labels and predictions)
src/docextract/sroie/download.py   Download SROIE from Hugging Face and unpack to data/sroie/
src/docextract/sroie/loader.py     Read data/sroie/ into typed SroieRecord objects
src/docextract/ocr/base.py         OcrLine (text, box, confidence) and the OcrEngine interface
src/docextract/ocr/tesseract.py    Tesseract engine: image -> OcrLines
src/docextract/ocr/document.py     PDF/image -> page images -> OcrLines; `docextract-ocr` command
src/docextract/ocr/evaluate.py     `docextract-ocr-eval`: OCR quality on SROIE
src/docextract/extract/base.py     Extraction result and the Extractor interface
src/docextract/extract/claude.py   Claude Haiku structured outputs, text in and Receipt out
src/docextract/extract/keyword.py  Rules-based baseline extractor (no API key)
src/docextract/extract/evaluate.py Field precision/recall/F1 and `docextract-extract-eval`
src/docextract/extract/gate.py     `docextract-eval-gate`: fail CI when F1 drops below the baseline
evals/baseline.json                Accepted dev-split scores the gate compares against
.github/workflows/                 CI and eval-gate workflows
loadtest/                          Locust scenario, runner and results
src/docextract/grounding.py        Find each value in the OCR lines -> confidence + source boxes
src/docextract/pipeline.py         pages -> OCR -> extractor -> grounded fields
src/docextract/api/                FastAPI app, /extract and /documents, settings, schemas
src/docextract/db.py               SQLAlchemy model for stored documents and reviews
alembic/                           Database migrations
Dockerfile, docker-compose.yml     API image (with Tesseract) + Postgres + web UI
frontend/                          React + TypeScript review UI (Vite, Vitest), nginx image
tests/                             pytest suite + tiny synthetic SROIE fixture
docs/WALKTHROUGH_M1.md ... M8.md   File-by-file explanations, design choices, results, interview Q&A
```

## Data and license

Code is MIT-licensed (see `LICENSE`). The SROIE data is downloaded from the Hugging Face mirror
[`rth/sroie-2019-v2`](https://huggingface.co/datasets/rth/sroie-2019-v2) (CC-BY-2.0, deduplicated
copy of the ICDAR 2019 release). It is not committed to this repository.
