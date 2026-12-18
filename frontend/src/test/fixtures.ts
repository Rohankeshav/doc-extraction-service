import type { DocumentDetail } from '../api'

export function makeDocument(overrides: Partial<DocumentDetail> = {}): DocumentDetail {
  return {
    id: 1,
    filename: 'receipt.jpg',
    status: 'needs_review',
    extractor: 'keyword-rules',
    created_at: '2026-12-18T01:00:00Z',
    values: { company: 'OJC MARKETING SDN BHD', date: '2019-01-15', address: null, total: '193.00' },
    fields_needing_review: ['date', 'address'],
    fields: {
      company: {
        value: 'OJC MARKETING SDN BHD',
        confidence: 0.92,
        needs_review: false,
        sources: [{ page: 0, box: [80, 119, 329, 140], text: 'OJC MARKETING SDN BHD' }],
      },
      date: {
        value: '2019-01-15',
        confidence: 0.66,
        needs_review: true,
        sources: [{ page: 0, box: [50, 300, 300, 320], text: 'Date : 15/01/2019' }],
      },
      address: { value: null, confidence: 0, needs_review: true, sources: [] },
      total: {
        value: '193.00',
        confidence: 0.93,
        needs_review: false,
        sources: [{ page: 0, box: [60, 700, 320, 720], text: 'TOTAL 193.00' }],
      },
    },
    pages: [[{ text: 'OJC MARKETING SDN BHD', box: [80, 119, 329, 140], confidence: 0.92 }]],
    reviewed_fields: null,
    reviewed_at: null,
    ...overrides,
  }
}

type Handler = (url: string, init?: RequestInit) => { status?: number; body: unknown }

/** Replace fetch with a function that answers from `handler` and records every call. */
export function mockFetch(handler: Handler) {
  const calls: { url: string; init?: RequestInit }[] = []
  const fetchMock = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input)
    calls.push({ url, init })
    const { status = 200, body } = handler(url, init)
    return new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    })
  }
  globalThis.fetch = fetchMock as typeof fetch
  return calls
}
