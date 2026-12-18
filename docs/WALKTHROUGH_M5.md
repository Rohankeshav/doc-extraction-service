# M5 walkthrough: Postgres, migrations and Docker

M4 answered one request and forgot it. M5 **remembers**. Every uploaded document is stored with
what was extracted, its confidence, and what a reviewer later corrected. The whole system now
starts with one command:

```bash
docker compose up --build     # Postgres + the API, schema migrated automatically
```

```
                 ┌──────────────────────── docker compose ────────────────────────┐
  curl / UI ───► │  api (FastAPI + Tesseract)  ──SQLAlchemy──►  db (Postgres 16)  │
                 │  alembic upgrade head on start              volume: pgdata    │
                 └─────────────────────────────────────────────────────────────────┘
```

New endpoints:

| Method | Path | What it does |
|---|---|---|
| POST | `/documents` | upload, extract, **store**; returns the stored document (201) |
| GET | `/documents?status=needs_review&limit=50&offset=0` | list, newest first |
| GET | `/documents/{id}` | one document: fields, confidence, OCR lines, review state |
| GET | `/documents/{id}/pages/{page}` | the page as a PNG (for the M6 UI) |
| PUT | `/documents/{id}/review` | save the reviewer's values; status becomes `approved` |

`POST /extract` from M4 still exists, for callers that don't want anything stored.

---

## 1. File by file

### `src/docextract/db.py`
The table definition and connection setup, using SQLAlchemy 2.0's typed ORM (`Mapped[...]`).

**The `documents` table:**

| Column | Type | Why |
|---|---|---|
| `id` | integer PK | simple, ordered |
| `filename` | text | shown in the UI |
| `content_sha256` | text, indexed | the file's fingerprint: finds duplicates, enables caching later |
| `file_data` | bytes, **deferred** | the original file, so the UI can show it; not loaded unless asked for |
| `status` | text, indexed | `needs_review`, `auto_approved` or `approved`; the UI filters on it |
| `extractor` | text | which extractor produced the values (claude / keyword) |
| `fields` | JSONB | exactly what `/extract` returned per field: value, confidence, needs_review, sources |
| `pages` | JSONB | OCR lines per page, for highlighting in the UI |
| `reviewed_fields` | JSONB, nullable | the reviewer's final values; null until reviewed |
| `created_at`, `reviewed_at` | timestamps (timezone-aware) | audit trail |

- **`final_values()`:** the reviewed values if they exist, otherwise the extracted ones.
- **`make_engine(url)`:** creates the database connection pool. Each case is handled separately:
  - **In-memory SQLite (tests):** shares a single connection (`StaticPool`), so every session
    sees the same tables.
  - **File SQLite (local runs):** creates the folder for the file.
  - **Postgres:** uses `pool_pre_ping`, so a database restart doesn't fail the next request.
- **`session_scope`:** one session per request, closed afterwards.

### `alembic.ini`, `alembic/env.py`, `alembic/versions/0001_create_documents_table.py`
**Alembic** manages the schema as *migrations*: numbered Python files that each change the
database one step (create a table, add a column). `alembic upgrade head` applies whichever ones a
database hasn't had yet. The version is recorded in the `alembic_version` table.

- **`env.py`** reads the same `DATABASE_URL` as the app, and points autogenerate at our models.
- **`0001`** was **generated** with `alembic revision --autogenerate`, then **fixed by hand**.
  The generated file referenced an unimported `Text()`, marked the file column nullable, and used
  a SQLite-only default timestamp. Generated migrations are always reviewed, and this is why.
- **Model and migration stay in sync:** `alembic check` and the test `test_migrations.py` both
  confirm the migrated database matches the models exactly, so a model change without a
  migration fails the tests.

### `src/docextract/api/uploads.py` (new, moved from `app.py`)
`process_upload(file, settings, pipeline)` does the upload checks and the pipeline call from M4:
415/413/400/422/502/503. Both `/extract` and `/documents` use it, so the rules can't drift apart.

### `src/docextract/api/documents.py` (new)
The `/documents` endpoints, grouped in an `APIRouter` that `app.py` includes.

- **Sessions:** `get_session` is a FastAPI *dependency*. Each request gets a database session,
  and it is closed afterwards, even on errors.
