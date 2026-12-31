import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SensorsSettings } from './SensorsSettings'
import { SensorsTile } from './SensorsTile'

const KEY = 'synthetic-sensors-key'
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const HALL = { id: 'hall1', name: 'hala Temperatura', kind: 'temperature', topic: 'hala/t', field: '', unit: '°C', on_value: 'ON', off_value: 'OFF', availability_topic: '', max_age_minutes: 30,
  alert: { enabled: false, low: null, high: null, minutes: 0, from_time: '', to_time: '', lost: false }, closing: false }
const EMPTY = { enabled: false, host: '', port: 1883, username: '', password: '', password_set: false, sensors: [] as unknown[] }
afterEach(() => vi.unstubAllGlobals())

describe('Sensors tile', () => {
  it('stays hidden without sensors', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ enabled: false, connected: false, problem: null, sensors: [] })))
    const view = render(<SensorsTile credential={KEY} onUnauthorized={vi.fn()} />)
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    expect(view.container).toBeEmptyDOMElement()
  })
  it('sets an old reading apart from a current one', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ enabled: true, connected: true, problem: null, sensors: [
      { id: 'a', name: 'Hala', kind: 'temperature', state: 'ok', value: 18, text: '18 °C' }, { id: 'b', name: 'Drzwi', kind: 'opening', state: 'old', value: true, text: 'ostatnio otwarte, nie wiadomo kiedy' }] })))
    render(<SensorsTile credential={KEY} onUnauthorized={vi.fn()} />)
    expect(await screen.findByText('18 °C')).not.toHaveClass('is-old')
    expect(screen.getByText('ostatnio otwarte, nie wiadomo kiedy')).toHaveClass('is-old')
    expect(screen.getByText('Drzwi').closest('li')).not.toHaveClass('is-on')
  })
})

describe('Sensors settings', () => {
  it('finds sensors, and only the chosen one is saved', async () => {
    let stored = { config: EMPTY, revision: 0 }
    const calls: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit = {}) => {
      calls.push((options.method ?? 'GET') + ' ' + path)
      if (path.endsWith('/discover')) return json({ sensors: [HALL, { ...HALL, id: 'hall2', name: 'hala Wilgotność', kind: 'humidity', topic: 'hala/h' }], skipped: 1 })
      if (options.method === 'PUT') { const body = JSON.parse(String(options.body)); stored = { config: body.config, revision: body.revision + 1 } }
      return json(stored)
    }))
    const user = userEvent.setup()
    render(<SensorsSettings credential={KEY} onUnauthorized={vi.fn()} />)
    await user.type(await screen.findByLabelText('Adres IP brokera'), '192.168.1.10')
    await user.click(screen.getByRole('button', { name: 'Zapisz i znajdź czujniki' }))
    await screen.findByText(/Pominąłem 1/)
    expect(stored.config).toMatchObject({ enabled: false, host: '192.168.1.10', sensors: [] })
    await user.click(screen.getByRole('button', { name: /hala Temperatura/ }))
    await user.click(screen.getByRole('button', { name: 'Zapisz' }))
    await screen.findByText('Zapisano.')
    expect(stored).toMatchObject({ revision: 2, config: { enabled: true, sensors: [HALL] } })
    expect(calls.filter(call => call.startsWith('PUT'))).toHaveLength(2)
  })
  it('sets when the phone is notified', async () => {
    let saved: { config: { sensors: { alert: unknown }[] } } | null = null
    vi.stubGlobal('fetch', vi.fn(async (_path: string, options: RequestInit = {}) => {
      if (options.method === 'PUT') { saved = JSON.parse(String(options.body)); return json({ ...saved, revision: 2 }) }
      return json({ config: { ...EMPTY, enabled: true, host: '192.168.1.10', sensors: [HALL] }, revision: 1 })
    }))
    const user = userEvent.setup()
    render(<SensorsSettings credential={KEY} onUnauthorized={vi.fn()} />)
    const on = await screen.findByLabelText('Powiadom o przekroczeniu')
    expect(on).not.toBeChecked()
    expect(screen.queryByLabelText('Gdy spadnie poniżej')).toBeNull()
    await user.click(on)
    await user.type(screen.getByLabelText('Gdy spadnie poniżej'), '-2.5')
    await user.click(screen.getByLabelText(/przestanie odpowiadać/))
    await user.click(screen.getByRole('button', { name: 'Zapisz' }))
    await screen.findByText('Zapisano.')
    expect(saved!.config.sensors[0].alert).toEqual({ enabled: true, low: -2.5, high: null, minutes: 0, from_time: '', to_time: '', lost: true })
  })
  it('offers the check at closing only for doors and alarms', async () => {
    let saved: { config: { sensors: { closing: boolean }[] } } | null = null
    vi.stubGlobal('fetch', vi.fn(async (_path: string, options: RequestInit = {}) => {
      if (options.method === 'PUT') { saved = JSON.parse(String(options.body)); return json({ ...saved, revision: 2 }) }
      return json({ config: { ...EMPTY, enabled: true, host: '192.168.1.10', sensors: [HALL, { ...HALL, id: 'door1', name: 'Drzwi', kind: 'opening', topic: 'd' }] }, revision: 1 })
    }))
    const user = userEvent.setup()
    render(<SensorsSettings credential={KEY} onUnauthorized={vi.fn()} />)
    const box = await screen.findByLabelText(/Sprawdzaj przy zamykaniu/)
    expect(box).not.toBeChecked()
    await user.click(box)
    await user.click(screen.getByRole('button', { name: 'Zapisz' }))
    await screen.findByText('Zapisano.')
    expect(saved!.config.sensors.map(s => s.closing)).toEqual([false, true])
  })
  it('says why the broker cannot be read', async () => {
    vi.stubGlobal('fetch', vi.fn(async (path: string) => path.endsWith('/discover') ? json({ detail: 'Nie widzę brokera MQTT pod tym adresem.' }, 502) : json({ config: { ...EMPTY, host: '192.168.1.10' }, revision: 1 })))
    render(<SensorsSettings credential={KEY} onUnauthorized={vi.fn()} />)
    await userEvent.setup().click(await screen.findByRole('button', { name: 'Zapisz i znajdź czujniki' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Nie widzę brokera')
  })
})
