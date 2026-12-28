import { useEffect, useRef, useState } from 'react'
import { BellRing, Send, Trash2 } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'

interface Device { id: string; name: string; created: number; last_ok: number | null; last_error: string }
interface Overview { public_key: string; devices: Device[] }
const WORKER = '/control/push-worker.js', STORED = 'jarvis.push.device'

function overview(value: unknown): Overview {
  const data = value as Overview
  if (!data || typeof data.public_key !== 'string' || !Array.isArray(data.devices)
    || data.devices.some(d => !d || typeof d.id !== 'string' || typeof d.name !== 'string')) throw new ApiError(null, 'response')
  return data
}
function keyBytes(text: string) {
  const raw = atob(text.replace(/-/g, '+').replace(/_/g, '/')), bytes = new Uint8Array(new ArrayBuffer(raw.length))
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i)
  return bytes
}
const sameKey = (a: ArrayBuffer | null | undefined, b: Uint8Array) => !!a && a.byteLength === b.length && new Uint8Array(a).every((x, i) => x === b[i])
const remember = (id: string | null) => { try { if (id) localStorage.setItem(STORED, id); else localStorage.removeItem(STORED) } catch { /* private mode */ } }
const remembered = () => { try { return localStorage.getItem(STORED) } catch { return null } }
function deviceName() {
  const agent = navigator.userAgent
  return /iPhone/.test(agent) ? 'iPhone' : /iPad/.test(agent) ? 'iPad' : /Android/.test(agent) ? 'Android' : /Windows/.test(agent) ? 'Komputer Windows' : 'Przeglądarka'
}
/** Why this device cannot get alarms, in the owner's words; null when it can. */
function unsupported() {
  if (!window.isSecureContext) return 'Powiadomienia działają tylko przez bezpieczny adres (https), np. adres Tailscale panelu.'
  if ('serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window) return null
  return /iPhone|iPad/.test(navigator.userAgent) ? 'Na iPhonie najpierw dodaj JARVIS-a do ekranu początkowego (Udostępnij → Do ekranu początkowego) i otwórz go z ikony.'
    : 'Ta przeglądarka nie obsługuje powiadomień.'
}

/** Not `serviceWorker.ready`: it never settles on "/control" without the slash, which the worker's scope does not cover. */
function activated(registration: ServiceWorkerRegistration): Promise<ServiceWorkerRegistration> {
  const pending = registration.installing ?? registration.waiting
  if (registration.active || !pending) return Promise.resolve(registration)
  return new Promise((resolve, reject) => {
    const check = () => {
      if (pending.state === 'activated') resolve(registration)
      else if (pending.state === 'redundant') reject(new Error('Przeglądarka nie uruchomiła powiadomień. Odśwież stronę i spróbuj ponownie.'))
    }
    pending.addEventListener('statechange', check); check()
  })
}

export function PushDevices({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [data, setData] = useState<Overview | null>(null), [busy, setBusy] = useState(false), [message, setMessage] = useState(''), [error, setError] = useState('')
  const [mine, setMine] = useState(remembered), scope = useRef(new AbortController()), blocked = unsupported()
  const call = (path: string, options = {}) => apiRequest('/api/v1/push' + path, scope.current.signal, credential, options)
  async function run(action: () => Promise<string>) {
    const signal = scope.current.signal
    setBusy(true); setError(''); setMessage('')
    try { const done = await action(); const next = overview(await call('')); if (!signal.aborted) { setData(next); setMessage(done) } }
    catch (failure) {
      if (signal.aborted) return
      if (failure instanceof ApiError && failure.status === 401) onUnauthorized()
      else setError(failure instanceof Error && failure.message ? failure.message : 'Nie udało się. Spróbuj ponownie.')
    } finally { if (!signal.aborted) setBusy(false) }
  }
  useEffect(() => {
    scope.current = new AbortController(); void run(async () => '')
    return () => scope.current.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [credential])
  const enable = () => run(async () => {
    if (!data) throw new Error('Najpierw odczytaj ustawienia powiadomień.')
    if (await Notification.requestPermission() !== 'granted') throw new Error('Telefon nie pozwolił na powiadomienia. Zezwól na nie w ustawieniach JARVIS-a w systemie.')
    const worker = await activated(await navigator.serviceWorker.register(WORKER, { scope: '/control/' })), key = keyBytes(data.public_key)
    let subscription = await worker.pushManager.getSubscription()
    if (subscription && !sameKey(subscription.options.applicationServerKey, key)) { await subscription.unsubscribe(); subscription = null } // another JARVIS server
    subscription ??= await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key })
    const keys = subscription.toJSON().keys ?? {}
    const saved = await call('/devices', { body: { endpoint: subscription.endpoint, p256dh: keys.p256dh, auth: keys.auth, name: deviceName() } }) as { id: string }
    remember(saved.id); setMine(saved.id)
    return 'To urządzenie dostanie alarmy. Wyślij próbę, żeby się upewnić.'
  })
  const remove = (device: Device) => run(async () => {
    await call('/devices/' + device.id, { method: 'DELETE' })
    if (device.id === mine) {
      remember(null); setMine(null)
      const worker = 'serviceWorker' in navigator ? await navigator.serviceWorker.getRegistration('/control/') : undefined
      await (await worker?.pushManager.getSubscription())?.unsubscribe()
    }
    return `Usunięto: ${device.name}.`
  })
  const test = (device: Device) => run(async () => { await call(`/devices/${device.id}/test`, { method: 'POST' }); return `Wysłano próbę: ${device.name}.` })
  const enabled = !!data?.devices.some(d => d.id === mine)
  return <section className="panel notifications-panel" aria-labelledby="push-title" aria-busy={busy}>
    <h2 className="panel-heading" id="push-title"><BellRing aria-hidden="true" />Alarmy na telefon</h2>
    <p className="panel-description">Awaria palnika, brak kontaktu z palnikiem i niewykonany harmonogram ogrzewania. Alarm wymaga internetu w warsztacie i nie zastępuje zabezpieczeń palnika.</p>
    {blocked ? <p className="notifications-caption">{blocked}</p>
      : !enabled && <button className="button primary" type="button" disabled={busy || !data} onClick={() => { void enable() }}><BellRing aria-hidden="true" />Włącz na tym urządzeniu</button>}
    {error && <div className="app-error" role="alert"><span>{error}</span></div>}
    {message && <p className="notifications-caption" role="status">{message}</p>}
    <ul className="notifications-list" aria-label="Urządzenia z alarmami">{data?.devices.map(device => <li key={device.id}>
      <p>{device.name}{device.id === mine ? ' (to urządzenie)' : ''}</p>
      <p className="notifications-caption">{device.last_error ? 'Ostatnia próba nieudana: ' + device.last_error : device.last_ok ? 'Ostatnio przyjęte ' + new Date(device.last_ok * 1000).toLocaleString('pl-PL') : 'Jeszcze nic nie wysłano'}</p>
      <div className="push-actions"><button className="button secondary" type="button" disabled={busy} onClick={() => { void test(device) }}><Send aria-hidden="true" />Wyślij próbę</button>
        <button className="button secondary" type="button" disabled={busy} onClick={() => { void remove(device) }}><Trash2 aria-hidden="true" />Usuń</button></div>
    </li>)}</ul>
  </section>
}
