import {useState} from 'react'
import {ArrowRight, Check, ChevronRight, Undo2, X} from 'lucide-react'
import type {Payment, Workspace} from './api'
import {dateLabel, labels, money, readable} from './format'

export type Decision = {path: string; body: object; message: string}
type Props = {data: Workspace; decide: (decision: Decision) => void}

function Details({data, payment, reason, decide}: Props & {payment: Payment; reason: string}) {
  const [selected, setSelected] = useState('')
  const [manual, setManual] = useState('')
  const [note, setNote] = useState('')
  const id = payment.transaction_id
  const settlement = data.settlements.find(s => s.settlement_id === payment.active_settlement_id)
  const candidates = data.matches.suggestions.filter(s => s.transaction_id === id)
  const findings = data.matches.findings.filter(f => f.transaction_ids.includes(id))
  const open = data.invoices.filter(i => !i.active_settlement_id && i.amount_paise === payment.amount_paise)
  const pair = {transaction_id: id, invoice_id: manual || selected, revision: data.summary.revision}
  const noteBody = note.trim() ? {note: note.trim()} : {}

  function confirm(action: 'approve' | 'reject' | 'undo') {
    const target = settlement?.invoice_id ?? pair.invoice_id
    if (!target) return
    const question = readable(action) + ' match between ' + id + ' and ' + target + ' for ' + money(payment.amount_paise) + '?'
    if (!window.confirm(question)) return
    if (action === 'undo' && settlement) {
      decide({path: 'settlements/' + settlement.settlement_id + '/reversal', body: noteBody, message: 'Approval reversed.'})
    } else if (action === 'reject') {
      decide({path: 'rejections', body: {...pair, ...noteBody}, message: 'Suggestion rejected.'})
    } else if (action === 'approve') {
      decide({path: 'settlements', body: {...pair, mode: manual ? 'manual' : 'suggested'}, message: 'Match approved.'})
    }
  }

  return <aside className="panel details">
    <div className="row"><h2>{id}</h2><strong>{money(payment.amount_paise)}</strong></div>
    <p>{dateLabel(payment.transaction_date)} · {payment.payer_name || 'Payer unavailable'}</p>
    <p>{payment.description || 'No description'}</p>
    {(!findings.length || settlement) && <p><strong>Why this status? </strong>{reason}</p>}
    {findings.map((f, index) => <div className="finding" key={index}>
      <strong>{readable(f.code)}</strong>
      <p>{f.reason}</p>
      <p>{[...f.invoice_ids, ...f.transaction_ids.filter(other => other !== id)].join(' · ')}</p>
      {f.expected_paise && f.received_paise && f.difference_paise && <p>
        Expected {money(f.expected_paise)} · Received {money(f.received_paise)} ·
        {f.code === 'UNDERPAYMENT' ? ' Shortfall ' : ' Excess '}{money(f.difference_paise)}
      </p>}
    </div>)}
    {settlement ? <h3>Approved against {settlement.invoice_id}</h3> : <>
      {candidates.length > 0 && <h3>Select a suggestion</h3>}
      {candidates.map(candidate => {
        const invoice = data.invoices.find(i => i.invoice_id === candidate.invoice_id)!
        return <label className="candidate" key={invoice.invoice_id}>
          <span className="row"><input type="radio" name="candidate" checked={selected === invoice.invoice_id}
            onChange={() => {setSelected(invoice.invoice_id); setManual('')}}/>
            <strong className="grow">{invoice.invoice_id} · {invoice.customer_name}</strong>
            <b>Score {Number(candidate.score.toFixed(2))}</b>
          </span>
          <p>{money(invoice.amount_paise)} · Issued {dateLabel(invoice.invoice_date)} · Due {dateLabel(invoice.due_date)}</p>
          {candidate.signals.map(signal => <span key={signal.name} className="row signal">
            <span>{signal.reason}{signal.name === 'customer_name' && ' (' + candidate.name_similarity.toFixed(1) + '/100)'}</span>
            <b>+{Number(signal.points.toFixed(2))}</b>
          </span>)}
        </label>
      })}
      <label>Manual selection
        <select value={manual} onChange={event => {setManual(event.target.value); setSelected('')}}>
          <option value="">{open.length ? 'Select an equal-amount invoice' : 'No eligible open invoices'}</option>
          {open.map(i => <option key={i.invoice_id} value={i.invoice_id}>{i.invoice_id} · {i.customer_name} · Due {dateLabel(i.due_date)}</option>)}
        </select>
      </label>
    </>}
    {(settlement || selected) && <label>{settlement ? 'Undo' : 'Rejection'} note (optional)
      <input value={note} onChange={e => setNote(e.target.value)}/>
    </label>}
    <div className="actions">
      {settlement ? <button className="btn" onClick={() => confirm('undo')}><Undo2 size={16}/>Undo approval</button> : <>
        <button className="btn primary" disabled={!pair.invoice_id} onClick={() => confirm('approve')}><Check size={16}/>Approve match</button>
        <button className="btn" disabled={!selected} onClick={() => confirm('reject')}><X size={16}/>Reject</button>
      </>}
    </div>
  </aside>
}

export default function Review({data, decide}: Props) {
  const [paid, setPaid] = useState(false)
  const [id, setId] = useState('')
  const payments = data.payments.filter(payment => Boolean(payment.active_settlement_id) === paid)
  const selected = payments.find(payment => payment.transaction_id === id) ?? payments[0]
  const results = new Map(data.matches.results.map(r => [r.transaction_id, r]))
  return <div className="review">
    <section className="panel queue">
      <div className="actions tabs">
        {[false, true].map(value => <button key={String(value)} aria-pressed={paid === value}
          onClick={() => {setPaid(value); setId('')}}>{value ? 'Reconciled' : 'Pending'}</button>)}
      </div>
      {!payments.length && <p className="empty">No {paid ? 'reconciled' : 'pending'} payments.</p>}
      {payments.map(payment => {
        const result = results.get(payment.transaction_id)!
        return <button className="payment" key={payment.transaction_id}
          aria-pressed={selected === payment} onClick={() => setId(payment.transaction_id)}>
          <span className="row"><strong>{payment.transaction_id}</strong>
            <b>{money(payment.amount_paise)}</b></span>
          <span>{payment.description || payment.payer_name || 'No description'}</span>
          <span className="row">
            <span className={'badge ' + result.classification}>{labels[result.classification]}</span>
            {result.suggested_invoice_id && <><ArrowRight size={14}/>{result.suggested_invoice_id}</>}
            <span className="ml-auto">{dateLabel(payment.transaction_date)}</span><ChevronRight size={15}/>
          </span>
        </button>
      })}
    </section>
    {selected && <Details key={JSON.stringify([data.summary.revision, selected.transaction_id])}
      data={data} payment={selected} reason={results.get(selected.transaction_id)!.classification_reason} decide={decide}/>}
  </div>
}
