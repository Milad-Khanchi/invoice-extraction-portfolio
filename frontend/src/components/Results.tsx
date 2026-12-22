import type { Extraction } from '../api/extractions'

export function download(result: Extraction) {
  const url = URL.createObjectURL(new Blob([`${JSON.stringify(result, null, 2)}\n`], {
    type: 'application/json',
  }))
  const link = document.createElement('a')
  link.href = url
  link.download = 'invoice.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// Duplicate rows and evidence excerpts are valid in a single invoice.
function keyed<T>(items: T[]) {
  const counts = new Map<string, number>()
  return items.map(item => {
    const value = JSON.stringify(item)
    const occurrence = counts.get(value) ?? 0
    counts.set(value, occurrence + 1)
    return { item, key: `${value}:${occurrence}` }
  })
}

export function Results({ result }: { result: Extraction }) {
  const omitted = result.scores.not_applicable
  const fields = [
    ['Invoice number', result.invoice_number], ['Issued', result.invoice_date],
    ['Due date', result.due_date ?? (omitted.includes('due_date') ? 'Not stated' : null)],
    ['Currency', result.currency], ['Subtotal', result.subtotal], ['Tax', result.tax_amount],
  ]
  return <section className="paper" aria-label="Extraction results">
    <div className="row">
      <strong className={result.needs_review ? 'review' : 'ready'}>
        {result.needs_review ? 'Review required' : 'Checks passed'} · {result.scores.overall.toFixed(1)} / 100
      </strong>
      <button type="button" className="secondary" onClick={() => download(result)}>Download JSON ↓</button>
    </div>
    {keyed(result.review_reasons).map(({ item: reason, key }) =>
      <p className="warning" key={key}>{reason.fields.join(', ')} {reason.explanation}</p>)}
    <div className="row title">
      <h2>{result.vendor_name ?? 'Unknown vendor'}</h2>
      <strong>{result.currency} {result.total_amount ?? '—'}</strong>
    </div>
    <dl>{fields.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value ?? '—'}</dd></div>)}</dl>
    {result.line_items.length ? <div className="scroll"><table>
      <thead><tr><th>Description</th><th>Qty</th><th>Unit price</th><th>Amount</th></tr></thead>
      <tbody>{keyed(result.line_items).map(({ item, key }) => <tr key={key}>
        <td>{item.description ?? '—'}</td><td>{item.quantity ?? '—'}</td>
        <td>{item.unit_price ?? '—'}</td><td>{item.total ?? '—'}</td>
      </tr>)}</tbody>
    </table></div> : <p>{omitted.includes('line_items') ? 'Invoice omits item details.' : 'No items recovered.'}</p>}
    <details><summary>Verification scores</summary>
      {Object.entries(result.scores.components).map(([key, value]) =>
        <p className="row" key={key}>{key.replaceAll('_', ' ')}<b>{value?.toFixed(1) ?? 'Excluded'}</b></p>)}
    </details>
    <details><summary>Source evidence</summary>
      {Object.entries(result.evidence).map(([field, refs]) => <div key={field}>
        <h3>{field}</h3>
        {keyed(refs).map(({ item: ref, key }) => <p key={key}><small>Page {ref.page} · {ref.method}</small><br />{ref.excerpt}</p>)}
      </div>)}
    </details>
  </section>
}
