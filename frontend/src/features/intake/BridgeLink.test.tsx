import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { BridgeLinkSettings } from './BridgeLinkSettings'
import { IntakeQuestions } from './IntakeQuestions'

const answer = (body: unknown, status = 200) => vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })))
const sent = (index = 0) => vi.mocked(fetch).mock.calls[index]
afterEach(() => vi.unstubAllGlobals())

describe('Pairing with AutoLogika', () => {
  const show = () => render(<BridgeLinkSettings credential="k" onUnauthorized={vi.fn()} />)
  it('sends the pasted code and then shows the mark to compare', async () => {
    answer({ state: 'none' }); show()
    fireEvent.change(await screen.findByLabelText(/Kod z AutoLogiki/), { target: { value: 'JARVIS1-abc' } })
    answer({ state: 'waiting', check: 'AB12 CD34 EF56' })
    fireEvent.click(screen.getByRole('button', { name: 'Połącz' }))
    expect(await screen.findByText('AB12 CD34 EF56')).toBeInTheDocument()
    expect(sent()).toEqual(['/api/v1/bridge/link', expect.objectContaining({ method: 'POST', body: JSON.stringify({ text: 'JARVIS1-abc' }) })])
  })
  it('keeps the form and says why it failed', async () => {
    answer({ state: 'none' }); show()
    fireEvent.change(await screen.findByLabelText(/Kod z AutoLogiki/), { target: { value: 'zły' } })
    answer({ detail: 'To nie jest kod z AutoLogiki.' }, 409)
    fireEvent.click(screen.getByRole('button', { name: 'Połącz' }))
    expect(await screen.findByRole('status')).toHaveTextContent('To nie jest kod z AutoLogiki.')
    expect(screen.getByLabelText(/Kod z AutoLogiki/)).toHaveValue('zły')
  })
  it('disconnects only after a second click', async () => {
    answer({ state: 'paired', check: 'AB12 CD34 EF56', voice: false }); show()
    fireEvent.click(await screen.findByRole('button', { name: 'Rozłącz' }))
    expect(fetch).toHaveBeenCalledTimes(1)
    answer({ state: 'none' })
    fireEvent.click(screen.getByRole('button', { name: 'Tak, rozłącz' }))
    expect(await screen.findByLabelText(/Kod z AutoLogiki/)).toBeInTheDocument()
    expect(sent()).toEqual(['/api/v1/bridge/link', expect.objectContaining({ method: 'DELETE' })])
  })
})

describe('Intake waiting for the button', () => {
  const show = () => render(<IntakeQuestions credential="k" onUnauthorized={vi.fn()} />)
  it('is not there when nothing waits', async () => {
    answer({ items: [] })
    const { container } = show()
    await vi.waitFor(() => expect(fetch).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })
  it.each([['Zapisz w AutoLogice', true, { saved: true, order_number: 42, message: null, items: [] }, /Zlecenie nr 42/], ['Nie zapisuj', false, { saved: false, order_number: null, message: null, items: [] }, /nic nie zapisano/]])('"%s" answers exactly this question', async (name, save, result, text) => {
    answer({ items: [{ id: 'op-1', text: 'Klient: Jan. Zapisać?' }] }); show()
    const button = await screen.findByRole('button', { name })
    answer(result); fireEvent.click(button)
    expect(await screen.findByRole('status')).toHaveTextContent(text)
    expect(sent()).toEqual(['/api/v1/intake/questions/op-1', expect.objectContaining({ method: 'POST', body: JSON.stringify({ save }) })])
    expect(screen.queryByRole('group')).not.toBeInTheDocument()
  })
  it.each([[{ saved: true, order_number: 42, message: null, items: [] }, /Zlecenie nr 42/], [{ saved: null, order_number: null, message: 'Nie wiadomo, czy poprzednie przyjęcie się zapisało.', items: [] }, /^Nie wiadomo/]])('a refusal that came too late does not claim that nothing was saved', async (result, text) => {
    answer({ items: [{ id: 'op-1', text: 'Klient: Jan. Zapisać?' }] }); show()
    const button = await screen.findByRole('button', { name: 'Nie zapisuj' })
    answer(result); fireEvent.click(button)
    expect(await screen.findByRole('status')).toHaveTextContent(text)
  })
  it('does not claim that nothing was saved when the answer got lost', async () => {
    answer({ items: [{ id: 'op-1', text: 'Klient: Jan. Zapisać?' }] }); show()
    const button = await screen.findByRole('button', { name: 'Zapisz w AutoLogice' })
    answer({}, 500); fireEvent.click(button)
    expect(await screen.findByRole('status')).toHaveTextContent('Nie wiadomo, czy się zapisało')
  })
})
