# M4 walkthrough: the FastAPI service

M4 turns the pieces from M1–M3 into a web service. You upload a receipt and get JSON back:

```
POST /extract (file)
   │
   ├─ load_pages_from_bytes   PDF -> page images (max 5), or one image
   ├─ TesseractEngine         page images -> OcrLines            (M2)
   ├─ Extractor               text -> Receipt                    (M3: Claude, or the keyword baseline)
   ├─ ground_field            where did each value come from? how confident?
   └─ ExtractResponse         fields + confidence + needs_review + source boxes
```

Example response (shortened):

```json
{
  "filename": "receipt.jpg",
  "extractor": "claude-haiku-4-5",
  "fields": {
    "company": {"value": "OJC MARKETING SDN BHD", "confidence": 0.892, "needs_review": false,
                "sources": [{"page": 0, "box": [90, 123, 325, 137], "text": "OJC MARKETING SDN BHD"}]},
    "date":    {"value": "2019-01-15", "confidence": 0.66, "needs_review": true, "sources": ["..."]},
    "address": {"value": "NO 2 & 4, JALAN BAYU 4, ...", "confidence": 0.886, "needs_review": false, "sources": ["..."]},
    "total":   {"value": "193.00", "confidence": 0.933, "needs_review": false, "sources": ["..."]}
  },
  "needs_review": true,
  "pages": [[{"text": "...", "box": [0, 0, 0, 0], "confidence": 0.9}]],
  "timings_ms": {"ocr": 329, "extract": 1}
}
```

---

## 1. File by file

### `src/docextract/extract/keyword.py` (new): the rules baseline
`KeywordExtractor` fills the four fields with a few regex rules and no model:

| Field | Rule |
|---|---|
| company | the first line with a hint such as `SDN`, `BHD`, `TRADING`, `RESTORAN` |
| address | the lines after it, up to the first `TEL`/`GST`/`DATE` line, skipping registration numbers |
| date | the first date-shaped string that `parse_date` accepts |
| total | the largest amount on a `TOTAL` line, or on the line after it |

It has three jobs:

- **A baseline:** "Claude scores 90%" only means something next to what simple rules score.
- **Running the API without an API key**, locally and in CI.
- **Load testing (M8)** without paying for LLM calls.

It implements the same `Extractor` protocol as Claude, so nothing else had to change. The eval
command gained `--extractor keyword`.

### `src/docextract/grounding.py` (new): field confidence
An LLM returns values, not *where* it found them. To decide which fields a person should
check, `ground_field` looks each value up in the OCR lines:

- **company / address:** every line whose text is contained in the value. An address spans
  several lines, and each of them is a source. Lines shorter than 4 characters are ignored, so a
  tax code like `SR` doesn't match everything.
- **total:** lines containing the amount (`9.00`), ignoring thousands separators.
- **date:** lines with a date-shaped string that *parses* to the same date, so `25/12/2018`
  grounds the value `2018-12-25`.

The field's confidence is the mean OCR confidence of its source lines. It is **0.0 if the value
isn't in the document at all**, because the model may have invented or reformatted it, and 0.0
if the value is missing. The source boxes are returned too, so the M6 UI can highlight where a
value came from.

### `src/docextract/pipeline.py` (new)
`Pipeline(ocr, extractor).run(pages)` runs OCR on every page, joins the text, calls the extractor,
and grounds each field. It also times the OCR and extraction steps. It knows nothing about HTTP,
so a batch job or a CLI could reuse it unchanged. Keeping business logic out of the web layer
makes both easier to test.

### `src/docextract/ocr/document.py` (changed)
- **`load_pages_from_bytes(data, filename, max_pages)`:** uploads arrive as bytes, so pages can
  now be loaded without writing a temp file. pypdfium2 and Pillow both accept in-memory data.
- **`max_pages`:** caps big PDFs.
- **`is_supported`:** the allow-list check by extension.

`load_pages(path)` now simply reads the file and calls the bytes version.

### `src/docextract/api/settings.py` (new)
Configuration comes from environment variables, the "12-factor" convention: the same Docker
image runs anywhere with different settings.

| Variable | Default |
|---|---|
| `DOCEXTRACT_EXTRACTOR` | `claude` (or `keyword`) |
| `DOCEXTRACT_REVIEW_THRESHOLD` | `0.8` |
| `DOCEXTRACT_MAX_UPLOAD_MB` | `10` |
| `DOCEXTRACT_MAX_PAGES` | `5` |

