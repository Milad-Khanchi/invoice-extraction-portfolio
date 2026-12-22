import { useRef, useState } from 'react'
import { extract, type Extraction } from '../api/extractions'
import { SignedOut } from '../api/client'
import { Results } from './Results'

export function Upload({ saved, onExpired }: { saved: boolean; onExpired: () => void }) {
  const key = useRef<string | undefined>(undefined)
  const picker = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File>()
  const [result, setResult] = useState<Extraction>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  function choose(files: FileList | null) {
    if (busy || !files?.length) return
    const next = files[0]
    const invalid = files.length !== 1 || !/\.(pdf|png|jpe?g)$/i.test(next.name)
      || next.size === 0 || next.size > 20 * 1024 ** 2
    key.current = saved && !invalid ? crypto.randomUUID() : undefined
    setResult(undefined)
    setFile(invalid ? undefined : next)
    setError(invalid ? 'Choose one nonempty PDF, PNG or JPEG up to 20 MiB.' : '')
  }

  async function run() {
    if (!file || busy) return
    setBusy(true)
    setError('')
    try {
      setResult(await extract(file, key.current))
    } catch (e) {
      if (e instanceof SignedOut) return onExpired()
      setError(e instanceof Error ? e.message : 'Extraction failed.')
    } finally {
      setBusy(false)
    }
  }

  return <>
    <h1>Extract an invoice</h1>
    <p>{saved ? 'Workspace members can reopen the original file, extracted fields and evidence in History.' : 'Check amounts, inspect source evidence and export structured JSON.'}</p>
    <section className="paper">
      <input ref={picker} type="file" hidden accept=".pdf,.png,.jpg,.jpeg"
        onChange={e => { choose(e.target.files); e.target.value = '' }} />
      <button type="button" className="drop" disabled={busy} onClick={() => picker.current?.click()}
        onDragOver={e => e.preventDefault()}
        onDrop={e => { e.preventDefault(); choose(e.dataTransfer.files) }}>
        <svg width="48" height="50" viewBox="0 0 48 50" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
          <path d="M9 3h20l10 10v31H9zM29 3v11h10M15 20h17M15 26h10M15 32h6"/>
          <circle cx="36" cy="37" r="10" fill="#12644e"/><path d="M36 42V32m-4 4 4-4 4 4" stroke="white"/>
        </svg>
        <strong>{file?.name ?? 'Drop your invoice here or browse files'}</strong>
        <small>{file ? 'Choose a different file' : 'PDF, PNG or JPEG · Up to 20 MiB'}</small>
      </button>
      <div className="row actions">
        <small>Extraction sends text to OpenRouter and may send images if vision is enabled. Charges apply.</small>
        <button type="button" disabled={!file || busy || !!result} onClick={run}>{busy ? 'Extracting…' : result ? (saved ? 'Saved ✓' : 'Extracted ✓') : 'Extract invoice →'}</button>
      </div>
      {error && <p role="alert" className="warning">{error}</p>}
    </section>
    <div aria-live="polite">{result && <Results result={result} />}</div>
  </>
}
