import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError, listDocuments, uploadDocument } from '../api'
import type { DocumentList, Status } from '../api'
import { StatusBadge } from '../components/StatusBadge'

const TABS: { label: string; status?: Status }[] = [
  { label: 'Needs review', status: 'needs_review' },
  { label: 'Auto-approved', status: 'auto_approved' },
  { label: 'Approved', status: 'approved' },
  { label: 'All' },
]

export function DocumentListPage() {
  const [tab, setTab] = useState(0)
  const [documents, setDocuments] = useState<DocumentList | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const navigate = useNavigate()

  const load = useCallback(() => {
    listDocuments(TABS[tab].status)
      .then(setDocuments)
      .catch(() => setError('Could not load documents. Is the API running?'))
  }, [tab])

  useEffect(load, [load])

  async function handleUpload(file: File) {
    setUploading(true)
    setError(null)
    try {
      const document = await uploadDocument(file)
      navigate(`/documents/${document.id}`)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Upload failed.')
    } finally {
      setUploading(false)
      if (fileInput.current) fileInput.current.value = ''
    }
  }

  return (
    <main className="container">
      <header className="page-header">
        <div>
          <h1>Receipts</h1>
          <p className="subtitle">Check the fields the extractor wasn't sure about.</p>
        </div>
        <label className={`button button-primary ${uploading ? 'button-busy' : ''}`}>
          {uploading ? 'Extracting…' : 'Upload receipt'}
          <input
            ref={fileInput}
            type="file"
            accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff,.bmp,.webp"
            hidden
            disabled={uploading}
            onChange={(e) => e.target.files?.[0] && handleUpload(e.target.files[0])}
          />
        </label>
      </header>

      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}

      <nav className="tabs" aria-label="Filter by status">
        {TABS.map((t, index) => (
          <button
            key={t.label}
            className={index === tab ? 'tab tab-active' : 'tab'}
            aria-pressed={index === tab}
            onClick={() => setTab(index)}
          >
            {t.label}
            {index === tab && documents && <span className="tab-count">{documents.total}</span>}
          </button>
        ))}
      </nav>

      {documents && documents.items.length === 0 && (
        <p className="empty">Nothing here. Upload a receipt to get started.</p>
      )}

      {documents && documents.items.length > 0 && (
        <table className="documents">
          <thead>
            <tr>
              <th>#</th>
              <th>File</th>
              <th>Company</th>
              <th>Date</th>
              <th className="numeric">Total</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {documents.items.map((doc) => (
              <tr key={doc.id}>
                <td>{doc.id}</td>
                <td>
                  <Link to={`/documents/${doc.id}`}>{doc.filename}</Link>
                </td>
                <td>{doc.values.company ?? <span className="missing">missing</span>}</td>
                <td>{doc.values.date ?? <span className="missing">missing</span>}</td>
                <td className="numeric">
                  {doc.values.total ?? <span className="missing">missing</span>}
                </td>
                <td>
                  <StatusBadge status={doc.status} />
                  {doc.status === 'needs_review' && (
                    <span className="review-fields">{doc.fields_needing_review.join(', ')}</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </main>
  )
}
