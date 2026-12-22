import { request } from './client'

export interface Account {
  username: string
  tenant_name: string
  user_id: string
  tenant_id: string
}

export type Session = { mode: 'local'; user: null } | { mode: 'saved'; user: Account }

export const currentSession = () => request<Session>('session')
export const signOut = () => request<void>('session', { method: 'DELETE' })
export const signIn = (username: string, password: string) => request<Session>('session', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ username, password }),
})
