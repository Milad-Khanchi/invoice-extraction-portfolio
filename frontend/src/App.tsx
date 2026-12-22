import { useCallback, useEffect, useState } from 'react'
import { SignedOut } from './api/client'
import { currentSession, signOut, type Session } from './api/session'
import { History } from './components/History'
import { SignIn } from './components/SignIn'
import { Upload } from './components/Upload'

export default function App() {
  const [session, setSession] = useState<Session | null>()
  const [history, setHistory] = useState(false)
  const [error, setError] = useState('')

  const reset = useCallback(() => {
    setSession(null)
    setHistory(false)
    setError('')
  }, [])

  useEffect(() => {
    currentSession().then(setSession).catch(e => {
      if (e instanceof SignedOut) reset()
      else setError('Cannot load the workspace. Check the API and reload.')
    })
  }, [reset])

  async function logout() {
    try {
      await signOut()
      reset()
    } catch {
      setError('Could not sign out. Check the connection and retry.')
    }
  }

  return <>
    <header><div className="row">
      <b><span className="mark">≡</span> Invoice desk</b>
      {session?.user && <div className="row">
        <small>{session.user.tenant_name} · {session.user.username}</small>
        <button type="button" className="secondary" onClick={() => setHistory(!history)}>{history ? 'New invoice' : 'History'}</button>
        <button type="button" className="secondary" onClick={logout}>Sign out</button>
      </div>}
      {session?.mode === 'local' && <small>Local workspace</small>}
    </div></header>
    <main>
      {error && <p role="alert" className="warning">{error}</p>}
      {session === undefined && !error && <p role="status">Loading workspace…</p>}
      {session === null && <SignIn onSuccess={setSession} />}
      {session && (history ? <History onExpired={reset} />
        : <Upload saved={session.mode === 'saved'} onExpired={reset} />)}
    </main>
  </>
}