An unknown extractor name fails at startup, not on the first request. It's a plain frozen
dataclass. `pydantic-settings` would also work, but it's one more dependency for four values.

### `src/docextract/api/schemas.py` (new)
The response models:

- **`FieldSource`:** page, box, text.
- **`FieldResult`:** value, confidence, needs_review, sources.
- **`ExtractResponse`:** the whole response.

FastAPI uses them to validate what we return and to generate the interactive docs at `/docs`.
`from_result` converts a `PipelineResult` into the response. `receipt.model_dump(mode="json")`
turns the date into `"2018-12-25"` and the Decimal into `"9.00"`. Money stays a string in JSON,
so no float rounding creeps in.

A field `needs_review` when its value is missing **or** its confidence is below the threshold.
The document `needs_review` if any field does.

### `src/docextract/api/app.py` (new)
- **`create_app(pipeline=None, settings=None)`:** an *app factory*. Production builds the real
  pipeline from settings. Tests pass a pipeline with fake OCR and a fake extractor. That one
  parameter is what makes the API testable without Tesseract or an API key.
- **`build_pipeline`:** refuses to start in `claude` mode without `ANTHROPIC_API_KEY`, with a
  message saying how to run in `keyword` mode instead.
- **`GET /health`:** for Docker health checks and load balancers.
- **`POST /extract`:**
  1. Checks the file extension (**415** if unsupported).
  2. Reads at most `max_upload_bytes + 1`, which detects a too-large upload (**413**) without
     reading all of it.
  3. Rejects empty files (**400**).
  4. Decodes the file (**422** if it isn't a valid PDF or image).
  5. Runs the pipeline. An invalid model output returns **502** (the upstream model failed), and
     a rejected API key returns **503** with a generic message that leaks no detail.
- **`def`, not `async def`:** OCR and the LLM call are *blocking*. In a plain `def` endpoint,
  FastAPI runs each request in a thread pool, so the server keeps accepting other requests.
  Blocking code inside an `async def` would freeze every request.
- **`main()`:** the `docextract-api` command (uvicorn, host and port from
  `DOCEXTRACT_HOST` / `DOCEXTRACT_PORT`).

### Tests
- **`tests/test_api.py`:**
  - Uses FastAPI's `TestClient`, which calls the app in-process with no real server.
  - Covers: health; full response shape; a missing field needing review; the configurable
    threshold; the PDF page cap; each error status (400, 413, 415, 422, 502, 503); the key check
    at startup; settings parsing.
- **`tests/test_grounding.py`:**
  - Sources and confidence for each field type: case- and space-insensitive text matching, dates
    matched by parsing, thousands separators.
  - Zero confidence for values not in the document and for missing values.
- **`tests/test_extract_keyword.py`:** each rule, plus a full receipt.
- **`tests/test_ocr_document.py`:** the bytes loader and the page cap.

---

## 2. Results

### The keyword baseline vs Claude (test split, 347 receipts, overall F1)

| Text source | Keyword rules | Claude Haiku (M3) | Gain from the LLM |
|---|---:|---:|---:|
| Dataset text | 67.2% | 89.8% | +22.6 |
| Tesseract text | 46.9% | 68.0% | +21.1 |

The rules were written by reading the dev split, and test was scored once. Date is easy even for
rules (98.6% on clean text). The LLM's gain is in company (54% to 92%), address (38% to 71%) and
total (74% to 98%). Those fields need judgment: which of several names is the legal one, and
which amount is the real total when the label and the number are far apart.

### Is OCR confidence a useful review signal?
On the 126 dev receipts (Tesseract text, keyword predictions), split at confidence 0.8. Each cell
is the share of predicted fields that were correct:

| Field | Confidence ≥ 0.8 | Confidence < 0.8 |
|---|---:|---:|
| company | 45% (n=71) | 4% (n=28) |
| date | 98% (n=52) | 85% (n=60) |
| address | 10% (n=52) | 3% (n=30) |
| total | 78% (n=63) | 58% (n=48) |

Within each field, low confidence clearly means "more likely wrong", so 0.8 is a reasonable
default. Two limits, stated honestly:

- **OCR confidence measures *reading*, not *choosing*.** If the extractor picks the wrong but
  well-printed line, confidence is high. That is why the keyword baseline's address is wrong even
  at high confidence.
- **This was calibrated with the keyword extractor,** because no API key was available while
  building M4. With Claude, the "value not found in the document" case (confidence 0) adds a
  second signal for made-up values. Re-running this table with Claude predictions is the right
  next step, and the threshold is an environment variable, so changing it needs no code.

### Speed
On a typical SROIE receipt, OCR takes about 0.3–0.5 s. Claude adds the API round trip, roughly
1–2 s. The keyword extractor adds about 1 ms.

---

## 3. Design choices and alternatives

### FastAPI vs Flask vs Django
- **FastAPI:** request and response models are Pydantic, the same library as our `Receipt`. You
  get validation and OpenAPI docs (`/docs`) for free, and upload handling is built in.
- **Flask:** simpler, but validation and docs need extra libraries.
- **Django:** brings an ORM, admin and templates we don't need for a JSON API.

### Synchronous request vs job queue
`POST /extract` does all the work inside the request, which takes 1–3 seconds. That's fine for
single receipts. For large batches, the standard design is to accept the upload, return a job ID
(`202 Accepted`), process it in a worker (Celery, RQ, or a Postgres-backed queue), and let the
client poll. That's more moving parts. The load test (M8) will show how far the simple design goes.

### Where confidence comes from
| Option | Notes |
|---|---|
| **OCR confidence of the grounded lines** (chosen) | Free, explainable, and also finds the *location* for the UI. Doesn't catch a well-read but wrongly chosen line. |
| Ask the LLM for a confidence score | LLMs' self-reported confidence is poorly calibrated, and it would change the M3 schema and eval. |
| Token log-probabilities | A real signal, but not available through the structured-output API we use. |
| Agreement between two extractors (e.g. Claude vs rules) | Good at catching choice errors. It doubles the cost or complexity; a possible follow-up. |

### Error codes
| Situation | Status |
|---|---|
| Wrong file type | 415 Unsupported Media Type |
| File too large | 413 Content Too Large |
| Empty file | 400 Bad Request |
| Corrupt file | 422 Unprocessable Content |
| Model output invalid | 502 Bad Gateway: *our upstream* failed, not the client |
| API key rejected | 503 Service Unavailable, generic message: the client can't fix it, and details would leak config |

---

## 4. Likely interview questions

**Q1. Why is the endpoint `def` and not `async def`?**
OCR and the Anthropic call block the thread. FastAPI runs plain `def` endpoints in a thread pool,
so other requests keep being served. Blocking inside `async def` would stall the event loop and
every other request with it.

**Q2. How do you test an API that depends on Tesseract and Claude?**
`create_app` takes the pipeline as a parameter, which is dependency injection. Tests build a
pipeline with a fake OCR engine and a fake extractor, both satisfying the same protocols as the
real ones, and call the app with `TestClient`. There's no network, key, or Tesseract, and each
test runs in milliseconds.

**Q3. How do you decide which fields need human review?**
Each value is looked up in the OCR lines it came from, and its confidence is those lines' OCR
confidence. A missing value, a value not found in the document, or confidence below 0.8 means
review. I checked the threshold on the dev set: within each field, low-confidence values are much
more often wrong (company: 4% correct below 0.8 vs 45% above). The limit is that OCR confidence
measures reading quality, not whether the right line was chosen.

**Q4. Why keep a rules-based extractor when you have an LLM?**
- As a baseline: it shows the LLM adds about 22 F1 points, which makes the cost worth it.
- For running without a key or network: local development, CI, and load tests.
- As a fallback if the LLM provider is down.

**Q5. What happens if someone uploads a 200-page PDF or a 1 GB file?**
The upload is read with a size cap (10 MB, then 413), and only the first 5 pages are rendered.
Both limits are environment variables. In production I'd also enforce a body limit at the reverse
proxy (nginx or a load balancer), so huge requests never reach Python.

**Q6. Why return money as a string?**
JSON numbers are floats in most clients, so `193.10` could become `193.09999…`. A string keeps the
exact Decimal. It's the same reason we use `Decimal` internally.

**Q7. How would you scale this?**
1. Run several uvicorn workers or containers behind a load balancer. The API is stateless, so
   this is easy.
2. Move extraction to a job queue for batches.
3. Cache by file hash, so the same receipt is never processed twice.

M8's load test will show where the bottleneck actually is.
