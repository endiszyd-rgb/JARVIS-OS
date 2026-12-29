import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { ReportSettings } from './ReportSettings'

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
afterEach(() => vi.unstubAllGlobals())
const DATA = { revision: 2, config: { poranny: { enabled: false, time: '07:30', days: ['pn', 'wt'] }, wieczorny: { enabled: false, time: '18:00', days: ['pn'] } } }
const show = () => render(<ReportSettings credential="k" onUnauthorized={vi.fn()} />)

it('turns a report on and picks its days', async () => {
  const saved: { revision: number; config: typeof DATA.config }[] = []
  vi.stubGlobal('fetch', vi.fn(async (_: RequestInfo | URL, options: RequestInit = {}) => { if (options.method === 'PUT') { saved.push(JSON.parse(String(options.body))); return json({ ...saved[0], revision: 3 }) } return json(DATA) }))
  const user = userEvent.setup()
  show()
  await user.click((await screen.findAllByLabelText('Wysyłaj'))[1])
  await user.click(screen.getAllByRole('button', { name: 'So' })[1])
  await user.click(screen.getByRole('button', { name: 'Zapisz' }))
  expect(await screen.findByText('Zapisano.')).toBeInTheDocument()
  expect(saved[0]).toEqual({ revision: 2, config: { ...DATA.config, wieczorny: { enabled: true, time: '18:00', days: ['pn', 'so'] } } })
})

it('shows what the report would say now', async () => {
  vi.stubGlobal('fetch', vi.fn(async (_: RequestInfo | URL, options: RequestInit = {}) => options.method === 'POST' ? json({ text: 'Brama jest otwarta.' }) : json(DATA)))
  show()
  await userEvent.click((await screen.findAllByRole('button', { name: 'Pokaż teraz' }))[1])
  expect(await screen.findByText('Brama jest otwarta.')).toBeInTheDocument()
})

it.each([[409, 'innym oknie'], [422, 'co najmniej jeden dzień'], [500, 'Nie udało się zapisać']])('explains a refused save (%i)', async (status, text) => {
  vi.stubGlobal('fetch', vi.fn(async (_: RequestInfo | URL, options: RequestInit = {}) => options.method === 'PUT' ? json({ detail: 'x' }, status) : json(DATA)))
  show()
  await userEvent.click(await screen.findByRole('button', { name: 'Zapisz' }))
  expect(await screen.findByRole('alert')).toHaveTextContent(text)
})
