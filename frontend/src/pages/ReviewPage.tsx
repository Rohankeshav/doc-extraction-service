import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  ApiError,
  FIELD_NAMES,
  getDocument,
  listDocuments,
  pageImageUrl,
  reviewDocument,
} from '../api'
import type { DocumentDetail, FieldName, FieldValues } from '../api'
import { FieldRow } from '../components/FieldRow'
import { PageViewer } from '../components/PageViewer'
import { StatusBadge } from '../components/StatusBadge'

type FormValues = Record<FieldName, string>

function toForm(values: FieldValues): FormValues {
  return Object.fromEntries(FIELD_NAMES.map((name) => [name, values[name] ?? ''])) as FormValues
}

function fromForm(form: FormValues): FieldValues {
  // An empty box means "this receipt doesn't show it".
  return Object.fromEntries(
    FIELD_NAMES.map((name) => [name, form[name].trim() === '' ? null : form[name]]),
  ) as FieldValues
}

/** Remounts the page for each document id, so no state leaks from one document to the next. */
export function ReviewRoute() {
  const id = Number(useParams().id)
  return <ReviewPage key={id} id={id} />
}

export function ReviewPage({ id }: { id: number }) {
  const navigate = useNavigate()
  const [document, setDocument] = useState<DocumentDetail | null>(null)
  const [form, setForm] = useState<FormValues | null>(null)
  const [errors, setErrors] = useState<Partial<Record<FieldName, string>>>({})
  const [loadError, setLoadError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [activeField, setActiveField] = useState<FieldName | null>(null)
  const [page, setPage] = useState(0)

  useEffect(() => {
    getDocument(id)
      .then((doc) => {
        setDocument(doc)
        setForm(toForm(doc.values))
        // Start on the first field that needs attention.
        const first = FIELD_NAMES.find((name) => doc.fields[name].needs_review)
        if (first) activate(first, doc)
      })
      .catch((err) =>
        setLoadError(
          err instanceof ApiError && err.status === 404
            ? 'Document not found.'
            : 'Could not load document.',
        ),
      )
  }, [id])

  /** Highlight a field's source boxes, jumping to the page it was found on. */
  function activate(name: FieldName, doc: DocumentDetail) {
    setActiveField(name)
    const source = doc.fields[name].sources[0]
    if (source) setPage(source.page)
  }

  async function approve() {
    if (!form || saving) return
    setSaving(true)
    setErrors({})
    try {
      await reviewDocument(id, fromForm(form))
      const queue = await listDocuments('needs_review', 2)
      const next = queue.items.find((doc) => doc.id !== id)
      navigate(next ? `/documents/${next.id}` : '/')
    } catch (err) {
      if (err instanceof ApiError && err.fieldErrors.length > 0) {
        setErrors(Object.fromEntries(err.fieldErrors.map((e) => [e.field, e.message])))
      } else {
        setErrors({ company: 'Could not save. Try again.' })
      }
    } finally {
      setSaving(false)
    }
  }

  if (loadError) {
    return (
      <main className="container">
        <p className="alert" role="alert">{loadError}</p>
        <Link to="/">← Back to receipts</Link>
      </main>
    )
  }
  if (!document || !form) return <main className="container">Loading…</main>

  const boxes = activeField
    ? document.fields[activeField].sources.filter((s) => s.page === page).map((s) => s.box)
    : []

  return (
    <main className="container review">
      <header className="page-header">
        <div>
          <Link to="/" className="back">← Receipts</Link>
          <h1>
            {document.filename} <StatusBadge status={document.status} />
          </h1>
          <p className="subtitle">
            Extracted by {document.extractor}
            {document.reviewed_at && ` · reviewed ${new Date(document.reviewed_at).toLocaleString()}`}
          </p>
        </div>
      </header>

      <div className="review-grid">
        <section className="review-page" aria-label="Receipt image">
          <PageViewer
            src={pageImageUrl(document.id, page)}
            boxes={boxes}
            alt={`Page ${page + 1} of ${document.filename}`}
          />
          {document.pages.length > 1 && (
            <div className="pager">
              <button disabled={page === 0} onClick={() => setPage(page - 1)}>‹ Prev</button>
              <span>Page {page + 1} of {document.pages.length}</span>
              <button disabled={page === document.pages.length - 1} onClick={() => setPage(page + 1)}>Next ›</button>
            </div>
          )}
        </section>

        <form
          className="review-form"
          onSubmit={(e) => {
            e.preventDefault()
            approve()
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) approve()
          }}
        >
          {FIELD_NAMES.map((name) => (
            <FieldRow
              key={name}
              name={name}
              field={document.fields[name]}
              value={form[name]}
              error={errors[name]}
              active={activeField === name}
              onChange={(value) => setForm({ ...form, [name]: value })}
              onActivate={() => activate(name, document)}
            />
          ))}
          <div className="form-actions">
            <button type="submit" className="button button-primary" disabled={saving}>
              {saving ? 'Saving…' : 'Approve'}
            </button>
            <span className="shortcut">or Ctrl/⌘ + Enter</span>
          </div>
        </form>
      </div>
    </main>
  )
}
