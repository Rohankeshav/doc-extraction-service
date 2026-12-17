# M3 walkthrough: LLM extraction and field-level eval

M3 is the step that turns receipt text into the four fields. The same code scores the result.

```
receipt text ──► Claude Haiku ──► JSON matching Receipt ──► validated Receipt
                 (claude.py)      (structured outputs)       or an error, never a crash
                                          │
                                          ▼
                     compare to_comparable() with the label ──► precision / recall / F1
                     (evaluate.py)
```

Two texts are scored with one frozen prompt:

- the dataset's own text, which is a human-checked transcription
- our Tesseract output, cached in `data/ocr/` by M2

The gap between those two scores is how much OCR errors cost us. M2 measured that the right
total is often missing from Tesseract's text. M3 measures what that does to the actual fields.

---

## 1. File by file

### `src/docextract/extract/base.py`
The shared vocabulary, in the same style as `OcrEngine`.

- **`Extraction`**: a `Receipt` plus an optional `error` string, plus the token counts from the
  call. `receipt` is None only when `error` is set. A receipt whose fields are all None is a
  successful call: the model was allowed to leave a field blank, and it did.
- **`Extractor`**: a `typing.Protocol`. Anything with a `name` and `extract(text) -> Extraction`
  counts. The eval harness depends on this, not on Claude, which is why the tests use a fake.

### `src/docextract/extract/claude.py`
The Claude extractor.

- **`ClaudeExtractor.extract(text)`** sends the receipt text to `claude-haiku-4-5` and returns an
  `Extraction`. Blank text returns an empty `Receipt` and does not call the API.
- **Structured outputs.** The call is `client.messages.parse(..., output_format=Receipt)`. The
  SDK turns the Pydantic model into a JSON schema, sends it as `output_config.format`, and parses
  the response back through `Receipt`. Labels and predictions therefore share one set of
  validators: a date still goes through `parse_date`, a total through `parse_total`.
- **The prompt** is the part the schema cannot express. The schema says "a date or null". It does
  not say that `05/02/2018` is 5 February, or that the rounded total is the one we want rather
  than the cash tendered. Those rules sit in `SYSTEM_PROMPT`. They were read off the dev split.
  The test split was not used to write them. The prompt also says to copy spelling, including
  OCR mistakes, and to drop a company registration number such as `(519537-X)`. On dev, no
  company label contained that kind of number; the legal name did.
- **Invalid output is an error, not a crash.** A `ValidationError`, a refusal, or an empty body
  becomes `Extraction(receipt=None, error=...)`. The eval then scores that receipt as all nulls,
  so every labelled field is a miss, and continues with the next receipt.
- **Retries.** Connection errors and a few status codes (408, 409, 429, 500, 502, 503, 529) are
  tried up to three times, with a pause of 1s then 2s. The SDK also retries (`max_retries=2`).
  A validation error is not retried: the model already answered.
- **A rejected key stops the run.** `AuthenticationError` raises `AuthenticationFailed` with a
  fixed message (`from None`, so the SDK's exception, which can quote the request, is not
  chained). The eval lets that exception out instead of recording 300 identical failures.
- **The key.** The SDK reads `ANTHROPIC_API_KEY` itself. This module never takes the key as an
  argument. `public_error` replaces any `sk-ant-...` string before an error is stored or printed.
- **Sampling.** The installed SDK (2.x) has no temperature argument on `messages.parse`, so a
  run uses the API default. Scores can move a little between runs. The metrics file stores a
  short hash of the prompt (`7fc14af0418a` for the run below) so a later run can be checked
  against the same wording.

### `src/docextract/extract/evaluate.py`
The `docextract-extract-eval` command.

**The metric.** For each field, compare `prediction.to_comparable()` with
`ground_truth.to_comparable()`:

| Prediction | Ground truth | Count |
|---|---|---|
| equal, both set | | true positive |
| both null | | true negative, ignored |
| null | set | false negative (a miss) |
| set | null | false positive (invented) |
| set, different | set | one false positive and one false negative |

Precision is tp / (tp + fp): of the values we emitted, how many were right. Recall is
tp / (tp + fn): of the labelled values, how many we got. F1 is their harmonic mean, the same
formula as the OCR word scores in M2. Counts are summed over receipts before dividing
(micro-average), per field and overall. A correct null is not a true positive. If it were, a
model that returned nothing would score points on the rare missing labels.

