import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { makeDocument, mockFetch } from '../test/fixtures'
import { DocumentListPage } from './DocumentListPage'

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route path="/" element={<DocumentListPage />} />
        <Route path="/documents/:id" element={<p>review page</p>} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('DocumentListPage', () => {
  it('lists documents needing review by default', async () => {
    const calls = mockFetch(() => ({ body: { total: 1, items: [makeDocument()] } }))
    renderPage()

    expect(await screen.findByText('receipt.jpg')).toHaveAttribute('href', '/documents/1')
    expect(screen.getByText('OJC MARKETING SDN BHD')).toBeInTheDocument()
    expect(screen.getByText('193.00')).toBeInTheDocument()
    expect(screen.getByText('date, address')).toBeInTheDocument()
    expect(calls[0].url).toBe('/api/documents?limit=50&status=needs_review')
  })

  it('switches status filter with the tabs', async () => {
    const calls = mockFetch(() => ({ body: { total: 0, items: [] } }))
    renderPage()
    await screen.findByText(/Nothing here/)

    await userEvent.click(screen.getByRole('button', { name: /^Approved/ }))
    await screen.findByText(/Nothing here/)
    expect(calls.at(-1)?.url).toBe('/api/documents?limit=50&status=approved')

    await userEvent.click(screen.getByRole('button', { name: /^All/ }))
    await screen.findByText(/Nothing here/)
    expect(calls.at(-1)?.url).toBe('/api/documents?limit=50')
  })

  it('uploads a file and opens its review page', async () => {
    const calls = mockFetch((_url, init) =>
      init?.method === 'POST'
        ? { status: 201, body: makeDocument({ id: 7 }) }
        : { body: { total: 0, items: [] } },
    )
    const { container } = renderPage()
    await screen.findByText(/Nothing here/)

    const input = container.querySelector('input[type="file"]') as HTMLInputElement
    await userEvent.upload(input, new File(['x'], 'r.png', { type: 'image/png' }))

    expect(await screen.findByText('review page')).toBeInTheDocument()
    const post = calls.find((c) => c.init?.method === 'POST')!
    expect(post.url).toBe('/api/documents')
    expect((post.init!.body as FormData).get('file')).toBeInstanceOf(File)
  })

  it('shows the API error when an upload is rejected', async () => {
    mockFetch((_url, init) =>
      init?.method === 'POST'
        ? { status: 415, body: { detail: 'Unsupported file type.' } }
        : { body: { total: 0, items: [] } },
    )
    const { container } = renderPage()
    await screen.findByText(/Nothing here/)

    const input = container.querySelector('input[type="file"]') as HTMLInputElement
    await userEvent.upload(input, new File(['x'], 'r.png', { type: 'image/png' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Unsupported file type.')
  })
})
