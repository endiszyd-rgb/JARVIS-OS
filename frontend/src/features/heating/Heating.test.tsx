import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { HeatingPanel } from './HeatingPanel'
import { HeatingSettings } from './HeatingSettings'

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
afterEach(() => vi.unstubAllGlobals())

const STATE = {
  state: 0, state_name: 'STOP', running: false, armed: false, fault: '', room: 14.2, target: 18, setpoint: 14.2, ramp_left: 0, set_by: 'panel',
  bowl: 24, chamber: 22, water: null, oil: 41, power: 0, fan: 0, flow: 0, flame: 2, flame_on: false, air_ok: false, stb_ok: true,
}
const overview = (changes: Record<string, unknown> = {}) => ({
  configured: true, name: 'Palnik warsztatu', online: true, last_seen: 1800000000, error: '', state: STATE, alarms: [],
  summary: 'Palnik: stop, w warsztacie 14,2 °C, ogrzewanie wyłączone.', events: [], limits: { min: 5, max: 28 },
  next_schedule: { day: 'poniedziałek', time: '06:30', on: true, target: 18 }, schedule: { enabled: true, entries: [] }, timer: null, paused_until: null, ...changes,
})
const history = { points: [
  { ts: 1800000000, room: 14, setpoint: 14, target: 18, power: 0, state: 0 },
  { ts: 1800003600, room: 16.5, setpoint: 17, target: 18, power: 60, state: 4 }] }

it('shows the workshop temperature and sends a setpoint with the chosen ramp', async () => {
  const posts: Record<string, unknown>[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, options: RequestInit = {}) => {
    const url = String(input)
    if (url.includes('/heating/history')) return json(history)
    if (url.endsWith('/heating/heat')) { posts.push(JSON.parse(String(options.body))); return json({ message: 'Ogrzewanie do 19,0 °C, dojście 30 min' }) }
    return json(overview())
  }))
  const user = userEvent.setup()
  render(<HeatingPanel credential="k" onUnauthorized={vi.fn()} />)
  expect(await screen.findByText('14,2 °C')).toBeInTheDocument()
  expect(screen.getByText('Palnik: stop, w warsztacie 14,2 °C, ogrzewanie wyłączone.')).toBeInTheDocument()
  expect(screen.getByText(/Harmonogram: poniedziałek 06:30 — grzanie do 18,0 °C/)).toBeInTheDocument()
  expect(screen.getByRole('img', { name: /Temperatura w warsztacie/ })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Więcej o pół stopnia' }))
  await user.click(screen.getByRole('button', { name: 'Więcej o pół stopnia' }))
  await user.selectOptions(screen.getByLabelText('Dojście'), '30')
  await user.click(screen.getByRole('button', { name: 'Grzej do 19,0 °C' }))
  await waitFor(() => expect(posts).toEqual([{ on: true, target: 19, ramp: 30 }]))
  expect(screen.getByText('Ogrzewanie do 19,0 °C, dojście 30 min')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Wyłącz ogrzewanie' }))
  await waitFor(() => expect(posts[1]).toEqual({ on: false }))
})

it('shows a burner fault with the reset hint and hides the alarm on request', async () => {
  let acknowledged = false
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url.includes('/heating/history')) return json({ points: [] })
    if (url.endsWith('/alarms/ack')) { acknowledged = true; return json({ acknowledged: 1 }) }
    return json(overview(acknowledged ? { state: { ...STATE, state: 6, state_name: 'AWARIA', fault: 'Zanik płomienia' } } : {
      state: { ...STATE, state: 6, state_name: 'AWARIA', fault: 'Zanik płomienia' },
      alarms: [{ id: 'a1', ts: 1800000000, kind: 'awaria', message: 'Awaria palnika: Zanik płomienia', source: '', acknowledged: 0 }] }))
  }))
  const user = userEvent.setup()
  render(<HeatingPanel credential="k" onUnauthorized={vi.fn()} />)
  expect(await screen.findByText('Awaria palnika: Zanik płomienia')).toBeInTheDocument()
  expect(screen.getByText(/Awarię kasuje się na panelu palnika/)).toBeInTheDocument()
  expect(screen.getByText('Wykres pojawi się po kilku minutach pracy z palnikiem.')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Ukryj' }))
  await waitFor(() => expect(screen.queryByText('Awaria palnika: Zanik płomienia')).not.toBeInTheDocument())
})

it('points the owner to the settings when the burner is not connected, and disables commands when offline', async () => {
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => String(input).includes('history') ? json({ points: [] }) : json(overview({ configured: false, state: null }))))
  const { unmount } = render(<HeatingPanel credential="k" onUnauthorized={vi.fn()} />)
  expect(await screen.findByRole('link', { name: 'Ustawienia ogrzewania' })).toHaveAttribute('href', '#/settings/heating')
  unmount()
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => String(input).includes('history') ? json({ points: [] })
    : json(overview({ online: false, summary: 'Brak kontaktu z palnikiem.' }))))
  render(<HeatingPanel credential="k" onUnauthorized={vi.fn()} />)
  expect(await screen.findByText('Brak kontaktu z palnikiem.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: /Grzej do/ })).toBeDisabled()
  expect(screen.getByRole('button', { name: 'Wyłącz ogrzewanie' })).toBeDisabled()
})

