import { useCallback, useEffect, useState } from 'react'
import { SignedOut } from '../api/client'
import { detail, historyPage, type Detail, type Filters, type Summary } from '../api/extractions'
import { DocumentView } from './DocumentView'

const empty = { status: '', q: '', from_date: '', to_date: '' }

export function History({ onExpired }: { onExpired: () => void }) {
  const [rows, setRows] = useState<Summary[]>([])
  const [selected, setSelected] = useState<Detail>()
  const [filters, setFilters] = useState(empty)
  const [draft, setDraft] = useState(empty)
  const [cursor, setCursor] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(async (action: () => Promise<void>) => {
    setBusy(true)
    setError('')
    try {
      await action()
    } catch (e) {
      if (e instanceof SignedOut) return onExpired()
      setError(e instanceof Error ? e.message : 'Could not load invoices.')
    } finally {
      setBusy(false)
    }
  }, [onExpired])

  const list = useCallback((filter: Filters, after = '') => {
    return load(async () => {
      const page = await historyPage(after, filter)
      setRows(previous => after ? [...previous, ...page.items] : page.items)
      setCursor(page.next_cursor)
      setFilters(filter)
    })
  }, [load])

  useEffect(() => { void list(empty) }, [list])

  if (selected) return <>
    <button type="button" className="secondary back" onClick={() => setSelected(undefined)}>← All invoices</button>
    <DocumentView invoice={selected} onExpired={onExpired} />
  </>

  return <>
    <h1>Saved invoices</h1>
    <p>Newest first · {rows.length} loaded</p>
    <section className="paper">
      <form className="filters" onSubmit={event => { event.preventDefault(); void list(draft) }}>
        <label>Vendor or invoice number<input type="search" maxLength={150} value={draft.q}
          onChange={e => setDraft({ ...draft, q: e.target.value })} /></label>
        <label>Status<select value={draft.status} onChange={e => setDraft({ ...draft, status: e.target.value })}>
          <option value="">All statuses</option>
          <option value="ready">Ready</option>
          <option value="needs_review">Needs review</option>
        </select></label>
        <label>Saved from (UTC)<input type="date" value={draft.from_date}
          onChange={e => setDraft({ ...draft, from_date: e.target.value })} /></label>
        <label>Through (UTC)<input type="date" value={draft.to_date} min={draft.from_date}
          onChange={e => setDraft({ ...draft, to_date: e.target.value })} /></label>
        <button type="submit" disabled={busy}>Search</button>
        <button type="button" className="secondary" disabled={busy}
          onClick={() => { setDraft(empty); void list(empty) }}>Clear</button>
      </form>
      {error && <p role="alert" className="warning">{error}</p>}
      {!busy && !error && !rows.length && <p>No matching invoices.</p>}
      {rows.map(row => <button type="button" key={row.invoice_id} className="row history-item" disabled={busy}
        onClick={() => load(async () => setSelected(await detail(row.invoice_id)))}>
        <span>{row.vendor_name || 'Unknown vendor'} · {row.invoice_number || row.invoice_id.slice(0, 8)}
          <br /><small>{new Date(row.created_at).toLocaleString()}</small></span>
        <span className={row.status === 'ready' ? 'ready' : 'review'}>
          {row.status === 'ready' ? 'Ready' : 'Needs review'} · {Number(row.overall_score).toFixed(1)} →
        </span>
      </button>)}
      {busy && <p role="status">Loading…</p>}
      {cursor && <button type="button" className="secondary" disabled={busy} onClick={() => list(filters, cursor)}>Load more</button>}
    </section>
  </>
}