- **`create_document`:** runs `process_upload`, then stores everything. The status is
  `needs_review` if any field needs review, otherwise `auto_approved`. A failed upload stores
  nothing.
- **`list_documents`:** filters by status, newest first, with `limit` and `offset` pagination
  and a `total` count for the UI.
- **`read_page_image`:** renders the stored file's page to PNG on request. For a PDF, the browser
  gets an image it can draw boxes on.
- **`review_document`:** the reviewer sends a value for **all four fields**; `null` means "not on
  this receipt". The values go through **`Receipt` validation**, the same normalization as labels
  and model output, so a reviewer typing `RM 9` is stored as `9.00`. Invalid values return 422
  with per-field messages. The original extraction is kept, so corrections can be compared with
  it later.

### `src/docextract/api/schemas.py` (extended)
- **`DocumentSummary`:** one list row: id, filename, status, values, fields needing review.
- **`DocumentDetail`:** the summary, plus fields, pages and review info.
- **`DocumentList`:** `total` plus the items.
- **`ReviewRequest`:** all four fields required, `extra="forbid"`.

### `src/docextract/api/settings.py` / `app.py` (changed)
`DATABASE_URL` defaults to `sqlite:///data/docextract.db`, so `uv run docextract-api` works with
no database server. `create_app` gains a `session_factory` parameter: tests pass an in-memory
database, the same dependency-injection idea as the fake pipeline in M4.

### `Dockerfile`
1. **`python:3.12-slim` plus `apt install tesseract-ocr`:** Tesseract is a system program, which
   is exactly the kind of setup a container captures.
2. **uv is copied from its official image.** `uv sync --frozen --no-dev` installs the exact
   locked versions, without test tools.
3. **Layer order:** dependencies are installed *before* the source is copied. Docker caches each
   step, so a code change rebuilds in seconds instead of reinstalling every package.
4. **A non-root user** (`app`): if the process is compromised, it doesn't have root in the
   container.
5. **`HEALTHCHECK`** calls `/health`. `docker compose ps` shows `healthy`.
6. **`CMD`:** `alembic upgrade head && docextract-api`. The schema is always current before the
   server accepts requests.

### `docker-compose.yml`
- **`db`:** `postgres:16`, with data in a named volume (`pgdata`) so it survives restarts. A
  `pg_isready` health check tells compose when it's ready.
- **`api`:** built from the Dockerfile, with `depends_on: db: condition: service_healthy`. The
  API, and its migrations, wait until Postgres actually accepts connections, not just until its
  container started.
- **Settings** come from your shell or `.env`. **Without a key it defaults to the keyword
  extractor**, so `docker compose up` works for anyone who clones the repo. Set
  `DOCEXTRACT_EXTRACTOR=claude` and `ANTHROPIC_API_KEY` in `.env` for the real thing.

### `.dockerignore`, `.env.example`
- **`.dockerignore`** keeps `.git`, `.venv`, `data/` and **`.env`** out of the image. A secret
  copied into an image layer is very hard to remove.
- **`.env.example`** documents the variables. The real `.env` is git-ignored.

### Tests
- **`tests/conftest.py`:** a `session_factory` fixture with a fresh in-memory database per test.
- **`tests/fakes.py`:** fake OCR, fake extractors and tiny documents, now shared by the API tests.
- **`tests/test_documents.py`:**
  - Stored fields and file; auto-approval; failed uploads not stored.
  - Listing order, status filter and pagination; 404s; PNG page rendering.
  - A review normalizes values and approves the document; invalid reviews return 422 with
    per-field errors; reviews require all four fields and reject extras.
- **`tests/test_migrations.py`:** runs `alembic upgrade head`, checks the database matches the
  models, round-trips a row, and downgrades. It runs on SQLite always, and on Postgres too when
  `TEST_DATABASE_URL` is set. CI will set it in M7. It was run here against the compose Postgres.

---

## 2. What was verified

- **Tests:** `uv run pytest` gives 143 passed. With `TEST_DATABASE_URL` pointing at the compose
  Postgres, the migration test passes on both databases.
- **`docker compose up --build`:** both containers report `healthy`, the API logs show
  `alembic upgrade head`, and `alembic_version` is `0001`.
