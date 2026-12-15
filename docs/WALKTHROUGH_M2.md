# M2 walkthrough: OCR with Tesseract

M2 adds the step that reads a document: **image or PDF in, text lines out**. Each line comes with
its position on the page and a confidence score. M2 also *measures* how well that reading works
on SROIE before any LLM is involved.

```
receipt.pdf / receipt.jpg ──► page images ──► Tesseract ──► [OcrLine(text, box, confidence), ...]
                              (document.py)    (tesseract.py)
```

Why measure OCR on its own? In M3 an LLM will pick the fields out of this text. If OCR never
produced the characters `9.00`, no LLM can return the right total. Measuring OCR separately tells
us how much of M3's eventual error comes from *reading* and how much from *extracting*.

---

## 1. File by file

### `src/docextract/ocr/base.py`
The shared vocabulary for OCR.

- **`OcrLine`**: one line of text, its box `(x_min, y_min, x_max, y_max)` in pixels, and a
  `confidence` from 0.0 to 1.0. It moved here from the SROIE loader, because it now describes
  any OCR output, not just the dataset's. Confidence is optional (`None`) because the dataset's
  own text has no scores. The `Field(ge=0.0, le=1.0)` makes Pydantic reject anything outside
  that range.
- **`OcrEngine`**: a `typing.Protocol`, meaning "anything with a `name` and a
  `read(image) -> list[OcrLine]` method counts as an OCR engine". No inheritance is required.
  The rest of the code depends on this interface, not on Tesseract. That is what lets the tests
  use fake engines, and what will let us drop in PaddleOCR or a cloud API later and compare.
- **`lines_to_text`**: joins lines with newlines.

### `src/docextract/ocr/tesseract.py`
The Tesseract engine.

- **`TesseractEngine(psm=6, scale=1.0, lang="eng")`**. `read(image)` performs these steps:
  1. Converts the image to grayscale.
  2. Optionally resizes it.
  3. Calls `pytesseract.image_to_data`, which returns one entry per *word*.
  4. Groups the words into lines.
- **`words_to_lines(data, scale)`** is a pure function, so it is easy to test without Tesseract
  installed. Tesseract labels every word with `(block_num, par_num, line_num)`. Words sharing
  that triple are on the same line. For each line it:
  - joins the words with spaces
  - takes the union of the word boxes
  - averages the word confidences, dividing by 100 because Tesseract reports 0-100
  - divides boxes by `scale`, so they always refer to the *original* image's pixels

  It skips entries with empty text, which are layout containers (page, block, paragraph), not
  words. Tesseract uses `-1` to mean "no score", and that is treated as 0.
- **pytesseract** itself is a thin wrapper: it writes the image to a temp file, runs the
  `tesseract` command-line program, and parses its output. That is why the program must be
  installed separately (`apt install tesseract-ocr` or `brew install tesseract`).

### `src/docextract/ocr/document.py`
Getting from a file to page images.

- **`load_pages(path)`**: a `.pdf` is rendered page by page. An image file (`.jpg`, `.png`,
  `.tif`, ...) is a single page. Anything else raises `ValueError`. Everything is converted to
  RGB so engines always get the same kind of input.
- **`render_pdf(path, dpi=300)`**: uses **pypdfium2**, Python bindings for PDFium, the PDF engine
  inside Chrome. PDF sizes are in points (1/72 inch), so `scale = dpi / 72` renders at 300 DPI,
  the standard scanning resolution that Tesseract is tuned for.
- **`read_document(path, engine)`**: OCRs every page and returns one list of lines per page.
- **`main()`**: the `docextract-ocr FILE` command, which prints each line with its confidence.

### `src/docextract/ocr/evaluate.py`
The `docextract-ocr-eval` command. It runs an engine over a SROIE split and reports two things.

1. **Word precision, recall and F1** against the dataset's text.
   - Both texts are upper-cased and split into a *bag of words*: a `Counter`, so repeated words
     count multiple times.
   - The matched count is `sum((ours & reference).values())`. On `Counter`s, `&` keeps the smaller
     count of each word.
   - Precision is matched / words we produced, so it is hurt by garbage words. Recall is
     matched / words in the reference, so it is hurt by missed or misread words.
   - Counts are summed over all receipts before dividing (micro-average), so long receipts
     weigh more.
2. **Field presence rate.** For each label (company, date, address, total), it checks whether
   the label text appears verbatim (upper-cased, whitespace collapsed) in the OCR text. It is
   computed for our OCR *and* for the dataset's text, side by side.

With `--output`, it saves every receipt's OCR lines to JSONL in `data/ocr/`. M3 can then reuse
them instead of re-running Tesseract, which takes about 0.5 s per receipt.

`evaluate()` takes any `OcrEngine`, so tests run it with a fake engine on the committed fixture.

### `src/docextract/sroie/loader.py` (changed)
It now imports `OcrLine` from `docextract.ocr.base` instead of defining it.
`from docextract.sroie import OcrLine` still works.

