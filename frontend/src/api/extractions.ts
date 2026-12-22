import { request } from './client'

interface LineItem {
  description: string | null
  quantity: string | null
  unit_price: string | null
  total: string | null
}

export interface Extraction {
  vendor_name: string | null
  invoice_number: string | null
  invoice_date: string | null
  due_date: string | null
  currency: string | null
  subtotal: string | null
  tax_amount: string | null
  total_amount: string | null
  line_items: LineItem[]
  needs_review: boolean
  review_reasons: { code: string; fields: string[]; explanation: string }[]
  scores: { overall: number; components: Record<string, number | null>; not_applicable: string[] }
  evidence: Record<string, { page: number; method: string; excerpt: string }[]>
}

export interface Summary {
  vendor_name: string | null
  invoice_number: string | null
  invoice_id: string
  created_at: string
  status: 'ready' | 'needs_review'
  overall_score: number
}

interface Attempt {
  attempt_no: number
  route: string
  model: string
  duration_ms: number
  outcome: string
  cost: string | null
  currency: string
}

export interface Detail {
  invoice_id: string
  original: { filename: string; media_type: string; size_bytes: number } | null
  extraction: Extraction
  attempts: Attempt[]
}

export async function extract(file: File, key?: string): Promise<Extraction> {
  const body = new FormData()
  body.append('file', file)
  if (key) {
    const data = await request<{ extraction: Extraction }>('invoices', {
      method: 'POST', body, headers: { 'Idempotency-Key': key },
    })
    return data.extraction
  }
  return request<Extraction>('extractions', { method: 'POST', body })
}

export type Filters = { status: string; q: string; from_date: string; to_date: string }

export function historyPage(cursor: string, filters: Filters) {
  const params = new URLSearchParams()
  if (cursor) params.set('cursor', cursor)
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value)
  return request<{ items: Summary[]; next_cursor: string | null }>(`invoices?${params}`)
}

export const detail = (id: string) => request<Detail>(`invoices/${encodeURIComponent(id)}`)
