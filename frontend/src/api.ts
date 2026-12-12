import demoInvoices from '../../sample_data/invoices.csv?raw'
import demoPayments from '../../sample_data/payments.csv?raw'

export type Dataset = 'invoices' | 'payments'
export type Classification = 'RECONCILED' | 'STRONG_MATCH' | 'NEEDS_REVIEW' | 'AMBIGUOUS' | 'REJECTED' | 'UNMATCHED'
type Revision = { revision: string }
type Collection<T> = Revision & { items: T[] }

export type Summary = Revision & {
  as_of: string
  total_invoiced_paise: string
  total_received_paise: string
  total_reconciled_paise: string
  outstanding_paise: string
  unreconciled_received_paise: string
  transactions_requiring_review: number
  overdue_invoices: number
  classification_counts: Record<Classification, number>
}

export type Invoice = {
  invoice_id: string
  customer_name: string
  invoice_date: string
  due_date: string
  amount_paise: string
  active_settlement_id: string | null
  overdue: boolean
}

export type Payment = {
  transaction_id: string
  transaction_date: string
  payer_name: string | null
  description: string | null
  amount_paise: string
  active_settlement_id: string | null
}

type Settlement = {
  settlement_id: string
  transaction_id: string
  invoice_id: string
  reversed_at: string | null
}

type Candidate = {
  invoice_id: string
  transaction_id: string
  score: number
  name_similarity: number
  signals: {name: string; points: number; reason: string}[]
}

type Matches = Revision & {
  as_of: string
  results: {
    transaction_id: string
    classification: Classification
    classification_reason: string
    suggested_invoice_id: string | null
  }[]
  suggestions: Candidate[]
  findings: {
    code: string
    transaction_ids: string[]
    invoice_ids: string[]
    reason: string
    expected_paise?: string
    received_paise?: string
    difference_paise?: string
  }[]
}

type Batch = {
  dataset: Dataset
  filename: string
  outcome: 'accepted' | 'rejected' | 'failed'
  counts: Record<'total' | 'valid' | 'duplicate' | 'imported' | 'invalid' | 'conflict', number | null>
}

export type Activity = {
  event_id: string
  actor: string
  settlement_id: string | null
  previous_state: string | null
  new_state: string
  occurred_at: string
  kind: 'import' | 'approve' | 'reject' | 'reverse'
  transaction_id: string | null
  invoice_id: string | null
  amount_paise: string | null
  note: string | null
  import: Batch | null
  import_id: string | null
  mode: string | null
  evidence: Candidate | null
}

export type UploadResult = Batch & {
  error?: {message: string; details: {row: number | null; message: string; identifier?: string}[]}
}

export function post(body: object): RequestInit {
  return {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}
}

export async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch('/api/v1/' + path, options)
  const data = await response.json().catch(() => null)
  if (!response.ok && !(path === 'imports' && data?.counts)) {
    const message = data?.error?.message ?? 'Cannot reach the local API. Check the backend and retry.'
    throw new Error(response.status === 409 ? message + ' Review the latest records before trying again.' : message)
  }
  if (!data) throw new Error('No response from the local API.')
  return data
}

export function upload(dataset: Dataset, file: File) {
  const form = new FormData()
  form.set('dataset', dataset)
  form.set('file', file)
  return request<UploadResult>('imports', {method: 'POST', body: form})
}

export const demo = {
  invoices: new File([demoInvoices], 'invoices.csv', {type: 'text/csv'}),
  payments: new File([demoPayments], 'payments.csv', {type: 'text/csv'}),
}

export async function loadWorkspace() {
  // A concurrent change can split the requests across two revisions. Retry reads only.
  for (let attempt = 0; attempt < 3; attempt++) {
    const [summary, invoices, payments, settlements, matches, events] = await Promise.all([
      request<Summary>('dashboard'),
      request<Collection<Invoice> & {as_of: string}>('invoices'),
      request<Collection<Payment>>('payments'),
      request<Collection<Settlement>>('settlements'),
      request<Matches>('reconciliations', post({})),
      request<Collection<Activity>>('audit-events'),
    ])
    if ([invoices, payments, settlements, matches, events].every(x => x.revision === summary.revision)
        && invoices.as_of === summary.as_of && matches.as_of === summary.as_of) {
      return {summary, matches, invoices: invoices.items, payments: payments.items,
        settlements: settlements.items, events: events.items}
    }
  }
  throw new Error('Records changed during refresh. Please reload the workspace.')
}

export type Workspace = Awaited<ReturnType<typeof loadWorkspace>>
