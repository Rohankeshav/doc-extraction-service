# M1 walkthrough: skeleton, SROIE loader, receipt schema

This document explains every file added in M1, why it exists, and the trade-offs behind it.
Read it alongside the code; each section points at the file it describes.

**What M1 delivers:** a Python package `docextract` that can (1) download the SROIE 2019 receipts
dataset, (2) load it as typed Python objects split into train and test, and (3) turn messy
receipt values like `"RM 1,007.50"` or `"15/APR/2017"` into clean, comparable values. M1 has no
OCR, no LLM and no API yet; those build on top of this.

---

## 1. File by file

### `pyproject.toml`
The single config file for the project (PEP 621). It declares:

- **Package metadata and dependencies.** Only two runtime dependencies:
  - `pydantic` for the schema.
  - `pyarrow` to read the Parquet files the dataset ships as.
- **`[project.scripts]`**, which creates the `docextract-download-sroie` command. It points at
  `docextract.sroie.download:main`.
- **`[dependency-groups] dev`**: `pytest` and `ruff`, needed only to develop, not to run.
- **`[build-system]`**: `hatchling` builds the package. We need a build backend because of the src
  layout: the package has to be *installed* (in editable mode) to be importable.
- **`[tool.ruff]`**: lint rules. `E`/`F` are the basics (style errors, unused imports, undefined
  names). `I` sorts imports, `UP` modernizes syntax (e.g. `str | None` instead of
  `Optional[str]`), `B` catches likely bugs and `SIM` suggests simplifications.
- **`[tool.pytest.ini_options]`**: tests live in `tests/`. `-ra` prints a summary of skipped or
  failed tests.

### `uv.lock` and `.python-version`
`uv.lock` records the exact version (and hash) of every installed package, including
dependencies of dependencies. Anyone who runs `uv sync` gets the same environment.
`.python-version` tells uv which Python to use (3.12; the code itself supports 3.11+).

### `.gitignore`
It ignores:

- `data/`: the dataset is about 1 GB once unpacked, has its own license, and can be re-downloaded.
- `.venv/`.
- Tool caches (`__pycache__`, `.pytest_cache`, `.ruff_cache`).
- `.env`, so future API keys never get committed by accident.

### `LICENSE`
MIT: short, permissive, and standard for portfolio code. The dataset is *not* covered by it; it
keeps its own CC-BY-2.0 license, which is why we download it instead of committing it.

### `README.md`
The project goal, the M1-M8 roadmap, and copy-pasteable commands to run M1.

### `src/docextract/__init__.py`
Marks `docextract` as a package and re-exports the two names most callers need: `Receipt` and
`FIELD_NAMES`.

### `src/docextract/schema.py` (the most important file in M1)
It defines **what a receipt is** and **how raw values are cleaned**.

- `FIELD_NAMES = ("company", "date", "address", "total")`: one source of truth for the field list.
  The eval harness in M3 will loop over it.
- `clean_text(value)`: collapses all whitespace to single spaces and strips the ends. Blank text
  becomes `None`.
- `parse_date(value)`: tries each format in `DATE_FORMATS` with `datetime.strptime`, in order, and
  returns the first that works. The order is the rule:
  1. Year-first formats (`2018-03-23`, `20180304`), which are unambiguous.
  2. Day-first formats (`25/12/2018`, `05-02-18`, `05 MAR 2018`, `15/APR/2017`).
  3. Month-first formats (`12/28/2017`, `OCT 3, 2016`), which are tried only when day-first fails.

  SROIE receipts are Malaysian, so `05/02/2018` means 5 February. Brackets around the date are
  stripped first. Anything that matches no format raises `ValueError`.
- `parse_total(value)`: removes `RM`, `MYR`, `$`, commas and spaces, parses the rest as `Decimal`,
  and rounds to cents (half-up). `"RM 1,007.50"` becomes `Decimal("1007.50")`. NaN and Infinity
  are rejected.
- `Receipt`: a Pydantic v2 model with four optional fields. Its `field_validator(..., mode="before")`
  methods run the functions above *before* Pydantic checks types. That means a model can be built
  from raw strings, already-typed values, or JSON, and always ends up normalized.
  - `frozen=True`: receipts are values. Once built they can't be changed by accident.
  - `extra="forbid"`: an unexpected key (e.g. an LLM inventing a `tax` field) is an error, not
    something silently dropped.