- **End to end against Postgres:**
  1. Uploaded a real SROIE receipt: `needs_review`, because the date's OCR line is low
     confidence.
  2. `PUT /review` with `"total": "RM 193"`: stored as `"193.00"`, status `approved`.
  3. The list filtered by `approved` returns it.
  4. The page endpoint returns a PNG.
  5. `psql` shows the row with JSONB columns.

A VM quirk, not part of the project: this cloud machine had an old firewall table
(`iptables-legacy`) dropping traffic between containers. It was fixed on the machine, with
`iptables-legacy -P FORWARD ACCEPT`. Docker Desktop on a laptop doesn't need this.

---

## 3. Design choices and alternatives

### Postgres vs SQLite vs MongoDB
- **Postgres:** the default choice for a production service. It has transactions, concurrent
  writers, and **JSONB** for the flexible parts (fields, OCR lines) next to normal columns for
  the parts we filter on (status, timestamps).
- **SQLite:** perfect for tests and quick local runs, but a single file with one writer at a time.
- **MongoDB:** would store the JSON naturally, but we'd lose relational features and
  transactions for little gain.

The same SQLAlchemy code runs on SQLite and Postgres, and `JSON().with_variant(JSONB, ...)` picks
the best JSON type for each.

### JSON columns vs a fully relational design
A strictly relational schema would have a `fields` table (document_id, name, value, confidence)
and a `sources` table. That's more joins and more code, for data we always read *together* with
its document. JSONB keeps one row per document. Postgres can still query inside it, e.g.
`reviewed_fields->>'total'`, and index it if needed later.

### Storing the file in the database vs on disk / S3
- **In the database (chosen):** one place to back up, transactional (a row never points to a
  missing file), and no extra service.
- **Downside:** big files bloat the database, which is why the column is `deferred` and uploads
  are capped at 10 MB.
- **At real scale:** files go to object storage (S3, GCS) and the row stores the key. That's a
  small change to `create_document` and `read_page_image`.

### Migrations at container start vs a separate step
`alembic upgrade head && docextract-api` is simple and right for one instance. With many
replicas, several containers would race to migrate at once. Production setups run migrations
once, as a deploy step or a one-off job, before rolling out new containers.

### Synchronous SQLAlchemy
The endpoints are already plain `def`, run in a thread pool (M4), so the normal synchronous
SQLAlchemy API fits. Async SQLAlchemy would only help if the endpoints were `async`, and OCR is
CPU-bound anyway.

---

## 4. Likely interview questions

**Q1. Why Alembic instead of `Base.metadata.create_all()` at startup?**
`create_all` only creates missing tables. It can't add a column to an existing table, rename one,
or migrate data. Alembic records each schema change as a versioned file, applies them in order,
and can roll back. A test checks the migrations produce exactly what the models describe.

**Q2. How do the API and the database start in the right order?**
Compose's `depends_on` with `condition: service_healthy`. Postgres has a `pg_isready` health
check, so the API starts only when the database accepts connections. The API runs
`alembic upgrade head` before starting the server.

**Q3. Why does a review go through the `Receipt` validators?**
So human corrections are normalized exactly like labels and model output. `RM 9` and `9.00`
become the same stored value, and reviewed documents can later be used as labelled data, or as
an eval set, without a separate cleaning step.

**Q4. How do your tests run without Postgres?**
The models are database-agnostic, so the API tests use in-memory SQLite, injected through
`create_app(session_factory=...)`. One test runs the real migrations, and when
`TEST_DATABASE_URL` is set, it also runs them against real Postgres. That's how CI covers
Postgres-specific behaviour.

**Q5. What's in your Dockerfile, and why that order?**
A slim Python base plus Tesseract, then the locked dependencies, then the source. Docker caches
layers, so code changes don't reinstall dependencies. It runs as a non-root user, has a health
check, and runs migrations before the server starts.

**Q6. How would you keep secrets out of the image?**
Secrets are only passed as environment variables at runtime: compose reads them from `.env`,
which is git-ignored and listed in `.dockerignore`. They're never `COPY`'d or set with `ENV` in
the Dockerfile, because image layers are easy to inspect.

**Q7. What would you change for production scale?**
- Files go to object storage instead of the database.
- Migrations run as a separate deploy step.
- A managed Postgres with backups.
- Several API replicas behind a load balancer.
- A job queue for large batches.
- An index on `created_at` if listing becomes slow.
