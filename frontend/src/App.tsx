import {useEffect, useRef, useState} from 'react'
import {
  Activity, ArrowRight, CalendarDays, CheckCheck, CircleAlert, CircleCheck,
  FileText, FolderUp, LayoutDashboard, LoaderCircle, RefreshCw, X,
} from 'lucide-react'
import {demo, loadWorkspace, post, request, upload, type Dataset, type UploadResult, type Workspace} from './api'
import {dateLabel} from './format'
import {ActivityList, Invoices, Overview} from './Overview'
import Imports from './Imports'
import Review, {type Decision} from './Review'

const navigation = {Overview: LayoutDashboard, Imports: FolderUp, Review: CheckCheck, Invoices: FileText, Activity}
export type Page = keyof typeof navigation

export default function App() {
  const [page, setPage] = useState<Page>('Overview')
  const [data, setData] = useState<Workspace>()
  const [busy, setBusy] = useState(true)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [uploads, setUploads] = useState<UploadResult[]>([])
  const running = useRef(false)

  async function refresh(action?: () => Promise<string>) {
    if (running.current) return
    running.current = true
    setBusy(true)
    setNotice('')
    setError('')
    let failure = ''
    try {
      if (action) setNotice(await action())
    } catch (reason) {
      failure = reason instanceof Error ? reason.message : 'Action failed.'
    }
    try {
      setData(await loadWorkspace())
    } catch (reason) {
      setData(undefined)
      failure += ' ' + (reason instanceof Error ? reason.message : 'Could not refresh records.')
    } finally {
      setError(failure.trim())
      running.current = false
      setBusy(false)
    }
  }

  useEffect(() => { void refresh() }, [])

  function importFiles(files: [Dataset, File][]) {
    setUploads([])
    void refresh(async () => {
      const results: UploadResult[] = []
      for (const [dataset, file] of files) {
        const result = await upload(dataset, file)
        results.push(result)
        setUploads([...results])
      }
      if (results.some(result => result.error)) {
        setPage('Imports')
        throw new Error('Check the import results below. Each file is processed separately.')
      }
      return results.map(r => r.filename + ' · ' + r.counts.imported + ' imported, ' +
        r.counts.duplicate + (r.counts.duplicate === 1 ? ' duplicate skipped' : ' duplicates skipped')).join(' / ')
    })
  }

  function loadDemo() {
    if (window.confirm('Import demo records into this workspace? Use an empty database to reproduce the example totals. Existing records will be kept.')) {
      importFiles([['invoices', demo.invoices], ['payments', demo.payments]])
    }
  }

  function decide(decision: Decision) {
    void refresh(async () => {
      await request(decision.path, post(decision.body))
      return decision.message
    })
  }

  function run() {
    void refresh(async () => {
      setPage('Review')
      return 'Reconciliation refreshed. Review the results below.'
    })
  }

  return <>
    <header>
      <div className="wrap bar">
        <button className="brand" onClick={() => setPage('Overview')}>
          <span><CheckCheck size={24} strokeWidth={2.6}/></span>ReconcileIQ
        </button>
        <nav aria-label="Main">
          {(Object.keys(navigation) as Page[]).map(name => {
            const Icon = navigation[name]
            return <button key={name} onClick={() => {setPage(name); setNotice('')}}
              aria-current={page === name ? 'page' : undefined}><Icon size={17}/>{name}</button>
          })}
        </nav>
        <span className="local"><i/>Local workspace</span>
      </div>
    </header>
    <main className="wrap" aria-busy={busy}>
      <div className="heading">
        <div>
          <h1>{page}</h1>
          {data && <div className="date"><CalendarDays size={15}/>As of {dateLabel(data.summary.as_of)}</div>}
        </div>
        <div className="actions">
          <button className="btn" disabled={busy} onClick={() => refresh()} aria-label="Refresh workspace">
            <RefreshCw size={16} className={busy ? 'animate-spin' : ''}/>
          </button>
          {page === 'Overview' && data && (data.payments.length > 0 || data.invoices.length > 0) && <button className="btn" onClick={() => setPage('Imports')}><FolderUp size={17}/>Import CSV</button>}
          {data && ['Overview','Imports','Review'].includes(page) &&
            <button className="btn primary" disabled={busy || !data.payments.length} onClick={run}>
              Run reconciliation<ArrowRight size={16}/>
            </button>}
        </div>
      </div>
      {busy && <div role="status" className="notice"><LoaderCircle className="animate-spin" size={16}/>Updating workspace…</div>}
      {!busy && (error || notice) && <div className={'notice ' + (error ? 'error' : '')} role={error ? 'alert' : 'status'}>
        {error ? <CircleAlert size={18}/> : <CircleCheck size={18}/>}
        <span>{error || notice}</span>
        {!data && <button className="btn" onClick={() => refresh()}>Retry</button>}
        {data && <button aria-label="Dismiss" onClick={() => {setNotice(''); setError('')}}><X size={16}/></button>}
      </div>}
      {data && <fieldset disabled={busy}>
        {page === 'Overview' && <Overview data={data} go={setPage} loadDemo={loadDemo}/>}
        {page === 'Imports' && <Imports events={data.events} results={uploads} loadDemo={loadDemo}
          submit={(dataset, file) => importFiles([[dataset, file]])}/>}
        {page === 'Review' && <Review data={data} decide={decide}/>}
        {page === 'Invoices' && <Invoices data={data}/>}
        {page === 'Activity' && <section className="panel"><h2>Activity history</h2><ActivityList events={data.events} detailed/></section>}
      </fieldset>}
    </main>
  </>
}