- `Receipt.to_comparable()` returns one canonical string per field. For example,
  `{"date": "2018-12-25", "total": "9.00", "company": "AEON CO. (M) BHD", ...}`. Ground truth and
  predictions both go through this, and the eval harness will compare these strings for exact
  matches. Its one extra rule is upper-casing text fields, which is a comparison concern rather
  than a storage concern, so the model itself keeps the original case.

The module docstring lists every normalization rule in plain English. M3's metrics depend on these
rules, so they are written down where they are implemented.

Implementation note: the module uses `import datetime as dt` and writes `dt.date`. A Pydantic field
named `date` with type `date` shadows the type inside the class body, a well-known Pydantic
pitfall; the `dt.` prefix avoids it.

### `src/docextract/sroie/__init__.py`
Re-exports the loader's public API so callers can write `from docextract.sroie import load_split`.

### `src/docextract/sroie/download.py`
The `docextract-download-sroie` command.

1. For each split it downloads one Parquet file from Hugging Face into `data/sroie/raw/`, and skips
   the download if the file is already there (`--force` re-downloads).
   - The URL is **pinned to a commit hash** (`HF_REVISION`), so the data cannot change under us if
     the dataset owner pushes an update.
   - Downloads go to a `.part` file that is renamed only when complete. An interrupted download
     never leaves a file that looks finished.
2. `unpack_split` reads the Parquet file in batches of 64 rows rather than all 300 MB at once. Each
   receipt becomes:
   - `images/<id>.jpg`: the original JPEG bytes, untouched.
   - One line in `labels.jsonl`: the id, the image path, the OCR lines and the raw labels.
3. `polygon_to_box` converts the dataset's 4-corner polygons into simple
   `[x_min, y_min, x_max, y_max]` boxes. Receipts are scanned upright, so the box loses almost
   nothing and is much easier to work with.

Why unpack instead of reading Parquet directly in the loader? Plain JPEGs and JSON lines can be
opened in any image viewer or text editor, diffed, and grepped. That is valuable when debugging
why a field was extracted wrongly. It also means the loader needs no `pyarrow`, and the test
fixture is a small human-readable text file.

### `src/docextract/sroie/loader.py`
It reads the unpacked layout into typed objects.

- `OcrLine(text, box)`: one line of the dataset's OCR.
- `SroieRecord`: one receipt, with these fields:
  - `id`, `split`, `image_path`, `ocr_lines`.
  - `raw_labels`: the labels exactly as written in the dataset.
  - `ground_truth`: the same labels as a normalized `Receipt`.
  - The `ocr_text` property joins the OCR lines with newlines, which is handy as LLM input in M3.

  Keeping both raw and normalized labels makes normalization bugs easy to spot: you can see the
  input and the output side by side.
- `iter_split(split, data_dir)` is a generator that yields records one at a time.
  `load_split(...)` simply wraps it in `list(...)`.
- Failure modes are deliberately loud:
  - An unknown split name raises `ValueError`.
  - A missing `labels.jsonl` raises `FileNotFoundError` with the exact command to run.
  - A missing image raises with the file and line number.
  - A label that can't be normalized raises Pydantic's `ValidationError`.

  A silent partial dataset would quietly change eval scores, which is the worst kind of bug.

### `tests/fixtures/sroie/`
Three **synthetic** receipts in the same layout as the real data: two in train and one in test,
each with an 8x8 white JPEG (332 bytes). They are made up, so we don't redistribute real data in
the repo, and they deliberately cover the awkward cases:

- A `RM 1,007.50` total.
- A `24 MAR 18` date.
- A missing (`null`) address.
- An 8-digit `20180304` date.
- A newline inside an address.
- Mixed-case text.
- A one-decimal total (`99.9`).

### `tests/test_schema.py`
It covers each normalizer:

- Table-driven tests (`pytest.mark.parametrize`) list every date and total format seen in the real
  dataset alongside its expected output.
- Rejection tests cover garbage input.
- Model-level tests check:
  - All fields are optional.
  - Invalid values raise errors that name the field.
  - Unknown fields are rejected.
  - The model is immutable.
  - It survives a JSON round trip.
  - A messy prediction and a clean ground truth compare equal after normalization.

### `tests/test_sroie_loader.py`
It loads the fixture and checks:

- Counts per split.
- Types and box tuples.
- That raw labels are preserved while ground truth is normalized.
- That missing labels become `None`.
- That `iter_split` is lazy.
- Each loud failure mode: unknown split, missing data directory, missing image.

### `tests/test_sroie_download.py`
It builds a two-row Parquet file in a temp directory with the same columns as the real one, runs
`unpack_split`, then loads the result with `load_split`. This tests the whole download-to-load
path **without network access**, so CI stays fast and deterministic. It also checks that the
download URL is pinned to a commit rather than `main`.

