// Types mirror the FastAPI response models in src/docextract/api/schemas.py.

export const FIELD_NAMES = ['company', 'date', 'address', 'total'] as const
export type FieldName = (typeof FIELD_NAMES)[number]
export type FieldValues = Record<FieldName, string | null>

export type Box = [number, number, number, number] // x_min, y_min, x_max, y_max (pixels)

export interface FieldSource {
  page: number
  box: Box
  text: string
}

export interface FieldResult {
  value: string | null
  confidence: number
  needs_review: boolean
  sources: FieldSource[]
}

export interface OcrLine {
  text: string
  box: Box
  confidence: number | null
}

export type Status = 'needs_review' | 'auto_approved' | 'approved'

export interface DocumentSummary {
  id: number
  filename: string
  status: Status
  extractor: string
  created_at: string | null
  values: FieldValues
  fields_needing_review: FieldName[]
}

export interface DocumentDetail extends DocumentSummary {
  fields: Record<FieldName, FieldResult>
  pages: OcrLine[][]
  reviewed_fields: FieldValues | null
  reviewed_at: string | null
}

export interface DocumentList {
  total: number
  items: DocumentSummary[]
}

export interface FieldError {
  field: FieldName
  message: string
}

export class ApiError extends Error {
  status: number
  detail: unknown

  constructor(status: number, detail: unknown) {
    super(typeof detail === 'string' ? detail : `Request failed (${status})`)
    this.status = status
    this.detail = detail
  }

  /** Per-field messages from a 422 on PUT /review, if that's what this is. */
  get fieldErrors(): FieldError[] {
    return Array.isArray(this.detail) && this.detail.every((d) => 'field' in d)
      ? (this.detail as FieldError[])
      : []
  }
}

const BASE = '/api'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(BASE + path, init)
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    throw new ApiError(response.status, body?.detail ?? response.statusText)
  }
  return body as T
}

export function listDocuments(status?: Status, limit = 50): Promise<DocumentList> {
  const params = new URLSearchParams({ limit: String(limit) })
  if (status) params.set('status', status)
  return request(`/documents?${params}`)
}

export function getDocument(id: number): Promise<DocumentDetail> {
  return request(`/documents/${id}`)
}

export function uploadDocument(file: File): Promise<DocumentDetail> {
  const form = new FormData()
  form.append('file', file)
  return request('/documents', { method: 'POST', body: form })
}

export function reviewDocument(id: number, values: FieldValues): Promise<DocumentDetail> {
  return request(`/documents/${id}/review`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(values),
  })
}

export function pageImageUrl(id: number, page: number): string {
  return `${BASE}/documents/${id}/pages/${page}`
}
