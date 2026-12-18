import type { FieldName, FieldResult } from '../api'

const LABELS: Record<FieldName, string> = {
  company: 'Company',
  date: 'Date',
  address: 'Address',
  total: 'Total',
}

const HINTS: Record<FieldName, string> = {
  company: 'As printed, e.g. AEON CO. (M) BHD',
  date: 'Any format: 25/12/2018, 2018-12-25, 24 MAY 2018',
  address: 'One line',
  total: 'e.g. 9.00 or RM 9.00',
}

interface Props {
  name: FieldName
  field: FieldResult
  value: string
  error?: string
  active: boolean
  onChange: (value: string) => void
  onActivate: () => void
}

/** Why a field is (or isn't) flagged, in words a reviewer understands. */
function explain(field: FieldResult): string {
  if (field.value === null) return 'Not found by the extractor'
  if (field.sources.length === 0) return 'Value not found in the document text'
  if (field.needs_review) return `Low OCR confidence (${Math.round(field.confidence * 100)}%)`
  return `${Math.round(field.confidence * 100)}% confidence`
}

export function FieldRow({ name, field, value, error, active, onChange, onActivate }: Props) {
  const id = `field-${name}`
  const className = [
    'field-row',
    field.needs_review ? 'field-flagged' : 'field-ok',
    active ? 'field-active' : '',
  ].join(' ')
  const inputProps = {
    id,
    value,
    placeholder: HINTS[name],
    'aria-invalid': error ? true : undefined,
    'aria-describedby': `${id}-status`,
    onFocus: onActivate,
    onMouseEnter: onActivate,
  }

  return (
    <div className={className}>
      <div className="field-header">
        <label htmlFor={id}>{LABELS[name]}</label>
        <span id={`${id}-status`} className="field-status">
          {field.needs_review ? '⚠ ' : '✓ '}
          {explain(field)}
        </span>
      </div>
      {name === 'address' ? (
        <textarea rows={3} {...inputProps} onChange={(e) => onChange(e.target.value)} />
      ) : (
        <input type="text" {...inputProps} onChange={(e) => onChange(e.target.value)} />
      )}
      {error && <p className="field-error">{error}</p>}
    </div>
  )
}