---

## 2. Design choices and alternatives

### src layout (`src/docextract/`) vs flat layout (`docextract/` at the root)
With a flat layout, the package folder sits next to your scripts and tests, so Python can import
it "by accident" from the current directory even if it was never installed. Code then works on
your machine but breaks elsewhere, and dependency or packaging mistakes go unnoticed. With the
src layout the package is importable only once it is installed (`uv sync` installs it in
editable mode), so every environment imports it the same way. It also keeps the root clean:
code in `src/`, tests in `tests/`, config at the root. The cost is one extra directory level and
the need for a build backend, which is small. The src layout is also what the Python Packaging
User Guide recommends.

A precise caveat for interviews: an *editable* install points straight at `src/`, so it would not
catch a file that is left out of a built wheel. Catching that needs a test run against
`uv build` output, which is something CI could do in M7.

### uv vs pip (+ venv + pip-tools)
**uv** was chosen because:

- One tool creates the venv, resolves dependencies, writes a lockfile (`uv.lock`) and runs
  commands (`uv run pytest`).
- It is very fast, which matters in CI (M7).
- It reads standard `pyproject.toml`, so there is no lock-in: `pip install -e .` still works.

Plain pip has no built-in lockfile, so you would add pip-tools or hand-maintain
`requirements.txt`. Poetry also locks, but it is slower and historically used its own
non-standard config format.

### Pydantic v2 vs dataclasses / TypedDict / attrs
Dataclasses don't validate or coerce anything: `Receipt(total="RM 5")` would happily store a
string. Pydantic gives us:

- Validation with clear per-field error messages.
- Before-validators for normalization.
- JSON serialization.
- JSON Schema generation (`Receipt.model_json_schema()`).

That last point matters for M3: LLM "structured outputs" APIs take a JSON Schema, and Pydantic
models are the standard way to produce one. v2 rather than v1 because v1 is in maintenance mode
and v2's core is much faster.

### `Decimal` for money vs `float`
Floats are binary and can't represent most decimal fractions exactly: `0.1 + 0.2 == 0.30000000000000004`.
For money that means totals that are "almost" equal, and an eval that marks a correct answer as
wrong. `Decimal("0.10") + Decimal("0.20") == Decimal("0.30")` exactly. We quantize to cents so
that `"60.3"`, `"60.30"` and `"RM 60.30"` all become the same value. Floats coming in are
converted via `str()` first, so `0.1` becomes `Decimal("0.1")` and not the float's long binary
expansion. The alternative of storing integer cents is also correct, but it is less readable
and must be converted back for display.

### Why normalization lives in the schema
The eval harness compares predictions to ground truth. If they are cleaned by different code,
the scores measure the cleaning differences, not the model. Putting normalization in `Receipt`
validators guarantees that **anything that becomes a `Receipt` is normalized the same way**:
dataset labels in M1, LLM outputs in M3, API inputs in M4.

The alternatives were:

- **Normalize inside the eval script.** Then API consumers get un-normalized data, and it is easy
  to forget a path.
- **Normalize in the loader only.** Then predictions would skip it.

One deliberate exception: upper-casing happens only in `to_comparable()`. It is a matching
rule, not a fact about the receipt, so the stored data keeps its original case.

Strictness choice: an unparseable date raises an error instead of being kept as raw text. All
973 SROIE labels parse, so an error means either a new format (add it to `DATE_FORMATS`) or a
model hallucination. Both are things we want to see, not hide.

### Split strategy
We use the **official SROIE split** (626 train and 347 test), as distributed by the
deduplicated mirror. Reasons:

- Results are comparable with published SROIE numbers.
- The split is fixed and documented, so there is no seed to get wrong.
- We verified that no receipt id appears in both splits.

Random re-splitting was rejected because SROIE contains many receipts from the same shops
(e.g. dozens from "99 SPEED MART"). A careless random split doesn't change that, and it loses
comparability.

Rule for the next milestones: **the test split is only for final scoring.** When we iterate on
prompts in M3, we'll carve a small dev set out of *train* (e.g. sorted ids, every 5th one) so we
don't overfit to test.

### JSONL + JPEG files vs keeping Parquet vs one JSON file per receipt
JSONL means one file per split that streams line by line, and the fixture is a single readable
file. One JSON file per receipt would mean about 1,000 tiny files and more glue code. Keeping
Parquet would be more compact, but it would make the loader and the fixtures binary and opaque.
The raw Parquet is cached in `data/sroie/raw/` anyway, so unpacking is cheap to redo.

