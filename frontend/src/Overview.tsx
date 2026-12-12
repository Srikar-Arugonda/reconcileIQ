import {
  ArrowDownLeft, ArrowRight, CheckCheck, CircleCheck, Clock3, FileText, FolderUp,
  History, Layers, ListChecks, Undo2, XCircle,
} from 'lucide-react'
import type {Page} from './App'
import type {Activity, Classification, Workspace} from './api'
import {dateLabel, labels, money, readable} from './format'

const actions = {
  import: ['Import', FolderUp],
  approve: ['Match approved', CircleCheck],
  reject: ['Match rejected', XCircle],
  reverse: ['Approval reversed', Undo2],
} as const

function EventDetails({event}: {event: Activity}) {
  const counts = event.import?.counts
  return <details className="mt-2 text-sm">
    <summary className="cursor-pointer text-teal-800">Event details</summary>
    <p>Event #{event.event_id} · {event.actor} · {event.occurred_at}</p>
    <p>{event.previous_state && readable(event.previous_state) + ' → '}{readable(event.new_state)}</p>
    {counts && <p>{counts.total ?? '—'} rows · {counts.valid ?? '—'} valid</p>}
    {event.evidence && <>
      <strong>Evidence at approval</strong>
      <ul>{event.evidence.signals.map(signal =>
        <li key={signal.name} className="signal">
          {signal.reason} · +{Number(signal.points.toFixed(2))}
        </li>
      )}</ul>
    </>}
    {event.kind === 'approve' && !event.evidence && <p>No score recorded for this approval.</p>}
  </details>
}

export function ActivityList({events, detailed = false}: {events: Activity[]; detailed?: boolean}) {
  if (!events.length) return <div className="empty"><History/>No activity yet</div>
  return <ul className="history">{events.map(event => {
    const [label, Icon] = actions[event.kind]
    const batch = event.import
    const c = batch?.counts
    const time = new Date(event.occurred_at)
    return <li key={event.event_id}>
      <span className="symbol"><Icon size={17}/></span>
      <div className="grow min-w-0">
        <strong>{batch ? readable(batch.dataset) + ' import · ' + batch.outcome : label}</strong>
        {batch && c ? <>
          <p>#{event.import_id} · {batch.filename}</p>
          <p>{c.imported} imported · {c.duplicate ?? '—'} skipped · {c.invalid ?? '—'} invalid · {c.conflict ?? '—'} conflicts</p>
        </> : <>
          <p>{event.transaction_id} → {event.invoice_id} {event.amount_paise && ' · ' + money(event.amount_paise)}</p>
          {event.settlement_id && <p>Settlement #{event.settlement_id}</p>}
          {event.note && <p>{event.note}</p>}
          {event.mode && <p>{readable(event.mode)}{event.evidence && ' · Score ' + event.evidence.score.toFixed(1)}</p>}
        </>}
        {detailed && <EventDetails event={event}/>}
      </div>
      <time dateTime={event.occurred_at}>{time.toLocaleString('en-GB', {
        day:'numeric', month:'short', year:'numeric', hour:'2-digit', minute:'2-digit',
      })}</time>
    </li>
  })}</ul>
}

type OverviewProps = {data: Workspace; go: (page: Page) => void; loadDemo: () => void}

export function Overview({data, go, loadDemo}: OverviewProps) {
  const s = data.summary
  const metrics = [
    ['Total invoiced', s.total_invoiced_paise, FileText, 'blue'],
    ['Total received', s.total_received_paise, ArrowDownLeft, 'teal'],
    ['Reconciled', s.total_reconciled_paise, CheckCheck, 'green'],
    ['Outstanding', s.outstanding_paise, Clock3, 'amber'],
  ] as const
  const breakdown = Object.keys(labels) as Classification[]
  const total = data.payments.length
  let offset = 0
  const segments = breakdown.map(key => {
    const start = offset
    offset += s.classification_counts[key] / (total || 1) * 100
    return 'var(--' + key + ') ' + start + '% ' + offset + '%'
  })
  return <div className="stack">
    {!total && !data.invoices.length && <section className="welcome">
      <div>
        <h2>Start your first reconciliation</h2>
        <p>Import your invoices and bank payments, or try the demo files.</p>
        <div className="actions">
          <button className="btn" onClick={() => go('Imports')}><FolderUp size={16}/>Import files</button>
          <button className="btn translucent" onClick={loadDemo}><Layers size={16}/>Load Demo Data</button>
        </div>
      </div>
      <div className="illustration" aria-hidden="true">
        <div className="sheet back"><FileText/></div>
        <div className="sheet"><span>₹</span><i/><i/><i/><CheckCheck size={39}/></div>
      </div>
    </section>}
    <div className="metrics">
      {metrics.map(([title, value, Icon, color]) => <section className="panel metric" key={title}>
        <h3><span className={'symbol ' + color}><Icon size={19}/></span>{title}</h3>
        <strong>{money(value)}</strong>
      </section>)}
    </div>
    <div className="panel attention">
      <button onClick={() => go('Review')}><ListChecks size={18}/>Pending transactions<b>{s.transactions_requiring_review}</b><ArrowRight size={15}/></button>
      <button onClick={() => go('Review')}>Unreconciled receipts<b>{money(s.unreconciled_received_paise)}</b><ArrowRight size={15}/></button>
      <button onClick={() => go('Invoices')}>Overdue invoices<b>{s.overdue_invoices}</b><ArrowRight size={15}/></button>
    </div>
    <div className="columns">
      <section className="panel">
        <div className="row"><h2>Payment breakdown</h2><button className="link" onClick={() => go('Review')}>Review <ArrowRight size={15}/></button></div>
        <div className="chart">
          <div className="donut" style={{background: total ? 'conic-gradient(' + segments.join(',') + ')' : undefined}}>
            <div><strong>{total}</strong>Payments</div>
          </div>
          <ul>{breakdown.map(key => <li key={key}>
            <i style={{background: 'var(--' + key + ')'}}/>{labels[key]}<b>{s.classification_counts[key]}</b>
          </li>)}</ul>
        </div>
      </section>
      <section className="panel">
        <div className="row"><h2>Recent activity</h2><button className="link" onClick={() => go('Activity')}>View all <ArrowRight size={15}/></button></div>
        <ActivityList events={data.events.slice(0, 3)}/>
      </section>
    </div>
  </div>
}

export function Invoices({data}: {data: Workspace}) {
  const payments = new Map(data.settlements.map(s => [s.settlement_id, s.transaction_id]))
  return <section className="panel table">
    <h2>All invoices ({data.invoices.length})</h2>
    {!data.invoices.length ? <div className="empty">Import invoices to see them here.</div> :
      <table><thead><tr>{['Invoice','Customer','Invoice date','Due date','Amount','Status','Payment'].map(x => <th key={x}>{x}</th>)}</tr></thead>
        <tbody>{data.invoices.map(i => {
          const status = i.active_settlement_id ? 'Paid' : i.overdue ? 'Overdue' : 'Outstanding'
          return <tr key={i.invoice_id}><td>{i.invoice_id}</td><td>{i.customer_name}</td>
            <td>{dateLabel(i.invoice_date)}</td><td>{dateLabel(i.due_date)}</td><td>{money(i.amount_paise)}</td>
            <td><span className={'badge ' + status}>{status}</span></td>
            <td>{i.active_settlement_id ? payments.get(i.active_settlement_id) : '—'}</td></tr>
        })}</tbody>
      </table>}
  </section>
}
