# M6 walkthrough: the React + TypeScript review UI

M6 is the **human in the loop**. The extractor is never 100% right, and M4 already flags the
fields it's unsure about. M6 gives a person a fast way to check exactly those fields and correct
them.

```
docker compose up --build   →   http://localhost:3000
```

**List screen:** tabs for *Needs review / Auto-approved / Approved / All*, an **Upload receipt**
button, and a table showing company, date and total, plus which fields need review.

**Review screen:**
- **Left:** the receipt image. When you focus or hover a field, a **box highlights the OCR line
  the value came from**, and the image scrolls to it.
- **Right:** the four fields as editable inputs:
  - Each field is **green** (trusted) or **amber** (needs review), with the reason in plain words
    ("Low OCR confidence (66%)", "Value not found in the document text", "Not found by the
    extractor").
  - **Approve**, or **Ctrl/⌘ + Enter**, saves the corrections and jumps straight to the next
    receipt that needs review.
  - Invalid values are shown next to the field (e.g. "unrecognized date format: 'yesterday'").

A recorded walkthrough of this flow is attached to the PR.

```
Browser ──► web (nginx :3000) ──/api/*──► api (FastAPI :8000) ──► db (Postgres)
              static React build            same endpoints as M5
```

---

## 1. File by file (`frontend/`)

### Tooling
- **Vite** (`vite.config.ts`): the dev server and production bundler.
  - In development, the UI runs on `:5173` and **proxies `/api/*` to FastAPI on `:8000`**, with
    the prefix removed. The browser only ever talks to one origin, so no CORS configuration is
    needed.
  - Vite also configures **Vitest** to use `jsdom`, a simulated browser.
- **TypeScript** in strict-ish mode (`noUnusedLocals`, etc.). `npm run typecheck` runs `tsc -b`.
- **oxlint** (`npm run lint`): a fast linter that includes React rules. It flagged two `setState`
  calls inside effects, which were fixed; see `ReviewPage`.
- **react-router-dom:** two routes, `/` and `/documents/:id`.

### `src/api.ts`: the only file that knows about HTTP
- **TypeScript types that mirror the FastAPI response models** (`DocumentDetail`, `FieldResult`,
  ...). If the backend changes shape, the compiler points at every place in the UI to update.
- **`request()`:** wraps `fetch`, parses the JSON, and throws an `ApiError` (status + detail) for
  non-2xx responses.
- **`ApiError.fieldErrors`:** turns the backend's 422 `[{field, message}]` into per-field
  messages.
- **One function per endpoint:** `listDocuments`, `getDocument`, `uploadDocument` (multipart
  `FormData`), `reviewDocument`, `pageImageUrl`.

### `src/main.tsx`
Mounts the app with `BrowserRouter` and the two routes.

### `src/pages/DocumentListPage.tsx`
- **Tabs set a status filter,** and an effect re-fetches when the tab changes.
- **Upload:** a hidden `<input type="file">` inside a styled label.
  - On success it **navigates straight to the new document's review page**.
  - On failure it shows the API's message, e.g. "Unsupported file type."
- **Table:** one row per document, with "missing" in grey for empty values, and the list of
  fields needing review next to the status badge.

### `src/pages/ReviewPage.tsx`
- **`ReviewRoute`** renders `<ReviewPage key={id} id={id} />`. The `key` makes React build a
  fresh component for each document, so state (form values, errors, active field) can't leak from
  one receipt to the next. This replaced a "reset state in an effect" pattern that the linter
  flagged.
- **Form state** is a string per field. `toForm` turns `null` into `''`, and `fromForm` turns an
  empty box back into `null`, which means "this receipt doesn't show it".
- **`activate(field)`** sets the active field *and* jumps to the page its source is on. This
  happens in the event handler rather than in an effect, which is React's recommended pattern.
  When a document loads, the first flagged field is activated.
- **`approve()`:**
  1. Sends `PUT /documents/{id}/review` with all four values.
  2. Asks for the next `needs_review` document and navigates there. If there are none, it goes
     back to the list.
  3. On a 422, it shows each message under its field and marks the input `aria-invalid`.
- **Ctrl/⌘ + Enter** submits from anywhere in the form.

### `src/components/PageViewer.tsx`: highlighting on the image
- **Boxes are in the image's own pixels** (what OCR reports). An `<svg>` with
  `viewBox="0 0 naturalWidth naturalHeight"` and `preserveAspectRatio="none"` is stretched over
  the displayed image. The browser maps image coordinates to screen coordinates at any size, with
  no scaling code of ours.
- **Layout:** the scrolling container and the positioned canvas are **two separate divs**. The
  first version used one div, and the recorded walkthrough showed the boxes drifting upward on
  tall receipts: the overlay was stretched to the visible area instead of the whole image.
- **An effect scrolls the first highlighted line to the middle of the viewer.** This is a valid
  use of an effect: it synchronizes with the DOM, an external system.

### `src/components/FieldRow.tsx`
- One field: label, input (a textarea for address), status line and error.
- **`explain()`** turns the API's numbers into a reason a reviewer understands.
- **Accessibility:** the input is linked to its label (`htmlFor`/`id`) and to its status text
  (`aria-describedby`), and errors set `aria-invalid`. The tests find inputs *by label*, the way a
  user, or a screen reader, would.

### `src/components/StatusBadge.tsx`, `src/index.css`
- The badge and the styling: plain CSS with a few variables. No UI framework, so there's nothing
  to learn or explain beyond CSS.
- **Colour meanings:** green is trusted, amber needs review, blue is the active highlight.

### Docker: `frontend/Dockerfile`, `frontend/nginx.conf`
- **Multi-stage build:** a `node:22-alpine` stage runs `npm ci && npm run build`, then only the
  static `dist/` is copied into a small `nginx:alpine` image. No Node.js in production.
- **nginx:**
  - Forwards `/api/` to `http://api:8000/`, the same contract as the Vite proxy.
  - Allows 10 MB uploads.
  - Falls back to `index.html` for client-side routes, so refreshing `/documents/3` works.
- **`docker-compose.yml`** gains a `web` service on port 3000.

### Backend change
Review errors now drop Pydantic's `"Value error, "` prefix. The UI shows
"unrecognized date format: 'yesterday'" instead of "Value error, unrecognized date format: …".

### Tests (`npm test`, Vitest + React Testing Library)
`src/test/fixtures.ts` has a sample document and **`mockFetch`**, which replaces `fetch` and
records calls. The components run their real code, and only the network is faked.

- **`DocumentListPage.test.tsx`:**
  - Loads "needs review" by default, with the right URL.
  - The tabs change the filter.
  - An upload sends `FormData` and opens the review page.
  - An upload error is shown.
- **`ReviewPage.test.tsx`:**
  - Values and reasons are shown.
  - The highlight follows the active field, with its position checked.
  - Approving sends the edited values (an emptied box becomes `null`) and moves to the next
    document.
  - Ctrl+Enter with an empty queue returns to the list.
  - 422 errors appear under the right field.
  - A missing document shows an error.

---

## 2. What was verified

- **Checks:** `npm run typecheck`, `npm run lint` and `npm test` (10 passed) are clean, and
  `npm run build` produces a 265 kB JS bundle (84 kB gzipped).
- **`docker compose up --build`:** all three services start.
  - `localhost:3000/` serves the app.
  - `localhost:3000/documents/1` (a client-side route) serves the app too.
  - `localhost:3000/api/health` reaches FastAPI through nginx.
- **End to end:** Playwright in headless Chromium against the compose stack, with 8 real SROIE
  test receipts uploaded, and the run recorded. The flow:
  1. The list loads.
  2. Opening a receipt highlights its Date line.
  3. Hovering Total scrolls to and highlights the total lines.
  4. Typing "yesterday" is rejected next to the field.
  5. Entering "15/01/2019" and pressing Ctrl+Enter approves it and opens the next receipt.
  6. The Approved tab shows it with the normalized date `2019-01-15`.

  The recording caught the box-offset bug described above. It was fixed and re-recorded.

---

## 3. Design choices and alternatives

### React + Vite vs Next.js vs server-rendered templates
- **The UI is a small client-side app behind an API**, so Vite + React is the lightest fit.
- **Next.js** adds server rendering and routing conventions we don't need, since the API is
  already FastAPI.
- **Server templates** (Jinja + HTMX) would work, but the role targets often list React +
  TypeScript explicitly.

### No state library, no UI kit
Two screens with local state need nothing beyond `useState`. Redux, React Query or MUI would add
concepts to explain without solving a problem we have. React Query would become worthwhile with
caching, background refetching and many screens.

### Proxy vs CORS
Serving the UI and the API under one origin (the Vite proxy in development, nginx in Docker) means
no CORS headers and no API URL baked into the build. The alternative is enabling FastAPI's
`CORSMiddleware` and configuring the API URL per environment.

### Approve sends all four fields
The review endpoint requires every field. The reviewer is confirming the whole receipt, not
patching one value, so a field they never looked at can't keep a stale value by accident. It's
also what makes reviewed documents usable as labelled data.

---

## 4. Likely interview questions

**Q1. How does the highlight end up in the right place at any screen size?**
OCR boxes are in image pixels. I draw them in an SVG whose `viewBox` is the image's natural size,
stretched exactly over the displayed image, so the browser does the scaling. The image and the SVG
share a wrapper that is exactly the image's size. My first version got this wrong: the overlay was
sized to the scroll area, and the recorded end-to-end run showed the boxes drifting. I fixed it
and re-recorded.

**Q2. How do you test React components that call an API?**
React Testing Library renders the real components in jsdom, and I replace `fetch` with a small
mock that returns canned JSON and records the requests. Tests interact the way a user does: find
inputs by label, type, click, press Ctrl+Enter. They assert on what's visible and on the request
body sent to the API.

**Q3. Why does each review page get a `key`?**
Navigating from `/documents/1` to `/documents/2` reuses the same component, so the old form values
and errors would linger. A `key` equal to the id tells React it's a different component, so React
builds it fresh. It's simpler and less error-prone than resetting state in an effect, and the
linter flags that pattern.

**Q4. How do backend validation errors reach the right input?**
The API returns 422 with `[{field, message}]`. `ApiError.fieldErrors` maps that to an object keyed
by field, and each `FieldRow` shows its message and sets `aria-invalid`. The values themselves are
normalized server-side by the same `Receipt` validators, so `RM 9` typed by a reviewer is stored
as `9.00`.

**Q5. How is the UI deployed?**
A multi-stage Docker build: Node builds the static files, and nginx serves them. nginx also
proxies `/api` to the FastAPI container and falls back to `index.html` for client-side routes. The
production image contains no Node.js.

**Q6. What would you add next?**
- Keyboard shortcuts to move between fields.
- Showing the OCR text of the highlighted line.
- Click-to-fill: click a line on the image to copy its text into the active field.
- A metrics view: how often reviewers change each field, which shows where the extractor is
  weakest.
- Exporting approved documents as a new labelled eval set.
