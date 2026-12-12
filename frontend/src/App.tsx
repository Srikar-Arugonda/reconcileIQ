import { useEffect, useState } from 'react'

const messages = {
  checking: 'Checking the local connection…',
  connected: 'API and SQLite connected',
  unavailable: 'Connection failed. Check that the backend is running.',
}

export default function App() {
  const [status, setStatus] = useState<keyof typeof messages>('checking')

  useEffect(() => {
    if (status !== 'checking') return
    const controller = new AbortController()

    async function checkConnection() {
      try {
        const response = await fetch('/api/v1/health', { signal: controller.signal })
        if (!response.ok) throw new Error('Health check failed')
        const health = await response.json()
        setStatus(health.status === 'ok' && health.database === 'connected'
          ? 'connected'
          : 'unavailable')
      } catch {
        if (!controller.signal.aborted) setStatus('unavailable')
      }
    }

    void checkConnection()
    return () => controller.abort()
  }, [status])

  return (
    <main className="grid min-h-screen place-items-center bg-slate-50 p-6 text-slate-950">
      <section className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-3xl font-semibold tracking-tight">Reconcile<span className="text-teal-700">IQ</span></h1>
        <p role="status" className="mt-4 text-slate-600">{messages[status]}</p>
        {status === 'unavailable' && (
          <button
            className="mt-5 rounded-lg bg-teal-800 px-4 py-2 text-white hover:bg-teal-900"
            onClick={() => setStatus('checking')}
          >
            Retry connection
          </button>
        )}
      </section>
    </main>
  )
}
