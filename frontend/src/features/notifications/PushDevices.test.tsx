import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { PushDevices } from './PushDevices'

const KEY = btoa(String.fromCharCode(...Array.from({ length: 65 }, (_, i) => i + 1))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
const OTHER = new Uint8Array(65).fill(9).buffer
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
let devices: { id: string; name: string; created: number; last_ok: number | null; last_error: string }[], calls: { path: string; method: string; body: unknown }[]

beforeEach(() => {
  devices = []; calls = []; localStorage.clear()
  vi.stubGlobal('isSecureContext', true)
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit = {}) => {
    const method = options.method ?? 'GET'
    calls.push({ path, method, body: options.body ? JSON.parse(String(options.body)) : null })
    if (method === 'POST' && path.endsWith('/devices')) { devices = [{ id: 'd1', name: 'Przeglądarka', created: 1, last_ok: null, last_error: '' }]; return json({ id: 'd1' }, 201) }
    if (method === 'POST') return json({ sent: 1, failed: 0 })
    if (method === 'DELETE') { devices = []; return json({ removed: 'd1' }) }
    return json({ public_key: KEY, devices })
  }))
})
afterEach(() => { vi.unstubAllGlobals(); Reflect.deleteProperty(navigator, 'serviceWorker'); Reflect.deleteProperty(navigator, 'userAgent') })

function browser(permission: string, existing: unknown = null, outcome = 'activated') {
  const made = { endpoint: 'https://web.push.apple.com/x', toJSON: () => ({ keys: { p256dh: 'P', auth: 'A' } }), unsubscribe: vi.fn(async () => true) }
  const pushManager = { getSubscription: vi.fn(async () => existing), subscribe: vi.fn(async () => made) }
  // on "/control" without the slash `ready` never settles, so nothing here may wait for it
  const installing = Object.assign(new EventTarget(), { state: 'installing' })
  const worker = { register: vi.fn(async () => { setTimeout(() => { installing.state = outcome; installing.dispatchEvent(new Event('statechange')) }); return { installing, pushManager } }), ready: new Promise(() => {}), getRegistration: vi.fn(async () => ({ pushManager })) }
  Object.defineProperty(navigator, 'serviceWorker', { value: worker, configurable: true })
  vi.stubGlobal('PushManager', class {}); vi.stubGlobal('Notification', { requestPermission: vi.fn(async () => permission) })
  return { pushManager, worker }
}
const show = (onUnauthorized = vi.fn()) => { render(<PushDevices credential="k" onUnauthorized={onUnauthorized} />); return onUnauthorized }

it('enables, tests and removes this device; asks for permission only after a click', async () => {
  const { pushManager, worker } = browser('granted'), user = userEvent.setup()
  show()
  const enable = screen.getByRole('button', { name: 'Włącz na tym urządzeniu' })
  await waitFor(() => expect(enable).toBeEnabled())
  expect(worker.register).not.toHaveBeenCalled()
  await user.click(enable)
  await screen.findByText('Przeglądarka (to urządzenie)')
  expect(worker.register).toHaveBeenCalledWith('/control/push-worker.js', { scope: '/control/' })
  expect(pushManager.subscribe).toHaveBeenCalledWith(expect.objectContaining({ userVisibleOnly: true }))
  expect(calls.find(c => c.method === 'POST')?.body).toMatchObject({ endpoint: 'https://web.push.apple.com/x', p256dh: 'P', auth: 'A' })
  expect(screen.queryByRole('button', { name: 'Włącz na tym urządzeniu' })).not.toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Wyślij próbę' }))
  expect(await screen.findByRole('status')).toHaveTextContent('Wysłano próbę')
  await user.click(screen.getByRole('button', { name: 'Usuń' }))
  await screen.findByRole('button', { name: 'Włącz na tym urządzeniu' })
})

it('explains a refused permission and registers nothing', async () => {
  const { worker } = browser('denied')
  show()
  const enable = screen.getByRole('button', { name: 'Włącz na tym urządzeniu' })
  await waitFor(() => expect(enable).toBeEnabled())
  await userEvent.setup().click(enable)
  expect(await screen.findByRole('alert')).toHaveTextContent('nie pozwolił na powiadomienia')
  expect(worker.register).not.toHaveBeenCalled(); expect(calls.some(c => c.method === 'POST')).toBe(false)
})

it('replaces a subscription made for another JARVIS server', async () => {
  const old = { options: { applicationServerKey: OTHER }, unsubscribe: vi.fn(async () => true) }, { pushManager } = browser('granted', old)
  show()
  const enable = screen.getByRole('button', { name: 'Włącz na tym urządzeniu' })
  await waitFor(() => expect(enable).toBeEnabled())
  await userEvent.setup().click(enable)
  await screen.findByText('Przeglądarka (to urządzenie)')
  expect(old.unsubscribe).toHaveBeenCalled(); expect(pushManager.subscribe).toHaveBeenCalled()
})

it('says what to do on an iPhone without the icon and on an insecure address', async () => {
  Object.defineProperty(navigator, 'userAgent', { value: 'iPhone', configurable: true })
  show()
  expect(screen.getByText(/dodaj JARVIS-a do ekranu początkowego/)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Włącz na tym urządzeniu' })).not.toBeInTheDocument()
  vi.stubGlobal('isSecureContext', false)
  show()
  expect(await screen.findByText(/tylko przez bezpieczny adres/)).toBeInTheDocument()
})

it('reports an ended session', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => json({}, 401)))
  const ended = show()
  await waitFor(() => expect(ended).toHaveBeenCalledTimes(1))
})

it('says so when the browser gives up starting the worker', async () => {
  const { pushManager } = browser('granted', null, 'redundant')
  show()
  const enable = screen.getByRole('button', { name: 'Włącz na tym urządzeniu' })
  await waitFor(() => expect(enable).toBeEnabled())
  await userEvent.setup().click(enable)
  expect(await screen.findByRole('alert')).toHaveTextContent('nie uruchomiła powiadomień')
  expect(pushManager.subscribe).not.toHaveBeenCalled()
})
