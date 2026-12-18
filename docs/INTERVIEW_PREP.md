# Interview prep

A one-page summary of the project for resumes and interviews. The detailed Q&A for each part is at
the end of each `WALKTHROUGH_Mx.md`.

## Resume bullets

Pick 3–4. Every number comes from this repo's committed results.

- Built an end-to-end receipt extraction service (OCR → LLM structured outputs → validated JSON)
  with FastAPI, Postgres, Docker and a React/TypeScript review UI, reaching **89.8% field-level F1**
  on the SROIE test set.
- Designed an eval harness (field-level precision/recall/F1, dev/test discipline) and showed the
  LLM beats a rules baseline by **~22 F1 points**, while OCR errors cost another **22 points**,
  pointing future work at OCR rather than prompts.
- Added an **eval-regression gate** to GitHub Actions that re-scores extraction on every PR and
  fails the build if F1 drops below a committed baseline. A deliberate bug lowered total-field F1
  by 17 points and was caught.
- Implemented **grounded confidence scores**: each LLM-extracted value is located in the OCR
  output to flag low-confidence fields for human review and highlight their source on the page.
  Calibrated on the dev set (e.g. company: 45% vs 4% correct above/below the threshold).
- Load-tested with Locust and diagnosed a **congestion collapse** (0 uploads completing at 8+
  users) caused by Tesseract OpenMP oversubscription. One-line fix: **2.2 uploads/s at p95 < 1 s**
  for 16 users, graceful saturation at 64.

## The 60-second story

"I built a service that reads receipts and returns validated JSON. Tesseract does OCR, and Claude
fills a Pydantic schema using structured outputs. The same schema normalizes labels, model output
and human corrections, so evaluation is fair by construction.

I measured everything against a held-out test set:

- **The LLM:** 90% field F1 on clean text, 22 points above a rules baseline.
- **OCR:** the same model drops to 68% on our own OCR. That told me OCR is the next thing to
  improve, not the prompt.

Each extracted value is grounded back to the OCR line it came from. That gives a confidence score
and lets a React review UI highlight exactly where a value was found, so people only check the
fields that need it.

CI runs an eval gate, so a change that lowers F1 can't merge.

A load test found that Tesseract's threading collapsed under concurrency. I diagnosed it with a
micro-benchmark and fixed it with one setting."

## Questions to be ready for (with the short answer)

| Question | Short answer | Details |
|---|---|---|
| Why structured outputs? | The API enforces the schema; the reply parses into the same `Receipt` as the labels; 0/946 invalid | M3 |
| Why normalize in the schema? | Labels, predictions and corrections go through one cleaner, so F1 measures extraction, not cleaning differences | M1 |
| Why Decimal for money? | Floats can't represent 0.10 exactly; exact matching would fail on rounding | M1 |
| How did you avoid overfitting? | Tuned OCR settings, prompt and rules on train/dev only; test scored once; dev ≈ test | M2, M3 |
| Where do errors come from? | OCR: same prompt, 89.8% vs 68.0% on clean vs Tesseract text | M3 |
| How is confidence computed? | Mean OCR confidence of the lines the value was found in; 0 if not found; per-field calibration on dev | M4 |
| How do you handle LLM nondeterminism in CI? | Tolerances: 0 for deterministic rules, 2 pt overall / 5 pt per field for Claude, sized from run variance | M7 |
| How do you keep secrets safe? | Env vars and Actions secrets only; `.env` git- and docker-ignored; keys redacted from errors; forks get no secrets | M3, M5, M7 |
| What did the load test find? | OpenMP oversubscription: 40 jobs × 4 threads on 4 cores → no uploads completed; single-threaded OCR fixed it | M8 |
| What would you do next? | Better OCR (PaddleOCR / a vision model) behind `OcrEngine`; re-calibrate confidence with Claude; cache by file hash; job queue for batches | M2, M4, M8 |

## Honest limitations (say them before they're asked)

- **Confidence calibration** was done with the keyword extractor's predictions, because no API key
  was available when building M4. It should be re-run with Claude.
- **Exact-match scoring is strict on address** (70.6% even on clean text), partly because of label
  punctuation. I kept one comparison rather than loosening it to inflate the number.
- **The load test ran on a single 4-vCPU VM** that also ran the load generator. The absolute
  numbers are conservative; the before-and-after shape is what matters.
- **Tested only on SROIE (Malaysian receipts).** Other layouts and locales would need their own
  eval set, and probably a configurable date order.
