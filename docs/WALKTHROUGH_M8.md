# M8 walkthrough: the load test, and the bug it found

M8 asks: **what happens when many people use the service at once?** The answer was a real
production bug. With 8 or more simultaneous users, *no upload ever finished*. One environment
variable fixed it, and the service now degrades gracefully under load.

---

## 1. Files

### `loadtest/locustfile.py`: the scenario
[Locust](https://locust.io) simulates users in Python. Each `ReceiptUser` waits 0.5–1.5 s between
actions. Its tasks are weighted, so on average, out of every 7 actions, it does:

| Weight | Request | What it exercises |
|---:|---|---|
| 1 | `POST /documents` with a real SROIE receipt | decode, OCR, extraction, grounding, database write |
| 3 | `GET /documents?status=needs_review` | the review queue query |
| 3 | `GET /documents/{id}` | reading one stored document |

Uploads are mixed with reads because a real deployment has both: uploaders and reviewers. The
receipts are 20 real SROIE test images, with the tiny fixtures as a fallback if the dataset isn't
downloaded.

### `loadtest/run.py`: the experiment runner
- Runs Locust headless at each user count (`--users 1 4 8 16`) for `--seconds` each.
- Reads Locust's CSV stats and writes one Markdown table per endpoint to
  `loadtest/results/<label>.md`.
- Raw CSVs go to `data/loadtest/`, which is git-ignored.

The same command, with a different `--label`, gives a before-and-after comparison.

### `loadtest/results/*.md`
The committed results quoted below: `baseline.md`, `single-thread-ocr.md` and
`single-thread-ocr-high.md`.

### `src/docextract/ocr/tesseract.py`: the fix
One line: `os.environ.setdefault("OMP_THREAD_LIMIT", "1")`, with a comment explaining why.

### `pyproject.toml`
Locust is in its own dependency group (`loadtest`), so normal installs and CI stay lean. Run it
with `uv run --group loadtest ...`.

---

## 2. Setup

- **The stack:** `docker compose up` with the keyword extractor, so the test measures *our* system
  (OCR, API, Postgres) without LLM cost or Anthropic rate limits; see section 4 for Claude.
- **The machine:** one 4-vCPU cloud VM running both the containers and the load generator. Locust
  takes some CPU too, so absolute numbers are conservative. The *shape* of the results is what
  matters.
- **Levels:** 1, 4, 8 and 16 users, 45 s each, then 32 and 64 users after the fix.

---

## 3. Results

### Before: a congestion collapse
`POST /documents` (`loadtest/results/baseline.md`):

| Users | Uploads completed | p50 | p95 |
|---:|---:|---:|---:|
| 1 | 5 | 970 ms | 1000 ms |
| 4 | 7 | 460 ms | 1070 ms |
| 8 | **0** | — | — |
| 16 | **0** | — | — |

At 8 users, uploads stopped completing entirely. Reads still worked but slowed down. The machine's
load average climbed to **158 on 4 cores**.

### Diagnosis
1. `ps` showed **40 `tesseract` processes**. 40 is the size of FastAPI's thread pool (section 4),
   so every pool thread was inside an OCR call.
2. Each process had 4 threads, for **160 threads on 4 cores**.
3. Tesseract is built with **OpenMP**, a library that parallelizes one page across all cores.
   With 40 such jobs at once, the threads fight over the cores, and OpenMP's busy-waiting makes
   the contention far worse than simple time-sharing.

A small benchmark (`tesseract` on one receipt, outside Docker, same VM) confirmed it:

| Jobs at once | Threads per job | Wall time |
|---:|---:|---:|
| 1 | 4 (default) | 0.38 s |
| 1 | 1 | **0.32 s** |
| 4 | 1 | 0.32 s total |
| 8 | 1 | 0.66 s total |
| 4 | 4 | **>120 s** (timed out) |
| 8 | 4 | **>120 s** (timed out) |

Multi-threading barely helps a single small receipt, and it is catastrophic as soon as jobs
overlap.

### The fix
Run Tesseract single-threaded (`OMP_THREAD_LIMIT=1`) and let the *requests* provide the
parallelism. Four cores means four receipts are OCR'd truly in parallel. It's set in
`tesseract.py`, so it applies to the API, the CLI tools, the evals and Docker alike.

### After
`POST /documents` (`loadtest/results/single-thread-ocr*.md`):

| Users | Uploads/s | p50 | p95 | p99 | Failures |
|---:|---:|---:|---:|---:|---:|
| 1 | 0.16 | 330 ms | 796 ms | 796 ms | 0 |
| 4 | 0.63 | 430 ms | 760 ms | 760 ms | 0 |
| 8 | 1.18 | 530 ms | 840 ms | 1067 ms | 0 |
| 16 | 2.24 | 460 ms | 990 ms | 1100 ms | 0 |
| 32 | 4.33 | 480 ms | 1000 ms | 1600 ms | 0 |
| 64 | 6.67 | 1900 ms | 5000 ms | 6100 ms | 0 |

The whole mix, across all requests:

| Users | Requests/s | p50 | p95 | Failures |
|---:|---:|---:|---:|---:|
| 16 | 14.1 | 9 ms | 710 ms | 0 |
| 32 | 27.3 | 9 ms | 610 ms | 0 |
| 64 | 42.9 | 52 ms | 2600 ms | 0 |

### How to read this
- **Capacity:** throughput rises roughly linearly up to 32 users. At 64 users, uploads level off
  around **6–7 per second**, which is this 4-vCPU box running out of CPU for OCR, while also
  hosting the load generator. Latency then grows (p95 5 s), but **nothing fails**. That is
  graceful degradation.
- **The bottleneck is OCR CPU.** Reads stay in the single-digit milliseconds until CPU saturates
  at 64 users, so Postgres and the API layer are nowhere near their limits.
- **Single-request latency improved too:** 970 ms to 330 ms median at 1 user, because the
  single-threaded run avoids OpenMP's thread start-up and coordination costs on small images.

---

## 4. What would change with Claude, and next steps

- **With Claude,** each upload adds about 1–2 s of network wait. That waiting uses no CPU, but it
  occupies one of the **40 threads** in FastAPI's pool for the whole call. Two limits then appear:
  - **The thread pool:** about 40 in-flight uploads at once. The pool size can be raised.
  - **Anthropic's rate limits** for the account.

  Costs scale linearly: roughly 1,200 input tokens per receipt.
- **Next steps, in order of payoff:**
  1. **More CPU for OCR:** more cores, or several API replicas behind a load balancer. The API is
     stateless, since everything lives in Postgres.
  2. **A concurrency limit with load shedding:** when the OCR queue is long, return `503 Retry-After`
     quickly instead of letting latency grow without bound.
  3. **A job queue for batches:** accept the upload, return `202`, and process it in workers.
  4. **Caching by `content_sha256`:** never OCR the same file twice. The column already exists and
     is indexed.

---

## 5. Likely interview questions

**Q1. What did the load test find?**
A congestion collapse. Beyond about 8 concurrent users, uploads never completed and load average
hit 158 on 4 cores. Tesseract's OpenMP threading was oversubscribing the CPU: 40 concurrent OCR
calls with 4 threads each. Limiting Tesseract to one thread per job fixed it. At 16 users, uploads
went from 0 completed to 2.2 per second, with p95 under 1 s and zero failures.

**Q2. How did you find the cause?**
I watched the system during the test: load average, `ps`, threads per process. Then I isolated it
with a micro-benchmark of plain `tesseract` at different concurrency and thread settings, outside
the API, to rule out the database and the web layer. Then I re-ran the identical load test to
confirm the fix.

**Q3. Why does multi-threading make it slower?**
Each Tesseract job tries to use every core. With N jobs, you have N × cores threads competing,
plus OpenMP's synchronization (threads spin-wait at barriers), so the CPU spends its time switching
and spinning instead of working. When requests already provide parallelism, one thread per job is
the efficient setting. The same lesson applies to NumPy/BLAS thread counts in model servers.

**Q4. What is the service's capacity and what's the bottleneck?**
On a 4-vCPU VM shared with the load generator: about 6–7 uploads per second before latency climbs,
with OCR CPU as the bottleneck. Reads stay in milliseconds. To scale, add cores or replicas, since
the API is stateless. For bursts, add load shedding or a queue.

**Q5. Why use the keyword extractor in the load test?**
To measure our own system without the LLM's cost, latency variance and rate limits mixed in. The
LLM call is I/O-bound waiting, so it mostly adds latency and uses up threads rather than CPU. That
is a separate capacity question: thread pool size and provider rate limits.

**Q6. Why p95 and p99, not just averages?**
Averages hide the slow tail that users actually notice. At 64 users, the median upload is 1.9 s,
but 1 in 20 takes 5 s or more. SLOs are normally written on percentiles.