**Dev and test.** `carve_dev` sorts train by id and takes every 5th receipt, starting at the
first (indexes 0, 5, 10, ...). That is 126 of 626. Sorting makes the split depend on the ids,
not on file order. The command defaults to `--split dev`. `--split test` prints a reminder that
the test split is scored once, after the prompt is frozen.

**The two texts.** `--source dataset` uses `record.ocr_text`. `--source tesseract` reads
`data/ocr/tesseract-train.jsonl` for dev (dev receipts are train receipts) and
`tesseract-test.jsonl` for test. Those files are what `docextract-ocr-eval --output` writes. If
the file is missing, or if it does not cover every id we are about to score, the command runs
that eval and rebuilds the file. A partial cache from `--limit` would otherwise drop receipts
and quietly change the score.

**Errors for inspection.** A receipt that mismatches, or whose model output was invalid, is one
JSON line in `data/extract/<split>-<source>-errors.jsonl`: the id, the error string, both
`to_comparable()` dicts, and a per-field label (`correct`, `blank`, `missing`, `extra`,
`wrong`). Matching receipts are not written. `data/` is git-ignored.

**Workers.** Receipts are independent, so they run in a thread pool (`--workers`, default 4;
the numbers below used 8). The first receipt runs alone, so a rejected key stops the run before
the pool starts. HTTP client loggers are set to WARNING so a request header cannot land in a log.

### `pyproject.toml`
Adds the `anthropic` dependency (`>=2.22,<3`, the SDK these calls were written against) and the
`docextract-extract-eval` command. `uv.lock` pins the exact version (2.22.0 in this commit).

### Tests
No network and no API key.

- **`tests/test_extract_claude.py`** passes a fake client. It checks that a real `Receipt` comes
  back normalized, that null fields stay null, that blank text does not call the model, that the
  call sends `output_format=Receipt` and the prompt, that a `ValidationError` is stored and not
  retried, that a 429 is retried twice and then succeeds, that a refusal is an error, and that
  an `sk-ant-...` string in an exception is redacted. A rejected key raises
  `AuthenticationFailed` whose message does not contain the key, even when the SDK exception does.
- **`tests/test_extract_evaluate.py`** checks the counts (including a wrong value counting as
  both a false positive and a false negative, and a null/null pair counting as neither), the dev
  carve, a full `evaluate()` on the committed fixture with a scripted extractor, and the OCR
  cache: built when missing, reused when present, rebuilt when it is missing ids. The scripted
  extractor returns raw strings like `"$8.20"` so the test also checks that scoring goes through
  `Receipt`, not through the raw text.

### What did not change
`Receipt` and its normalizers are still the M1 code. M3 consumes `to_comparable()`; it does not
add a second, looser comparison. Upper-casing and whitespace collapsing stay the only
comparison rules.

---

## 2. Results

### How the prompt was chosen
On 12 dev receipts, dataset text, a first prompt already scored date and total at 100% and
company at 75%, but address at 8.3%. The addresses were the right text. The model had inserted
spaces after commas and dropped a trailing period, and exact match treats that as wrong.

One change to the prompt: join address lines with a single space and otherwise copy the
punctuation, and when a legal name (`SDN BHD` or `S/B`) is printed, use that and do not prepend
a brand or a person's name. Do not "correct" OCR letters. The same 12 receipts then scored
address at 58.3% and overall at 83.3%, with company unchanged. That prompt was frozen. Its hash is
`7fc14af0418a` in every metrics file below. The test split was scored once.

### Full scores (Claude Haiku 4.5, 0 invalid outputs)

Dataset text. Precision, recall and F1 are the same number in every cell: every labelled field
was present, and every mistake was a wrong value rather than a blank, so false positives and
false negatives are equal.

| Field | Dev (126) | Test (347) |
|---|---:|---:|
| company | 84.1% | 91.6% |
| date | 100% | 99.4% |
| address | 66.7% | 70.6% |
| total | 100% | 97.7% |
| **overall** | **87.7%** | **89.8%** |

Test counts: 1247 true positives, 141 false positives, 141 false negatives.

Tesseract text. Precision and recall now differ, because the model sometimes returns null when
the OCR is too garbled to read. The table is precision / recall / F1.

