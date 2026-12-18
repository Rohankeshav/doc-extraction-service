# doc-extraction-service

Turn receipts (scanned images or PDFs) into **validated JSON**: OCR, then an LLM with structured
outputs, then a per-field confidence score that decides what a human should double-check. Every
change is scored by an eval harness and guarded in CI, so "better" is measured, not guessed.

Built on [SROIE 2019](https://rrc.cvc.uab.es/?ch=13) (scanned Malaysian receipts): extract
**company**, **date**, **address** and **total**.

![Review UI: the highlighted lines show where the total was found](docs/images/review-ui.png)

## Results

Field-level F1 on the held-out SROIE test split (347 receipts), exact match after normalization:

| Text the extractor sees | Keyword rules (baseline) | Claude Haiku 4.5 |
|---|---:|---:|
| Human-checked transcription | 67.2% | **89.8%** |
| Our Tesseract OCR | 46.9% | **68.0%** |

- **The LLM adds about 22 points** over a rules baseline, on either text source. The gain is in
  the fields that need judgment: company 54% to 92%, total 74% to 98%.
- **OCR, not the LLM, is now the main source of error:** the same model and prompt lose 22 points
  when given Tesseract's text instead of a clean transcription. M2 measured this ceiling before
  any LLM existed. The correct total appears in Tesseract's output for only 79.5% of receipts.
- **Zero invalid model outputs** in 946 structured-output calls.
- **The load test found and fixed a congestion collapse.** Tesseract's OpenMP threads
  oversubscribed the CPU, so beyond 8 concurrent users no upload completed. After the fix, 16
  users get p95 under 1 s, and the 4-vCPU box saturates at about 6–7 uploads/s with zero failures.

## Quick start

```bash
git clone https://github.com/Rohankeshav/doc-extraction-service && cd doc-extraction-service
docker compose up --build      # UI http://localhost:3000 · API http://localhost:8000/docs
```

This runs without an API key, using the keyword extractor. For Claude, copy `.env.example` to
`.env`, then set `DOCEXTRACT_EXTRACTOR=claude` and `ANTHROPIC_API_KEY`.

## How it works

```mermaid
flowchart LR
    U[Upload PDF / image] --> P[Pages<br/>pypdfium2, Pillow]
    P --> O[OCR<br/>Tesseract]
    O --> X[Extractor<br/>Claude structured outputs<br/>or keyword rules]
    X --> V[Receipt schema<br/>Pydantic normalization]
    V --> G[Grounding<br/>find each value in the OCR lines<br/>→ confidence + boxes]
    G --> DB[(Postgres)]
    DB --> R[Review UI<br/>React + TypeScript]
    R -- corrections, same validators --> DB
```

1. **One schema for everything.** Labels, model outputs and reviewer corrections all pass through
   the same Pydantic `Receipt` validators, so `RM 1,007.50`, `1007.5` and `1,007.50` all become
   `1007.50`, and dates become ISO. Comparisons are fair by construction.
2. **Structured outputs.** Claude is constrained to the `Receipt` JSON schema, and the SDK parses
   the reply back into the same model.
3. **Grounded confidence.** Each extracted value is located in the OCR lines. A field's confidence
   is those lines' OCR confidence, or 0 if the value isn't in the document at all. Low-confidence
   or missing fields go to human review, and the UI highlights the source lines on the page.
4. **Evals as a CI gate.** The dev-split F1 is compared with `evals/baseline.json` on every PR. A
   drop beyond tolerance fails the build.

## Tech stack

Python 3.12 · uv · Pydantic v2 · Tesseract (pytesseract) · pypdfium2 · Anthropic SDK (Claude
Haiku 4.5) · FastAPI · SQLAlchemy 2.0 + Alembic · Postgres 16 · React 19 + TypeScript + Vite ·
Vitest + React Testing Library · Docker Compose + nginx · GitHub Actions · Locust · pytest · ruff

## Milestones

| | Scope | Walkthrough |
|---|---|---|
| M1 | Project skeleton, SROIE downloader + typed loader, `Receipt` schema with explicit normalization | [M1](docs/WALKTHROUGH_M1.md) |
| M2 | Tesseract OCR for images and PDFs, tuned on train; OCR quality eval (word F1, label presence) | [M2](docs/WALKTHROUGH_M2.md) |
| M3 | Claude Haiku structured-output extraction; field-level precision/recall/F1 harness; dev/test discipline | [M3](docs/WALKTHROUGH_M3.md) |
| M4 | FastAPI `POST /extract`, grounded per-field confidence and review flags, keyword baseline | [M4](docs/WALKTHROUGH_M4.md) |
| M5 | Postgres storage of documents and reviews, Alembic migrations, Dockerfile + compose | [M5](docs/WALKTHROUGH_M5.md) |
| M6 | React + TypeScript review UI with source highlighting and validated corrections | [M6](docs/WALKTHROUGH_M6.md) |
| M7 | GitHub Actions: backend, frontend and Docker smoke test; eval-regression gate | [M7](docs/WALKTHROUGH_M7.md) |
| M8 | Locust load test; diagnosed and fixed an OCR threading collapse | [M8](docs/WALKTHROUGH_M8.md) |

Each walkthrough explains every file, the design choices with the alternatives considered, and
likely interview questions. Commands for each part are in [docs/USAGE.md](docs/USAGE.md); a
one-page summary with resume bullets is in [docs/INTERVIEW_PREP.md](docs/INTERVIEW_PREP.md).

## Development

```bash
uv sync && uv run pytest && uv run ruff check .           # backend (Tesseract: apt/brew install tesseract)
cd frontend && npm install && npm test && npm run dev     # UI on :5173, proxies /api to :8000
uv run docextract-download-sroie                          # dataset, ~480 MB into data/ (git-ignored)
uv run docextract-extract-eval --split dev --source dataset   # needs ANTHROPIC_API_KEY
```

## Layout

```
src/docextract/schema.py           Receipt model + normalization rules (labels, predictions, reviews)
src/docextract/sroie/              SROIE download and typed train/test loader
src/docextract/ocr/                OcrLine + OcrEngine interface, Tesseract engine, PDF pages, OCR eval
src/docextract/extract/            Extractor interface, Claude, keyword baseline, F1 eval, CI gate
src/docextract/grounding.py        Find each value in the OCR lines -> confidence + source boxes
src/docextract/pipeline.py         pages -> OCR -> extractor -> grounded fields
src/docextract/api/                FastAPI app: /extract, /documents, settings, schemas
src/docextract/db.py               SQLAlchemy model for stored documents and reviews
alembic/                           Database migrations
frontend/                          React + TypeScript review UI, nginx image
evals/baseline.json                Accepted dev-split scores the eval gate compares against
loadtest/                          Locust scenario, runner and results
.github/workflows/                 CI and eval-gate workflows
docs/                              Walkthroughs, usage, interview prep
```

## Data and license

Code is MIT-licensed (see `LICENSE`). The SROIE data is downloaded from the Hugging Face mirror
[`rth/sroie-2019-v2`](https://huggingface.co/datasets/rth/sroie-2019-v2) (CC-BY-2.0, deduplicated
copy of the ICDAR 2019 release), pinned to a commit. It is not committed to this repository.
