export class SignedOut extends Error {}

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`/v1/${path}`, { ...options, credentials: 'same-origin' })
  if (response.status === 204) return undefined as T
  const data = await response.json().catch(() => null)
  if (response.status === 401 && data?.code === 'authentication_required') {
    throw new SignedOut('Sign in again.')
  }
  if (!response.ok || !data) {
    const message = data?.message ?? 'Cannot reach the invoice service. Check the backend.'
    throw new Error(data?.request_id ? `${message} Request ${data.request_id}` : message)
  }
  return data
}
