import type { Status } from '../api'

const LABELS: Record<Status, string> = {
  needs_review: 'Needs review',
  auto_approved: 'Auto-approved',
  approved: 'Approved',
}

export function StatusBadge({ status }: { status: Status }) {
  return <span className={`badge badge-${status}`}>{LABELS[status]}</span>
}
