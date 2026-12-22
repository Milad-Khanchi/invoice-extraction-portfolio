import { useState, type FormEvent } from 'react'
import { signIn, type Session } from '../api/session'

export function SignIn({ onSuccess }: { onSuccess: (session: Session) => void }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      onSuccess(await signIn(String(form.get('username')), String(form.get('password'))))
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Sign-in failed.')
    } finally {
      setBusy(false)
    }
  }

  return <form className="paper login" onSubmit={submit}>
    <h1>Sign in</h1>
    <p>Open your invoice workspace.</p>
    <label>Username<input autoComplete="username" name="username" maxLength={128} required /></label>
    <label>Password<input autoComplete="current-password" name="password" type="password" maxLength={256} required /></label>
    {error && <p className="warning" role="alert">{error}</p>}
    <button type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in →'}</button>
  </form>
}
