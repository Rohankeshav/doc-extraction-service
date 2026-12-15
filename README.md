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
| M3 | LLM extraction with structured outputs, plus an eval harness (field-level precision/recall/F1) | planned |
| M4 | FastAPI service | planned |
| M5 | Postgres persistence + Docker / docker-compose | planned |
| M6 | React + TypeScript review UI for low-confidence fields | planned |
| M7 | pytest + GitHub Actions CI with an eval-regression gate | planned |
| M8 | Load test | planned |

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

## Layout

```
src/docextract/schema.py         Receipt model + normalization rules (shared by labels and predictions)
src/docextract/sroie/download.py Download SROIE from Hugging Face and unpack to data/sroie/
src/docextract/sroie/loader.py   Read data/sroie/ into typed SroieRecord objects
src/docextract/ocr/base.py       OcrLine (text, box, confidence) and the OcrEngine interface
src/docextract/ocr/tesseract.py  Tesseract engine: image -> OcrLines
src/docextract/ocr/document.py   PDF/image -> page images -> OcrLines; `docextract-ocr` command
src/docextract/ocr/evaluate.py   `docextract-ocr-eval`: OCR quality on SROIE
tests/                           pytest suite + tiny synthetic SROIE fixture
docs/WALKTHROUGH_M1.md           File-by-file explanation and design decisions for M1
docs/WALKTHROUGH_M2.md           Same for M2, plus OCR results and tuning
```

## Data and license

Code is MIT-licensed (see `LICENSE`). The SROIE data is downloaded from the Hugging Face mirror
[`rth/sroie-2019-v2`](https://huggingface.co/datasets/rth/sroie-2019-v2) (CC-BY-2.0, deduplicated
copy of the ICDAR 2019 release). It is not committed to this repository.
