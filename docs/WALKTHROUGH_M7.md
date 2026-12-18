# M7 walkthrough: CI and the eval-regression gate

M7 makes quality **automatic**. Every pull request now runs:

| Workflow | Job | What it proves |
|---|---|---|
| `CI` | Backend | ruff lint and format; migrations match the models; all pytest tests, including Tesseract and a real Postgres |
| `CI` | Frontend | oxlint, TypeScript, Vitest, production build |
| `CI` | Docker | the full stack starts with `docker compose up --wait`; a document can be uploaded and read back through the real containers |
| `Eval gate` | Keyword | extraction F1 on the dev split hasn't dropped (deterministic, free, every PR) |
| `Eval gate` | Claude | the same for Claude Haiku, when extraction code changed and an API key is configured |

The idea that matters most for AI/ML roles is the **eval gate**. In ordinary software, tests
catch broken code. With LLMs, a prompt tweak or a "harmless" change to normalization can quietly
make answers worse while every unit test still passes. The gate turns "did quality drop?" into a
red or green check on the PR.

---

## 1. File by file

### `src/docextract/extract/gate.py`: `docextract-eval-gate`
1. Reads the metrics file that `docextract-extract-eval` writes, and the committed baseline
   `evals/baseline.json`.
2. Compares **overall F1** and **each field's F1** with the baseline.
3. Fails (exit 1) if any drop exceeds its allowed tolerance.
4. Prints a Markdown table and appends it to `$GITHUB_STEP_SUMMARY`, so it appears on the
   workflow run's page.

Other behaviour:
- **Not comparable** (exit 2): the run covers a different number of receipts, or there is no
  baseline with that name. This catches a partial run being compared with a full one.
- **`--update`:** writes the current scores as the new baseline and keeps the tolerances. Use it
  when a change genuinely *improves* things, and commit the new `evals/baseline.json` in the same
  PR. The bar ratchets up, and the baseline's git history becomes a record of quality over time.

### `evals/baseline.json`
One entry per eval run CI does:

| Entry | Overall F1 | Allowed overall drop | Allowed per-field drop | Why |
|---|---:|---:|---:|---|
| `keyword-dev-dataset` | 69.4% | 0 | 0 | the rules are deterministic, so any change in score is a real change |
| `claude-dev-dataset` | 87.7% | 2 pt | 5 pt | Claude's sampling varies a little between runs (M3), and one receipt is about 0.8 pt of a field's F1 on 126 receipts |

The Claude numbers are M3's dev-split scores for the frozen prompt (`7fc14af0418a`).

### `.github/workflows/ci.yml`
- **Backend:**
  - Installs Tesseract with apt, so the two real-OCR tests run instead of skipping.
  - Starts a **Postgres service container** and sets `TEST_DATABASE_URL`, so
    `tests/test_migrations.py` runs against Postgres as well as SQLite.
  - Runs `alembic upgrade head && alembic check`, which fails if someone changed a model without
    writing a migration.
  - `astral-sh/setup-uv` caches packages between runs.
- **Frontend:** `npm ci` (exact lockfile versions), then lint, typecheck, test and build.
- **Docker:**
  1. `docker compose up --build --wait` builds all three images and waits for the health checks.
  2. curl checks `/api/health` through nginx.
  3. It uploads the fixture image to `/documents` and reads back the document and its page PNG.
  4. On failure it prints the container logs, and it always tears down.
- **Concurrency:** a new push to the same PR cancels the old run, so CI minutes aren't wasted.
  `permissions: contents: read` gives the workflow the least access it needs.

### `.github/workflows/eval-gate.yml`
- **Keyword job (every PR):**
  1. Restores the SROIE dataset from the **Actions cache**, keyed by the pinned Hugging Face
     revision. Otherwise it downloads it and drops the raw Parquet to keep the cache small.
  2. Runs the dev eval and the gate.
- **Claude job:**
  1. Checks with `git diff` whether the PR touches `src/docextract/extract/`, `schema.py` or
     `evals/`. If not, it skips: no point paying for an eval that can't have changed.
  2. Checks that the `ANTHROPIC_API_KEY` **repository secret** exists. GitHub never passes
     secrets to pull requests from forks, so a stranger's PR can't spend your credits. The job
     writes a note in the summary when it skips.
  3. Runs the dev eval with 8 workers (about a minute, cents in tokens), then the gate.

