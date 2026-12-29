import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { UnresolvedIntakes } from './UnresolvedIntakes'

const item = (more = {}) => ({ id: 'op-1', sent_at: '2026-12-29T03:15:00Z', wait_seconds: 0, ...more })
const answer = (body: unknown, status = 200) => vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })))
afterEach(() => vi.unstubAllGlobals())
const show = () => render(<UnresolvedIntakes credential="k" onUnauthorized={vi.fn()} />)

describe('Unresolved intakes', () => {
  it('is not there when nothing waits', async () => {
    answer({ items: [] })
    const { container } = show()
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })
  it('asks only once the save can no longer arrive', async () => {
    answer({ items: [item({ wait_seconds: 130 })] })
    show()
    expect(await screen.findByText(/Sprawdź za 3 min/)).toBeInTheDocument()
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
  it.each([['Zlecenie jest w AutoLogice', true], ['Nie ma go, przyjmę jeszcze raz', false]])('sends "%s"', async (name, found) => {
    answer({ items: [item()] })
    show()
    const button = await screen.findByRole('button', { name })
    answer({ items: [] })
    fireEvent.click(button)
    await vi.waitFor(() => expect(screen.queryByRole('heading')).not.toBeInTheDocument())
    expect(vi.mocked(fetch).mock.calls[0]).toEqual(['/api/v1/intake/unresolved/op-1', expect.objectContaining({ method: 'POST', body: JSON.stringify({ found }) })])
  })
  it('shows why it was refused and keeps the entry', async () => {
    answer({ items: [item()] })
    show()
    const button = await screen.findByRole('button', { name: /Nie ma go/ })
    answer({ detail: 'Zapis może jeszcze dotrzeć. Sprawdź za 4 min.' }, 409)
    fireEvent.click(button)
    expect(await screen.findByRole('alert')).toHaveTextContent('Sprawdź za 4 min')
    expect(screen.getByRole('button', { name: /Nie ma go/ })).toBeEnabled()
  })
})