| Field | Dev (126) | Test (347) |
|---|---:|---:|
| company | 62.3% / 60.3% / 61.3% | 65.7% / 62.8% / 64.2% |
| date | 89.0% / 83.3% / 86.1% | 88.0% / 82.7% / 85.3% |
| address | 30.9% / 30.2% / 30.5% | 38.0% / 36.6% / 37.3% |
| total | 82.9% / 81.0% / 81.9% | 87.3% / 83.3% / 85.2% |
| **overall** | **66.0% / 63.7% / 64.8%** | **69.6% / 66.3% / 68.0%** |

Test counts: 921 true positives, 402 false positives, 467 false negatives.

Both test runs used `--workers 8`. The dataset-text test split took about 47 seconds, the
Tesseract one about the same. The four full runs together were about 1.09 million input tokens
and 75 thousand output tokens.

### How to read these numbers
- **89.8% overall on the dataset's text, 68.0% on Tesseract, test.** Same model, same prompt,
  same labels. The 22 point gap is the OCR. Date and total, which M2 showed Tesseract mostly
  preserves, stay high (85%). Address, which M2 showed Tesseract rarely preserves verbatim
  (29% presence), stays low (37% F1).
- **Extraction can beat M2's presence rate.** Presence asks whether the label string is a
  substring. Extraction normalizes totals and joins lines, so a total printed as `RM 30.9)` can
  still become `30.90`. On test, total recall from Tesseract is 83.3%, above the 79.5% presence
  rate. The presence rate is a lower bound, not a ceiling.
- **Address is the weak field even on clean text (70.6% test).** The remaining misses are
  punctuation the label and the text do not share: a trailing period, a space after a comma, or
  a character the transcription and the label disagree on (`TAMPOL` versus `TAMPOI`). Exact
  match is doing what it was built to do. Loosening it until those count as correct would hide
  the disagreement instead of measuring extraction.
- **On dev, the dataset-text errors were only company and address.** Date and total were
  perfect on all 126. Company mistakes are a brand line kept in front of the legal name, or a
  label that corrected an OCR letter the prompt told the model to copy (`BND` in the text,
  `BHD` in the label). Tesseract total mistakes are usually a nearby amount (the pre-rounding
  total, or the cash) or a digit the OCR misread.
- **Dev and test agree.** Test is a bit higher, not lower, on both sources. That is the pattern
  you want after refusing to tune on test. It is not a promise the next prompt will do the same.
- **Zero invalid outputs** on all 946 receipts. The schema, plus our validators, accepted every
  response. The error path is still there, and the tests cover it, for the day a model returns
  a date we cannot parse.

---

## 3. Design choices and alternatives

### Structured outputs vs "please return JSON" vs tool use

| Option | Notes |
|---|---|
| **Structured outputs** (chosen) | The API constrains the tokens so the reply matches the JSON schema. The SDK parses it into the same `Receipt` the labels use. One schema, one validator. |
| Ask for JSON in the prompt | Works until the model adds a sentence, a trailing comma, or a field it invented. We would write a parser and still get failures the API could have prevented. |
| Tool use (a `record_receipt` tool) | The older pattern. Also constrains the output. Structured outputs are the direct "return an object of this shape" API, which is the whole task. |
| A library such as Instructor | Another dependency that wraps the same idea. The SDK now does this in one argument, `output_format=Receipt`. |

`Receipt` generates a small schema: four fields, each a string, date, number, or null. That is
well inside the API's limits on optional fields and union types. `extra="forbid"` becomes
`additionalProperties: false`, which the API requires.

### One schema for labels and predictions
M1 put normalization in `Receipt` so every caller is cleaned the same way. M3 is that caller.
If the eval stripped `RM` and the API returned the raw string, the F1 would measure the
disagreement between two cleaners. `output_format=Receipt` makes the other design hard to do
by accident: a value that cannot be parsed never becomes a half-valid object.

The trade-off is all-or-nothing validation. A single bad date rejects the whole receipt, and
the score treats every field as missed. Field-by-field salvage would keep the company when the
date is garbage. It also hides how often the model breaks the schema. With zero validation
failures in this run, salvage would not have changed a single number. It stays out until a run
shows it is needed.

### Exact match, and not relaxing address
A softer address score (ignore punctuation, or allow a small edit distance) would jump the
address number and would no longer mean "the strings `to_comparable()` returns are equal".
The project has one comparison, documented in M1. M3 reports it. A second, diagnostic score
could be added later next to this one. Replacing it would make M1, M2 and M3 incomparable.