### Dataset source
SROIE's official site (rrc.cvc.uab.es) requires registration and has no stable direct download
URL, so it is not scriptable. We use the Hugging Face mirror
[`rth/sroie-2019-v2`](https://huggingface.co/datasets/rth/sroie-2019-v2), chosen because it:

- Is public and needs no auth token.
- Is a plain Parquet export: no custom loading script to execute.
- Includes images, OCR lines with boxes, *and* the task-3 labels in one place.
- Matches the official split sizes.
- Has had duplicates removed (per its README, using
  [Losyash/SROIE-datasetv2](https://github.com/Losyash/SROIE-datasetv2)).

We download it with the standard library's `urllib` rather than the `huggingface_hub` or
`datasets` packages, to keep the dependency count and the amount of "magic" low.

---

## 3. Facts about the data (observed on download)

| Split | Records | Missing labels |
|-------|---------|----------------|
| train | 626 | 1 total (empty string), 1 address (null) |
| test  | 347 | none |

- Every image is a JPEG, and every record has OCR lines.
- All 973 dates and totals parse under the rules above. Parsed dates fall between 2016-01-02 and
  2019-03-03, a sanity check that no format was misread as an absurd year.
- Date formats in the labels, most to least common: `DD/MM/YYYY`, `DD-MM-YY`, `DD-MM-YYYY`,
  `DD/MM/YY`, `DD MON YYYY`, then a long tail (`DD/MON/YYYY`, `YYYYMMDD`, `DDMMYYYY`,
  `(DD/MM/YYYY)`, `MON D, YYYY`, two month-first `MM/DD/YYYY`).
- Totals: mostly plain `12.30`, plus `RM12.30`, `RM 12.30`, `$8.20`, `1,007.50`, and three
  negative values (e.g. `-1.73`) that are kept as labelled.
- The labels contain some OCR-style noise of their own: one address reads `B1750 MASAI` where the
  receipt says `81750`. Expect a small ceiling below 100% even for a perfect model.

---

## 4. Likely interview questions

**Q1. Why `Decimal` and not `float` for the total?**
Floats can't represent most decimal fractions exactly, so `0.1 + 0.2 != 0.3`. For money, and
for an eval that does exact matching, that produces false mismatches. `Decimal` is exact in base
10, and quantizing to cents makes `"60.3"` and `"RM 60.30"` identical.

**Q2. Why put normalization in the Pydantic model rather than in the eval code?**
So ground truth and predictions are cleaned by the same code, by construction. If they were
cleaned separately, the F1 score would partly measure differences between two cleaning
functions. It also means API users get clean data. The only comparison-specific rule,
upper-casing, lives in `to_comparable()`.

**Q3. How do you handle ambiguous dates like `05/02/2018`?**
Formats are tried in a fixed order: year-first, then day-first, then month-first. SROIE is
Malaysian, so day-first is the right default. Month-first is only reached when day-first is
impossible, e.g. `12/28/2017`. I verified that every label in the dataset parses and that all
parsed dates land in 2016-2019. For a dataset from another locale, I'd make the order
configurable.

**Q4. What does the src layout buy you?**
The package can't be imported by accident from the current directory; it has to be installed.
So tests, scripts and other machines all import it the same way, and "works on my machine
because of the working directory" bugs disappear. It also separates code (`src/`) from tests and
config. Caveat: an editable install still reads straight from `src/`, so checking the built wheel
itself needs a separate test against `uv build` output.

**Q5. How do tests run without downloading 480 MB?**
A committed fixture of three synthetic receipts in the same on-disk format. The download path is
tested by building a tiny Parquet file in a temp directory and running the real unpack and load
code on it. No network is needed, so CI is fast and deterministic.

**Q6. How do you make the dataset reproducible?**
The download URL is pinned to a specific Hugging Face commit hash, `uv.lock` pins every Python
package, and the official split is used rather than a random one. Downloads write to a `.part`
file first, so an interrupted run can't leave a truncated file behind.

**Q7. What happens if a label (or later, an LLM output) has a value you can't parse?**
`Receipt` raises a `ValidationError` naming the field. That's deliberate: in the loader it
surfaces a new format immediately, and in M3 it will flag hallucinated or malformed outputs,
which we can count as errors or retry. Silently keeping junk would hide problems.

**Q8. Why not just use the `datasets` library?**
It would work, but it is a heavy dependency, caches data in a hidden home-directory location,
and returns generic dicts. Our needs are one HTTP download, one Parquet read and a typed record.
That is about 100 lines I can fully explain, with the data sitting visibly in `data/`.