it('saves the burner address, token and a schedule entry', async () => {
  const puts: Record<string, unknown>[] = []
  const empty = { enabled: false, name: 'Palnik warsztatu', url: 'http://palnik.local', token: '', token_set: false, poll_seconds: 10,
    offline_alarm_seconds: 120, default_ramp: null, schedule_enabled: false, schedule: [] }
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, options: RequestInit = {}) => {
    if (String(input).endsWith('/config/burner/test')) return json({ detail: 'Palnik nie odpowiada (http://palnik.local): ConnectError' }, 502)
    if (options.method === 'PUT') {
      const body = JSON.parse(String(options.body)); puts.push(body.config)
      return json({ config: { ...body.config, token: '••••••••', token_set: true }, revision: 2, missing: [] })
    }
    return json({ config: empty, revision: 1, missing: ['token z panelu palnika (Ustawienia → JARVIS i dostęp)'] })
  }))
  const user = userEvent.setup()
  render(<HeatingSettings credential="k" onUnauthorized={vi.fn()} />)
  expect(await screen.findByText(/Do uzupełnienia: token z panelu palnika/)).toBeInTheDocument()
  await user.click(screen.getByLabelText('Palnik podłączony do JARVIS-a'))
  await user.type(screen.getByLabelText('Token z panelu palnika'), 'palnik-token-1234567890')
  await user.click(screen.getByLabelText(/Włącz harmonogram/))
  await user.click(screen.getByRole('button', { name: 'Dodaj wpis' }))
  await user.click(screen.getByRole('button', { name: 'So' }))
  await user.click(screen.getByRole('button', { name: 'Zapisz' }))
  await waitFor(() => expect(puts).toHaveLength(1))
  expect(puts[0]).toMatchObject({ enabled: true, token: 'palnik-token-1234567890', schedule_enabled: true,
    schedule: [{ days: ['pn', 'wt', 'sr', 'cz', 'pt', 'so'], time: '06:30', on: true, target: 18 }] })
  expect(screen.getByLabelText('Token z panelu palnika')).toHaveValue('••••••••')
  await user.click(screen.getByRole('button', { name: 'Sprawdź połączenie' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Palnik nie odpowiada (http://palnik.local): ConnectError')
})

it('heats for a while and shows when it ends', async () => {
  let state: Record<string, unknown> = {}
  const posts: unknown[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, options: RequestInit = {}) => {
    const url = String(input)
    if (url.includes('/heating/history')) return json(history)
    if (url.endsWith('/heating/heat')) { posts.push(JSON.parse(String(options.body))); state = { timer: { until: 1800007200, after_target: null } }; return json({ message: 'ok' }) }
    return json(overview(state))
  }))
  const user = userEvent.setup()
  render(<HeatingPanel credential="k" onUnauthorized={vi.fn()} />)
  await user.selectOptions(await screen.findByLabelText('Jak długo'), '120')
  await user.click(screen.getByRole('button', { name: 'Grzej do 18,0 °C' }))
  expect(await screen.findByText(/Grzanie na czas do/)).toBeInTheDocument()
  expect(posts).toEqual([{ on: true, target: 18, minutes: 120 }])
})

it('pauses the schedule and resumes it; a worker only sees it', async () => {
  let state: Record<string, unknown> = {}
  const puts: unknown[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, options: RequestInit = {}) => {
    const url = String(input)
    if (url.includes('/heating/history')) return json(history)
    if (url.endsWith('/heating/pause')) { const body = JSON.parse(String(options.body)); puts.push(body); state = { paused_until: body.resume_on ? 1800100000 : null }; return json({ message: 'ok' }) }
    return json(overview(state))
  }))
  const user = userEvent.setup()
  const view = render(<HeatingPanel credential="k" onUnauthorized={vi.fn()} />)
  await user.type(await screen.findByLabelText('Wolne, grzej znów od'), '2099-01-07')
  await user.click(screen.getByRole('button', { name: 'Wstrzymaj harmonogram' }))
  await user.click(await screen.findByRole('button', { name: 'Wznów teraz' }))
  expect(await screen.findByLabelText('Wolne, grzej znów od')).toBeInTheDocument()
  expect(puts).toEqual([{ resume_on: '2099-01-07' }, { resume_on: null }])
  state = { paused_until: 1800100000 }
  view.unmount()
  render(<HeatingPanel credential="k" onUnauthorized={vi.fn()} owner={false} />)
  expect(await screen.findByText(/Harmonogram nie grzeje do/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Wznów teraz' })).not.toBeInTheDocument()
})
