import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { WatchSettings } from './WatchSettings'

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
afterEach(() => vi.unstubAllGlobals())
const DATA = {
  revision: 1, gate: true, heating: true, devices: [{ id: 'aaaa', name: 'Hala', kind: 'light' }, { id: 'bbbb', name: 'Kompresor', kind: 'plug' }],
  config: { brama: { enabled: false, minutes: 30 }, po_godzinach: { enabled: false, od: '20:00', do: '06:00', devices: null, heating: true }, komputer: { enabled: false } },
}
const show = () => render(<WatchSettings credential="k" onUnauthorized={vi.fn()} />)

it('turns rules on and picks devices, starting from all lights', async () => {
  const saved: unknown[] = []
  vi.stubGlobal('fetch', vi.fn(async (_: RequestInfo | URL, options: RequestInit = {}) => { if (options.method === 'PUT') { saved.push(JSON.parse(String(options.body))); return json({ ...DATA, revision: 2 }) } return json(DATA) }))
  const user = userEvent.setup()
  show()
  await user.click(await screen.findByLabelText('Powiadamiaj o otwartej bramie'))
  await user.click(screen.getByLabelText('Powiadamiaj, co zostało włączone'))
  expect(screen.getByLabelText('Hala')).toBeChecked()
  await user.click(screen.getByLabelText('Kompresor'))
  await user.click(screen.getByRole('button', { name: 'Zapisz' }))
  expect(await screen.findByText('Zapisano.')).toBeInTheDocument()
  expect(saved).toEqual([{ revision: 1, config: { ...DATA.config, brama: { enabled: true, minutes: 30 }, po_godzinach: { ...DATA.config.po_godzinach, enabled: true, devices: ['aaaa', 'bbbb'] } } }])
})

it('offers only rules for what is connected', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => json({ ...DATA, gate: false, heating: false, devices: [] })))
  show()
  expect(await screen.findByText('Komputer JARVIS-a')).toBeInTheDocument()
  expect(screen.queryByText('Otwarta brama')).not.toBeInTheDocument()
  expect(screen.queryByText('Włączone po godzinach')).not.toBeInTheDocument()
})

it.each([[409, 'innym oknie'], [422, 'od 10 do 600'], [500, 'Nie udało się zapisać']])('explains a refused save (%i)', async (status, text) => {
  vi.stubGlobal('fetch', vi.fn(async (_: RequestInfo | URL, options: RequestInit = {}) => options.method === 'PUT' ? json({ detail: 'x' }, status) : json(DATA)))
  show()
  await userEvent.click(await screen.findByRole('button', { name: 'Zapisz' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(text)
})