### `pyproject.toml` (changed)
- **New dependencies:** `pytesseract`, `pillow` (images) and `pypdfium2` (PDFs).
- **New commands:** `docextract-ocr` and `docextract-ocr-eval`.

### Tests
- **`tests/test_ocr_tesseract.py`**
  - `words_to_lines` is fed hand-built Tesseract-style dicts: grouping, separate blocks, box
    rescaling, `-1` confidence, an empty page.
  - Two **integration tests** draw known text onto an image with Pillow, run real Tesseract, and
    check the exact text, sane boxes and confidences, and that `scale` keeps boxes in original
    pixels. They are skipped automatically if the `tesseract` program is not installed.
- **`tests/test_ocr_document.py`**
  - Image loading and unsupported types.
  - PDF rendering: the test builds a 2-page PDF with Pillow and checks that a 1x2-inch page
    becomes 300x600 px.
  - `read_document` with a `FakeEngine`. This shows the `OcrEngine` interface working: no
    Tesseract needed.
- **`tests/test_ocr_evaluate.py`**
  - The word metrics, including repeated words, case, order and empty text.
  - Micro-averaging.
  - Field presence across line breaks, with missing labels skipped.
  - A full `evaluate()` run on the fixture with an `EchoEngine` that returns the "perfect"
    text, so every number is predictable. It also checks the saved JSONL.

---

## 2. Results

### Tuning on train (first 100 receipts)
Tesseract has two settings that matter here:

- **Page segmentation mode** (`psm`), which says what layout to expect:
  - 3: fully automatic
  - 4: a single column of variable-size text
  - 6: one uniform block of text
- **Scale**: enlarging the image first.

We tried all nine combinations on the **train** split only. The test split was saved for the
final number, so we didn't tune on it.

Each column is the share of receipts where the exact label text appears in our OCR output.

| psm | scale | word F1 | company | date | address | total |
|----:|------:|--------:|--------:|-----:|--------:|------:|
| 3 | 1.0 | 68.7% | 52% | 71% | 19% | 71% |
| 3 | 1.5 | 68.9% | 54% | 80% | 22% | 73% |
| 3 | 2.0 | 66.6% | 48% | 74% | 24% | 70% |
| 4 | 1.0 | 69.2% | 54% | 71% | 18% | 69% |
| 4 | 1.5 | 69.0% | 54% | 77% | 22% | 74% |
| 4 | 2.0 | 66.8% | 49% | 72% | 23% | 70% |
| **6** | **1.0** | 68.7% | **56%** | **83%** | 18% | **82%** |
| 6 | 1.5 | 67.8% | 51% | 85% | 17% | 79% |
| 6 | 2.0 | 67.0% | 48% | 78% | 18% | 75% |

Word F1 barely moves (67-69%), but the fields we care about do. **psm 6 at original size** found
the most totals and nearly the most dates, so it is the default. Two preprocessing ideas were
also tried with psm 6, and both made things *worse*, so they were left out:

- contrast stretching: 71% totals
- sharpening: 73% totals

The rule we follow: keep a step only if the numbers say it helps.

### Final numbers (psm 6, scale 1.0)

| | Test (347 receipts, held out) | Train (626 receipts) |
|---|---|---|
| Word precision | 67.8% | 66.8% |
| Word recall | 73.0% | 74.1% |
| Word F1 | **70.3%** | 70.3% |
| Speed | 0.53 s/receipt | 0.53 s/receipt |

The share of receipts whose label text is found verbatim, on the test split:

| Field | Our OCR (Tesseract) | Dataset's text |
|---|---|---|
| company | 55.0% | 97.7% |
| date | 78.4% | 98.9% |
| address | 29.4% | 75.2% |
| total | **79.5%** | 100.0% |

### How to read these numbers
- **The dataset's text is not machine OCR.** It is a human-checked transcription, so it is
  essentially perfect. "Dataset's text" is the best-case input, and our OCR is the realistic
  input. In M3 we will run the LLM on both: the gap between the two scores is the cost of OCR
  errors.
- **Even the dataset's text doesn't reach 100% on address (75%).** This is a quirk of the check,
  not of the text. The address label is written as one line, sometimes with different
  punctuation (`NO 122.124. JALAN` vs `NO 122.124 JALAN`), so an exact substring search misses it.
  Presence is a strict lower bound, not a precise accuracy.
- **Typical Tesseract errors** on these small, faded thermal-paper scans are look-alike
  characters: `MR O.T.¥.` for `MR D.I.Y.`, `Tota] RM 30.9)` for `Total RM 30.90`, `RH` for `RM`.
- **Confidence is a useful signal.** Garbled lines tend to score low (e.g. 0.18 for
  `“Ynvoice No: PEGIV-1030765.~—~—~SO~C~S~S~S`) while clean lines score above 0.9. M6's review UI
  will build on this.

---

## 3. Design choices and alternatives

### Tesseract vs PaddleOCR / docTR vs cloud OCR

