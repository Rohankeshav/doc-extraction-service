import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { makeDocument, mockFetch } from '../test/fixtures'
import { ReviewRoute } from './ReviewPage'

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/documents/1']}>
      <Routes>
        <Route path="/" element={<p>list page</p>} />
        <Route path="/documents/:id" element={<ReviewRoute />} />
      </Routes>
    </MemoryRouter>,
  )
}

/** jsdom doesn't load images; pretend the page image finished loading at 400x800. */
function loadImage() {
  const image = screen.getByRole('img') as HTMLImageElement
  Object.defineProperty(image, 'naturalWidth', { value: 400 })
  Object.defineProperty(image, 'naturalHeight', { value: 800 })
  fireEvent.load(image)
}

describe('ReviewPage', () => {
  it('shows extracted values and explains why fields are flagged', async () => {
    mockFetch(() => ({ body: makeDocument() }))
    renderPage()

    expect(await screen.findByLabelText('Company')).toHaveValue('OJC MARKETING SDN BHD')
    expect(screen.getByLabelText('Date')).toHaveValue('2019-01-15')
    expect(screen.getByLabelText('Address')).toHaveValue('')
    expect(screen.getByText(/Low OCR confidence \(66%\)/)).toBeInTheDocument()
    expect(screen.getByText(/Not found by the extractor/)).toBeInTheDocument()
    expect(screen.getByText(/92% confidence/)).toBeInTheDocument()
    expect(screen.getByRole('img')).toHaveAttribute('src', '/api/documents/1/pages/0')
  })

  it('highlights where the active field was found', async () => {
    mockFetch(() => ({ body: makeDocument() }))
    renderPage()
    await screen.findByLabelText('Company')
    loadImage()

    // The first flagged field (date) starts active.
    const box = screen.getByTestId('highlight')
    expect(box).toHaveAttribute('x', '47')
    expect(box).toHaveAttribute('y', '297')

    await userEvent.click(screen.getByLabelText('Total'))
    expect(screen.getByTestId('highlight')).toHaveAttribute('y', '697')

    await userEvent.click(screen.getByLabelText('Address'))
    expect(screen.queryByTestId('highlight')).not.toBeInTheDocument()
  })

  it('approves corrected values and moves to the next document', async () => {
    const calls = mockFetch((url, init) => {
      if (init?.method === 'PUT') return { body: makeDocument({ status: 'approved' }) }
      if (url.startsWith('/api/documents?')) {
        return { body: { total: 2, items: [makeDocument(), makeDocument({ id: 2 })] } }
      }
      if (url === '/api/documents/2') return { body: makeDocument({ id: 2, filename: 'next.jpg' }) }
      return { body: makeDocument() }
    })
    renderPage()
    const address = await screen.findByLabelText('Address')

    await userEvent.type(address, 'NO 2 & 4, JALAN BAYU 4')
    await userEvent.clear(screen.getByLabelText('Date'))
    await userEvent.click(screen.getByRole('button', { name: 'Approve' }))

    expect(await screen.findByText('next.jpg', { exact: false })).toBeInTheDocument()
    const put = calls.find((c) => c.init?.method === 'PUT')
    expect(put?.url).toBe('/api/documents/1/review')
    expect(JSON.parse(put?.init?.body as string)).toEqual({
      company: 'OJC MARKETING SDN BHD',
      date: null, // an emptied box is sent as null
      address: 'NO 2 & 4, JALAN BAYU 4',
      total: '193.00',
    })
  })

  it('goes back to the list when the review queue is empty', async () => {
    mockFetch((url, init) => {
      if (init?.method === 'PUT') return { body: makeDocument({ status: 'approved' }) }
      if (url.startsWith('/api/documents?')) return { body: { total: 0, items: [] } }
      return { body: makeDocument() }
    })
    renderPage()
    await screen.findByLabelText('Company')

    fireEvent.keyDown(screen.getByLabelText('Company'), { key: 'Enter', ctrlKey: true })

    expect(await screen.findByText('list page')).toBeInTheDocument()
  })

  it('shows validation errors next to the right fields', async () => {
    mockFetch((_url, init) =>
      init?.method === 'PUT'
        ? {
            status: 422,
            body: { detail: [{ field: 'date', message: 'unrecognized date format' }] },
          }
        : { body: makeDocument() },
    )
    renderPage()
    const date = await screen.findByLabelText('Date')
    await userEvent.clear(date)
    await userEvent.type(date, 'yesterday')
    await userEvent.click(screen.getByRole('button', { name: 'Approve' }))

    expect(await screen.findByText('unrecognized date format')).toBeInTheDocument()
    expect(date).toHaveAttribute('aria-invalid', 'true')
  })

  it('reports a missing document', async () => {
    mockFetch(() => ({ status: 404, body: { detail: 'Document 1 not found.' } }))
    renderPage()
    expect(await screen.findByRole('alert')).toHaveTextContent('Document not found.')
  })
})
