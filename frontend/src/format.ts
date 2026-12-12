import type {Classification} from './api'

export const labels: Record<Classification, string> = {
  STRONG_MATCH: 'Strong match',
  NEEDS_REVIEW: 'Needs review',
  AMBIGUOUS: 'Ambiguous',
  UNMATCHED: 'Unmatched',
  REJECTED: 'Rejected',
  RECONCILED: 'Reconciled',
}

export function money(paise: string) {
  const amount = BigInt(paise)
  const rupees = (amount / 100n).toLocaleString('en-IN')
  const fraction = String(amount % 100n).padStart(2, '0')
  return '₹' + rupees + '.' + fraction
}

export function dateLabel(value: string) {
  return new Date(value + 'T00:00:00').toLocaleDateString('en-GB', {
    day: 'numeric', month: 'short', year: 'numeric',
  })
}

export function readable(value: string) {
  return value[0].toUpperCase() + value.slice(1).replaceAll('_', ' ').toLowerCase()
}