| Option | Notes |
|---|---|
| **Tesseract** (chosen) | Free, runs locally, a single system package, decades old and widely known, easy to explain. Less accurate on low-quality scans. |
| PaddleOCR / docTR | Deep-learning OCR, usually much more accurate on receipts. Heavy installs (PyTorch or PaddlePaddle, model downloads), slower without a GPU. |
| Google Vision / AWS Textract / Azure | Best accuracy, used in industry. Costs money per page, needs API keys, sends data to a third party. |

We start with the simplest option to get a **measured baseline**. Because everything goes
through the `OcrEngine` interface, adding PaddleOCR later is one new class, and the same
`docextract-ocr-eval` command tells us exactly how much it helps.

### pytesseract vs calling `tesseract` with `subprocess` vs tesserocr
- `pytesseract` is the standard wrapper, and `image_to_data` gives word boxes and confidences
  already parsed.
- Calling `subprocess` ourselves would mean parsing TSV output by hand.
- `tesserocr` binds to the C++ API directly and is faster, but it needs compiling against the
  Tesseract headers, which makes installs fragile.

### pypdfium2 vs pdf2image vs PyMuPDF
- `pdf2image` needs the external Poppler tools installed.
- `PyMuPDF` is excellent, but its AGPL license is restrictive for a service.
- `pypdfium2` installs as a normal wheel with no system dependencies, and has a permissive
  license (Apache/BSD).

### Always rasterizing PDFs
Many digital PDFs (e.g. emailed invoices) already contain real text that could be extracted
exactly with no OCR errors. For now every PDF goes through OCR, which keeps one code path that
works for scanned PDFs too. Extracting the embedded text when it exists is a clear future
improvement, and an easy win to mention in an interview.

### Lines (not words, not full text) as the output unit
- Words alone lose the line structure that matters on receipts ("TOTAL ... 9.00").
- Full text alone loses positions, which M6 needs to highlight where a value came from.
- Lines with boxes keep both, and they match the dataset's format, so the two are directly
  comparable.

### Bag-of-words F1 vs character error rate (CER)
CER (edit distance divided by length) is the classic OCR metric, but it compares texts *in
order*. Tesseract and the dataset split and order receipt lines differently: an item name and its
price can be one line or two. CER would count that as a large error even when every character was
read correctly. Bag-of-words F1 ignores order and isolates *reading* quality. The field presence
rate then answers the question M3 actually cares about.

### Tuning on train, reporting on test
Choosing settings by looking at test scores would make the test number optimistic: we would have
partly fitted to it. We picked psm and scale on 100 *train* receipts and ran test exactly once.
The test result (79.5% totals found) is close to the train tuning result (82%), a sign that we
didn't overfit.

---

## 4. Likely interview questions

**Q1. Why measure OCR separately instead of just measuring the final extraction?**
To know where errors come from. If the final total accuracy is 70%, is the LLM bad, or did it
never see the right characters? The field presence rate gives OCR's ceiling: on test, the correct
total appears in Tesseract's text 79.5% of the time, so extraction from our own OCR can't beat
about 80% on totals without better OCR.

**Q2. Why Tesseract?**
It's the simplest credible baseline: free, local, well known, one system package. The design
treats it as replaceable (the `OcrEngine` protocol), and the eval command makes the upgrade
decision a measurement rather than a guess.

**Q3. What is a page segmentation mode and how did you pick one?**
It tells Tesseract what layout to expect. For example, psm 3 means find the layout automatically,
and psm 6 means treat the page as one uniform block. I compared 3, 4 and 6, at three image scales,
on 100 training receipts. psm 6 at original size found the most totals and dates. I didn't tune on
the test set.

**Q4. Why did enlarging the images not help?**
Common advice says Tesseract wants text about 30 px tall, and SROIE scans are small. But
enlarging can't add detail that isn't in the scan, and it amplifies noise, which lowered word
precision in our runs. Measured, not assumed.

**Q5. What does the confidence score mean and how will you use it?**
It's Tesseract's per-word certainty (0-100), averaged per line and scaled to 0-1. Low-confidence
lines are often garbled. Later, a field whose source text has low confidence can be flagged for
human review in the M6 UI instead of being trusted blindly.

**Q6. How do your tests run without Tesseract, and how do you test that Tesseract works?**
- **Pure logic:** grouping words into lines, the metrics and PDF rendering are tested with
  hand-built data and fake engines.
- **Real Tesseract:** two integration tests draw known text with Pillow and run it, and they skip
  themselves if the program isn't installed. The fake engines work because `OcrEngine` is a
  protocol: anything with `read()` fits.

**Q7. Why bag-of-words F1 rather than character error rate?**
CER is order-sensitive, and the two OCR sources break receipts into lines differently. Bag-of-words
compares *what* was read regardless of order. The field presence check covers what matters
downstream.

**Q8. How would you improve OCR from here?**
In rough order of payoff:
1. Use the embedded text layer for digital PDFs.
2. Try a deep-learning engine (PaddleOCR or docTR) behind the same interface and compare with
   `docextract-ocr-eval`.
3. Deskew or crop the receipt from its background.
4. Fine-tune Tesseract on receipt fonts.

Each would be kept only if the eval numbers improve.
