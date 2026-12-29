import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SwitchesSettings } from './SwitchesSettings'
import { SwitchesTile } from './SwitchesTile'

const KEY = 'synthetic-switches-key'
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
const LAMP = { id: 'lamp1', name: 'Biuro', kind: 'light', ask_on: false, ask_off: false }
const PC = { id: 'pc01', name: 'Komputer', kind: 'computer', ask_on: false, ask_off: true }
afterEach(() => vi.unstubAllGlobals())

function server(devices: unknown[], states: Record<string, boolean | null>, answer?: (id: string, on: boolean) => Response) {
  const sent: unknown[] = []
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit = {}) => {
    if (path === '/api/v1/devices/switches') return json({ devices })
    const id = path.split('/').pop()!
    if (options.method === 'POST') {
      const body = JSON.parse(String(options.body)); sent.push([id, body])
      return answer?.(id, body.on) ?? json({ on: body.on, sent: true, message: 'ok' })
    }
    return id in states ? json({ on: states[id] }) : json({ detail: 'Komputer: brak odpowiedzi' }, 502)
  }))
  return sent
}

describe('Switches tile', () => {
  it('stays hidden without devices', async () => {
    server([], {})
    const view = render(<SwitchesTile credential={KEY} onUnauthorized={vi.fn()} />)
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    expect(view.container).toBeEmptyDOMElement()
  })
  it('shows the state each device answered and what happened after a command', async () => {
    const sent = server([LAMP, PC], { lamp1: false }, () => json({ on: null, sent: true, message: 'Biuro: polecenie wysłane, urządzenie nie podało stanu.' }))
    render(<SwitchesTile credential={KEY} onUnauthorized={vi.fn()} />)
    const lamp = await screen.findByRole('group', { name: 'Biuro' })
    await screen.findByText('Wyłączone'); await screen.findByText('Komputer: brak odpowiedzi')
    await userEvent.setup().click(within(lamp).getByRole('button', { name: 'Włącz' }))
    await screen.findByText('Biuro: polecenie wysłane, urządzenie nie podało stanu.')
    expect(sent).toEqual([['lamp1', { on: true, confirmed: false }]])
    expect(within(lamp).getByRole('button', { name: 'Włącz' })).toHaveAttribute('aria-pressed', 'false')
  })
  it.each(['before', 'during'])('ignores a reading that was started %s the command', async when => {
    const reads: ((response: Response) => void)[] = []
    let finish: ((response: Response) => void) | undefined
    vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit = {}) => path === '/api/v1/devices/switches' ? json({ devices: [LAMP] })
      : new Promise<Response>(resolve => { if (options.method === 'POST') finish = resolve; else reads.push(resolve) })))
    const user = userEvent.setup()
    render(<SwitchesTile credential={KEY} onUnauthorized={vi.fn()} />)
    await screen.findByText('Odczyt stanu…')
    await user.click(screen.getByRole('button', { name: 'Włącz' }))
    if (when === 'during') { await user.click(screen.getByRole('button', { name: 'Odczytaj stan urządzeń' })); await waitFor(() => expect(reads).toHaveLength(2)) }
    await act(async () => { reads.at(-1)!(json({ on: false })) })
    expect(screen.getByText('Wysyłam…')).toBeInTheDocument()
    await act(async () => { finish!(json({ on: true, sent: true, message: 'ok' })) })
    expect(await screen.findByText('Włączone')).toBeInTheDocument()
    await act(async () => { reads[0](json({ on: false })) })
    expect(screen.getByText('Włączone')).toBeInTheDocument()
  })
  it('asks before a command that needs it', async () => {
    const sent = server([PC], { pc01: true }), user = userEvent.setup()
    render(<SwitchesTile credential={KEY} onUnauthorized={vi.fn()} />)
    await screen.findByText('Włączone')
    await user.click(screen.getByRole('button', { name: 'Wyłącz' }))
    expect(sent).toEqual([])
    await user.click(screen.getByRole('button', { name: 'Anuluj' }))
    expect(sent).toEqual([])
    await user.click(screen.getByRole('button', { name: 'Wyłącz' }))
    await user.click(screen.getByRole('button', { name: 'Tak, wyłącz' }))
    await screen.findByText('Wyłączone')
    expect(sent).toEqual([['pc01', { on: false, confirmed: true }]])
  })
})

describe('Switches settings', () => {
  it('adds a computer that asks before switching off and shows the server reason of a refusal', async () => {
    const saved: Record<string, unknown>[] = []
    vi.stubGlobal('fetch', vi.fn(async (_path: string, options: RequestInit = {}) => {
      if (options.method !== 'PUT') return json({ config: { devices: [] }, revision: 0 })
      saved.push(JSON.parse(String(options.body)))
      return saved.length === 1 ? json({ detail: '„Komputer” to brama, a to urządzenie ma własne ustawienia.' }, 422) : json({ config: { devices: (saved[1].config as { devices: unknown[] }).devices }, revision: 1 })
    }))
    const user = userEvent.setup()
    render(<SwitchesSettings credential={KEY} onUnauthorized={vi.fn()} />)
    await user.click(await screen.findByRole('button', { name: 'Dodaj urządzenie' }))
    await user.type(screen.getByLabelText('Nazwa'), 'Komputer')
    await user.selectOptions(screen.getByLabelText('Rodzaj'), 'computer')
    await user.selectOptions(screen.getByLabelText('Połączenie'), 'http')
    await user.type(screen.getByLabelText('Adres włączenia'), 'http://192.168.1.5/on')
    expect(screen.getByLabelText('Pytaj przed wyłączeniem')).toBeChecked()
    await user.click(screen.getByRole('button', { name: 'Zapisz' }))
    await screen.findByText(/to brama/)
    await user.click(screen.getByRole('button', { name: 'Zapisz' }))
    await screen.findByText(/^Zapisano/)
    expect(saved[1]).toMatchObject({ revision: 0, config: { devices: [{ name: 'Komputer', kind: 'computer', driver: 'http', ask_off: true, tuya_local: null, http: { on_url: 'http://192.168.1.5/on' } }] } })
    expect(screen.getByRole('button', { name: 'Sprawdź zapisane połączenie' })).toBeEnabled()
  })
})
