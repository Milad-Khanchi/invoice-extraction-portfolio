import { useEffect, useState } from 'react'
import type { Detail } from '../api/extractions'
import { Results, download } from './Results'

function Original({ invoice, onExpired }: { invoice: Detail; onExpired: () => void }) {
  const [page, setPage] = useState(1)
  const [count, setCount] = useState(1)
  const [image, setImage] = useState('')
  const [failed, setFailed] = useState(false)
  const url = `/v1/invoices/${encodeURIComponent(invoice.invoice_id)}/original`

  useEffect(() => {
    if (!invoice.original) return
    const controller = new AbortController()
    const signal = controller.signal
    let resource = ''
    setImage('')
    setFailed(false)
    async function load() {
      const response = await fetch(`${url}?preview=true&page=${page}`, { signal })
      if (response.status === 401) return onExpired()
      if (!response.ok) throw new Error()
      const blob = await response.blob()
      if (signal.aborted) return
      resource = URL.createObjectURL(blob)
      setImage(resource)
      setCount(Number(response.headers.get('X-Page-Count')) || 1)
    }
    load().catch(() => { if (!signal.aborted) setFailed(true) })
    return () => {
      controller.abort()
      if (resource) URL.revokeObjectURL(resource)
    }
  }, [invoice, url, page, onExpired])

  if (!invoice.original) return <p className="paper">This invoice was saved before file retention began. Its extraction is still available.</p>
  return <section className="paper original" aria-label="Original invoice">
    <div className="row">
      <strong>{invoice.original.filename}</strong>
      <a href={url} download>Download original ↓</a>
    </div>
    {count > 1 && <div className="row actions">
      <button type="button" className="secondary" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</button>
      <span>Page {page} of {count}</span>
      <button type="button" className="secondary" disabled={page === count} onClick={() => setPage(page + 1)}>Next</button>
    </div>}
    {failed ? <p role="alert">Preview unavailable. Try downloading the original.</p>
      : image ? <img src={image} alt={`Original invoice page ${page}`} />
        : <p role="status">Loading preview…</p>}
  </section>
}

export function DocumentView({ invoice, onExpired }: { invoice: Detail; onExpired: () => void }) {
  const [raw, setRaw] = useState(false)
  return <div className="document-view">
    <Original invoice={invoice} onExpired={onExpired} />
    <div>
      <div className="row back">
        <button type="button" className="secondary" onClick={() => setRaw(!raw)}>{raw ? 'Show fields' : 'View JSON'}</button>
        {raw && <button type="button" onClick={() => download(invoice.extraction)}>Download JSON ↓</button>}
      </div>
      {raw ? <pre className="paper">{JSON.stringify(invoice.extraction, null, 2)}</pre>
        : <Results result={invoice.extraction} />}
      <section className="paper">
        <h2>Model calls</h2>
        {invoice.attempts.map(a => <p className="row" key={a.attempt_no}>
          <strong>{a.route} · {a.outcome}</strong>
          <small>{a.model} · {a.duration_ms} ms · {a.cost === null ? 'Cost unavailable' : `${a.currency} ${Number(a.cost)}`}</small>
        </p>)}
      </section>
    </div>
  </div>
}