### Dev carved from train, test once
Picking the prompt by looking at test scores would make the test number optimistic. The carve
is deterministic (sorted id, every 5th) so there is no seed to lose. 126 receipts is large
enough to see a punctuation bug, and small enough to re-score in well under a minute on Haiku.

The same prompt is used for both text sources on purpose. Tuning a second prompt on the
Tesseract dev set would mix "better OCR handling" into the gap we are trying to measure.

### Haiku, and what was not built
Haiku is the fast, cheap Claude. It supports the same structured-output API as the larger
models, so the upgrade is a `--model` flag and a new dev score, then one test run.
Not built, on purpose:

- **No temperature knob.** This SDK does not expose one. Documented rather than faked through
  an unsupported parameter.
- **No batch API.** It would be cheaper for a big sweep. A few hundred Haiku calls already
  finish in about a minute with 8 workers.
- **No per-field salvage, no retries of bad JSON.** Both would complicate the score before
  there is a failure to justify them.

### Where the key is allowed to be
The key lives in the environment. It is not in the source, the prompt, the metrics, or the
error file. Errors are passed through `public_error`, which redacts `sk-ant-...` and truncates.
Authentication failures use a fixed sentence and drop the SDK's exception chain. Client
libraries are kept at WARNING so they do not log headers. `data/` and `.env` are git-ignored.
The tests never construct a real client.

---

## 4. Likely interview questions

**Q1. Why structured outputs instead of asking for JSON?**
Because the schema is then enforced by the API, and the SDK parses the reply into the same
`Receipt` the labels use. A prompt that says "return JSON" still needs a parser, and it fails
open when the model adds a word or a field. Here a bad reply is a counted error. In this run
that happened zero times out of 946 receipts.

**Q2. Why is normalization in the Pydantic model rather than in the eval?**
So ground truth and predictions are cleaned by the same code. `output_format=Receipt` is what
makes that true for the model, not just for the loader. Upper-casing stays in
`to_comparable()`, because it is a matching rule, not a fact about the receipt.

**Q3. How do you score a field the model left blank?**
A null prediction against a labelled value is a false negative. A value predicted against a
null label is a false positive. Both null is a true negative and is ignored, so a model cannot
score points by emitting nothing. A wrong value counts as both a false positive and a false
negative: we emitted something incorrect, and we missed the label. On the dataset's text those
two counts came out equal, which is why precision, recall and F1 are the same number there.
On Tesseract text they are not, because the model sometimes abstains.

**Q4. Why not tune on the test set?**
The test number would then partly measure how well we fitted that particular split. Dev is
every 5th training id, 126 receipts, chosen before any test call. The prompt was frozen after
one change on 12 dev receipts (address F1 from 8.3% to 58.3% on that slice) and checked on the full
dev set. Test was run once. Test landed a bit above dev on both text sources, which is a sanity
check that we did not overfit the slice we looked at.

**Q5. What does the gap between 89.8% and 68.0% mean?**
Same extractor, same prompt, same labels, test split. 89.8% is the dataset's text, 68.0% is
Tesseract. The difference is OCR. It lines up with M2: totals and dates mostly survive Tesseract
and stay in the mid-80s here; addresses mostly do not, and address F1 falls to 37%. Spending
the next week on the prompt, while OCR is still dropping the address, would be tuning the
smaller error.

**Q6. What happens when the model returns something you cannot parse?**
`extract` catches it and returns an error string. The harness scores that receipt as an empty
receipt, writes it to the errors file, and continues. A rejected API key is the exception to
"keep going": the run stops, and the message does not contain the key.

**Q7. How do the tests run without a key or the network?**
`Extractor` is a protocol, so the harness tests use a scripted object that returns receipts
from the text. The Claude class takes a client in its constructor; the tests pass a fake whose
`messages.parse` returns a canned message or raises. Retry, redaction and authentication are
tested by raising ordinary exceptions and a real `AuthenticationError` built in memory.

**Q8. Why is address F1 only 70% when the text is human-checked?**
Exact match after upper-casing and whitespace collapsing. The label and the transcription often
disagree on a period or a space after a comma, and sometimes on a character. I did not relax
the metric to absorb that. The errors file shows the two strings side by side, which is how
you tell a punctuation mismatch from a model that copied the wrong line.