### Tests: `tests/test_eval_gate.py`
- Equal scores pass, and a drop within tolerance passes.
- An overall drop fails, and a **single field's** drop fails even when overall holds.
- Mismatched receipt counts and unknown names exit 2.
- `--update` rewrites the scores but keeps the tolerances.
- The step summary is written.

---

## 2. What was verified

- **Unit tests and lint:** `uv run pytest` gives 151 passed, ruff is clean, and `actionlint`
  reports no problems in either workflow.
- **The gate catches a real regression.** I changed the keyword rules to take the *first* amount
  on a TOTAL line instead of the largest, re-ran the dev eval, and the gate failed:

  ```
  | overall | 69.4% | 65.1% | -4.3 pt | 0.0 pt | ❌ |
  | total   | 78.6% | 61.5% | -17.1 pt | 0.0 pt | ❌ |
  Eval regression in: overall, total.
  ```

  With the change reverted, it passes.
- **The Docker smoke steps** were run locally exactly as written: all three containers healthy,
  upload, read back, page PNG.
- **The workflows run on this PR itself.** The result is on the PR's Checks tab.

**One setup step for you:** to enable the Claude gate, add `ANTHROPIC_API_KEY` under GitHub →
repository **Settings → Secrets and variables → Actions → New repository secret**. Until then,
that job skips with a note, and everything else still runs.

---

## 3. Design choices and alternatives

### Gate on the dev split, not test
The test split is for reporting, and you don't look at it while iterating (M2, M3). CI runs on
every PR, so gating on test would mean "looking" at it hundreds of times, and changes would end
up tuned to it. Dev is the split you're allowed to optimize against.

### Absolute tolerances vs statistical tests
A bootstrap confidence interval on the F1 difference is more rigorous. Fixed tolerances are
simpler to explain and to tune: zero for deterministic code, a few points for the LLM, chosen
from the observed run-to-run variation and the size of one receipt's effect. With a larger eval
set, I'd switch to a paired bootstrap.

### Why gate the keyword baseline at all?
It's free and deterministic, so it runs on every PR, and it exercises the parts Claude shares:
`Receipt` normalization, `to_comparable()`, and the F1 code. A change that breaks date parsing
shows up here even when the Claude job is skipped.

### Running the LLM eval only when relevant
Paying for (and waiting on) 126 LLM calls on a README change is waste. The path check runs it
when it can matter. Pushes to `main` always run it, as a safety net.

### Hosted runners and caching
The dataset (about 540 MB unpacked) is cached by its pinned revision, so it downloads once.
Python packages are cached by uv and npm packages by setup-node, keyed by their lockfiles.

---

## 4. Likely interview questions

**Q1. What is an eval-regression gate and why do you need one?**
A CI check that re-scores the model on a fixed labelled set and fails if the score drops below a
stored baseline. Unit tests check behaviour you can predict. They don't notice that a prompt edit
made the total field 5 points worse. The gate makes that visible on the PR, with a table of which
field moved.

**Q2. How do you deal with LLM nondeterminism in the gate?**
Tolerances: 2 points overall and 5 per field for Claude, versus zero for the deterministic
baseline. They're sized from the run-to-run variation, and from the fact that one receipt is
about 0.8 points of a field's F1 on 126 receipts. With more data or more budget, I'd average
several runs, or use a bootstrap confidence interval instead of a fixed threshold.

**Q3. Why the dev split and not the test split?**
CI runs on every PR, so whatever it gates on effectively becomes the tuning set. Dev is meant to
be tuned on; test stays untouched for the final reported number.

**Q4. How do you keep the API key safe in CI?**
It's a GitHub Actions secret: encrypted, masked in logs, and never given to workflows triggered by
pull requests from forks. The job checks the secret exists and skips with a note if it doesn't.
The key is passed only to the one step that needs it.

**Q5. How do you raise the bar when things get better?**
Run the eval, then `docextract-eval-gate <run> <metrics> --update`, and commit the new baseline in
the same PR. The reviewer sees the score change in the diff. Git history shows how quality moved
over time.

**Q6. What does the Docker job add over unit tests?**
It proves the deployable artifact works: the images build, migrations run against real Postgres,
the health checks pass, nginx routes `/api` correctly, and an upload goes all the way through OCR
to the database. Unit tests with fakes can't catch a broken Dockerfile or a wrong proxy path.
