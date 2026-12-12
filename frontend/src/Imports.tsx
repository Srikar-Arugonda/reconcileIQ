import {FileText, Landmark, Layers} from 'lucide-react'
import type {Activity, Dataset, UploadResult} from './api'
import {ActivityList} from './Overview'

const schemas = {
  invoices: {
    title: 'Invoices', icon: FileText,
    required: 'invoice_id, customer_name, invoice_date, due_date, amount',
    optional: 'currency',
  },
  payments: {
    title: 'Bank payments', icon: Landmark,
    required: 'transaction_id, transaction_date, amount',
    optional: 'payer_name, description, currency',
  },
}

type Props = {
  events: Activity[]
  results: UploadResult[]
  submit: (dataset: Dataset, file: File) => void
  loadDemo: () => void
}

export default function Imports({events, results, submit, loadDemo}: Props) {
  return <div className="stack">
    <p>UTF-8 CSV · Up to 10 MiB per file and 1,048,576 characters per field. Double any embedded quotes inside quoted fields.</p>
    <div className="columns">
      {(['invoices', 'payments'] as const).map(dataset => {
        const {title, icon: Icon, required, optional} = schemas[dataset]
        const result = results.find(item => item.dataset === dataset)
        const c = result?.counts
        return <section className="panel upload" key={dataset}>
          <h2><Icon size={20}/>{title}</h2>
          <strong>Required columns</strong><code>{required}</code>
          <strong>Optional columns</strong><code>{optional}</code>
          <label className="btn primary">
            Upload {title.toLowerCase()} CSV
            <input type="file" accept=".csv,text/csv" className="sr-only"
              onChange={event => {
                const file = event.target.files?.[0]
                if (file) submit(dataset, file)
                event.target.value = ''
              }}/>
          </label>
          {result && c && <div className="summary">
            <strong>{result.filename} · {result.outcome}</strong>
            <p>{c.total ?? '—'} rows · {c.valid ?? '—'} valid · {c.imported} imported · {c.duplicate ?? '—'} duplicates · {c.invalid ?? '—'} invalid · {c.conflict ?? '—'} conflicts</p>
            {result.error && <div className="errors">
              <strong>{result.error.message}</strong>
              {result.error.details.map((e, i) => <p key={i}>{e.row && 'Row ' + e.row + ' · '}{e.identifier && e.identifier + ' · '}{e.message}</p>)}
            </div>}
          </div>}
        </section>
      })}
    </div>
    <div className="row">
      <p>Use UTF-8 CSV files, YYYY-MM-DD dates and positive INR amounts. One invalid row rejects the whole file.</p>
      <button className="btn" onClick={loadDemo}><Layers size={16}/>Load Demo Data</button>
    </div>
    <section className="panel"><h2>Import history</h2><ActivityList events={events.filter(e => e.import)}/></section>
  </div>
}
