import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { RoutineTile } from './RoutineTile'

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
afterEach(() => vi.unstubAllGlobals())
const DATA = {
  revision: 3,
  config: { otworz: { devices: null, heat: false, target: 18 }, zamknij: { devices: null, heat_off: true } },
  devices: [{ id: 'aaaa', name: 'Hala', kind: 'light' }, { id: 'bbbb', name: 'Kompresor', kind: 'plug' }], heating: true,
}
const show = () => render(<RoutineTile credential="k" onUnauthorized={vi.fn()} />)

it('is hidden when there is nothing to switch', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => json({ ...DATA, devices: [], heating: false })))
  const { container } = show()
  await vi.waitFor(() => expect(fetch).toHaveBeenCalled())
  expect(container).toBeEmptyDOMElement()
})

it('closes the workshop and puts what needs checking first', async () => {
  const bodies: unknown[] = []
  vi.stubGlobal('fetch', vi.fn(async (_: RequestInfo | URL, options: RequestInit = {}) => {
    if (options.method !== 'POST') return json(DATA)
    bodies.push(JSON.parse(String(options.body)))
    return json({ wykonano: ['Hala: wyłączone.'], nie_wykonano: ['Ogrzewanie NIE jest wyłączone'], brama: 'Brama jest otwarta.', czujniki: ['Otwarte: Okno.'] })
  }))
  show()
  await userEvent.click(await screen.findByRole('button', { name: 'Zamykam warsztat' }))
  const status = await screen.findByRole('status')
  expect(status.textContent).toMatch(/^Do sprawdzeniaOgrzewanie NIE jest wyłączoneOtwarte: Okno.Brama jest otwarta/)
  expect(screen.getByRole('link', { name: 'Przejdź do bramy' })).toHaveAttribute('href', '#/gate')
  expect(bodies).toEqual([{ akcja: 'zamknij' }])
})

it('says so when it is not known what was done', async () => {
  vi.stubGlobal('fetch', vi.fn(async (_: RequestInfo | URL, options: RequestInit = {}) => options.method === 'POST' ? json({}, 500) : json(DATA)))
  show()
  await userEvent.click(await screen.findByRole('button', { name: 'Zamykam warsztat' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Nie wiadomo, co zostało zrobione')
})

it('lets the owner pick devices, starting from all lights', async () => {
  const saved: unknown[] = []
  vi.stubGlobal('fetch', vi.fn(async (_: RequestInfo | URL, options: RequestInit = {}) => { if (options.method === 'PUT') saved.push(JSON.parse(String(options.body))); return json(DATA) }))
  const user = userEvent.setup()
  show()
  await user.click(await screen.findByRole('button', { name: 'Ustaw, co się włącza i wyłącza' }))
  expect(screen.getByLabelText('Wyłącz: Hala')).toBeChecked()
  await user.click(screen.getByLabelText('Wyłącz: Kompresor'))
  await user.click(screen.getByLabelText('Włącz ogrzewanie'))
  await user.click(screen.getByRole('button', { name: 'Zapisz' }))
  await vi.waitFor(() => expect(saved).toEqual([{ revision: 3, config: { otworz: { devices: null, heat: true, target: 18 }, zamknij: { devices: ['aaaa', 'bbbb'], heat_off: true } } }]))
})

it('loads the newer settings instead of overwriting them', async () => {
  vi.stubGlobal('fetch', vi.fn(async (_: RequestInfo | URL, options: RequestInit = {}) => options.method === 'PUT' ? json({ detail: 'x' }, 409) : json(DATA)))
  const user = userEvent.setup()
  show()
  await user.click(await screen.findByRole('button', { name: 'Ustaw, co się włącza i wyłącza' }))
  await user.click(screen.getByRole('button', { name: 'Zapisz' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('zmieniły się w innym oknie')
  expect(screen.queryByRole('button', { name: 'Zapisz' })).not.toBeInTheDocument()
})
