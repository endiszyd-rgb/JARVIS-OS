import { useEffect, useState } from 'react'
import { KeyRound, Plus, Power, Save, Search, Trash2 } from 'lucide-react'
import { ApiError } from '../../api'
import { FieldLabel } from '../../components/HelpTip'
import { fetchTuyaLocalKey, scanTuyaLocal } from '../gate/api'
import { KINDS, readSettings, readSwitch, saveSettings } from './api'
import type { DeviceConfig, HomeSection, HttpSection, Kind, TuyaSection } from './api'
import './switches.css'

const HTTP: HttpSection = { on_url: '', off_url: '', status_url: '', status_on_match: '', method: 'GET', username: '', password: '' }
const TUYA: TuyaSection = { device_id: '', local_key: '', address: '', version: 'auto', dp: 1 }
const HOME: HomeSection = { url: '', token: '', entity_id: '' }
const newDevice = (): DeviceConfig => ({ id: Math.random().toString(36).slice(2, 10).padEnd(8, '0'), name: '', kind: 'light', enabled: true, ask_on: false, ask_off: false, driver: 'tuya_local', http: null, tuya_local: TUYA, home_assistant: null })

/** Devices the owner may switch from the panel and by voice. */
export function SwitchesSettings({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [devices, setDevices] = useState<DeviceConfig[] | null>(null)
  const [saved, setSaved] = useState<string[]>([])
  const [revision, setRevision] = useState(0)
  const [found, setFound] = useState<{ for: string; list: { address: string; device_id: string }[] } | null>(null)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const fail = (failure: unknown) => {
    if (failure instanceof ApiError && failure.status === 401) { onUnauthorized(); return }
    setError(failure instanceof ApiError && failure.detail && (failure.status === 422 || failure.status === 502 || failure.status === 503) ? failure.detail
      : failure instanceof ApiError && failure.status === 409 && failure.detail?.startsWith('Save the Tuya') ? 'Klucz pobiera się z chmury Tuya. Najpierw zapisz Access ID i Secret w zakładce Brama.'
      : failure instanceof ApiError && failure.status === 409 ? 'Ustawienia zmieniły się w innym oknie. Odśwież stronę.' : failure instanceof ApiError ? failure.message : 'Nie udało się zapisać.')
  }
  const apply = (value: { config: { devices: DeviceConfig[] }; revision: number }) => { setDevices(value.config.devices); setSaved(value.config.devices.map(d => d.id)); setRevision(value.revision) }
  useEffect(() => {
    const controller = new AbortController()
    readSettings(credential, controller.signal).then(value => { if (!controller.signal.aborted) apply(value) }).catch(failure => { if (!controller.signal.aborted) fail(failure) })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [credential])
  async function run(work: () => Promise<string | null>) {
    setBusy(true); setError(null); setStatus(null)
    try { setStatus(await work()) } catch (failure) { fail(failure) } finally { setBusy(false) }
  }
  if (!devices) return error ? <p className="form-error" role="alert">{error}</p> : <p className="workshop-caption">Wczytuję…</p>
  const change = (id: string, changes: Partial<DeviceConfig>) => { setStatus(null); setDevices(devices.map(d => d.id === id ? { ...d, ...changes } : d)) }
  const save = () => run(async () => { apply(await saveSettings(credential, { config: { devices }, revision })); return 'Zapisano. JARVIS używa nowej listy od następnej rozmowy.' })
  const signal = () => new AbortController().signal

  return <div className="settings-block switches-settings">
    <h2 className="panel-heading"><Power aria-hidden="true" />Światła, gniazdka i komputery</h2>
    <p className="panel-description">Dodaj urządzenie i nazwij je tak, jak będziesz o nim mówić, np. „Biuro”. Potem powiedz „Jarvis, zgaś światło w biurze”. Bramę i palnik ustawiasz w ich zakładkach.</p>
    {devices.map((device, index) => {
      const label = device.name || 'Nowe urządzenie ' + (index + 1), at = (name: string) => 'switch-' + device.id + '-' + name
      const { http, tuya_local: tuya, home_assistant: home } = device
      const field = (name: string, title: string, value: string, set: (value: string) => void, help?: string, more: { type?: string; placeholder?: string; max?: number } = {}) =>
        <div className="form-field">{help ? <FieldLabel htmlFor={at(name)} help={help}>{title}</FieldLabel> : <label htmlFor={at(name)}>{title}</label>}
          <input id={at(name)} type={more.type ?? 'text'} autoComplete="off" value={value} maxLength={more.max ?? 500} placeholder={more.placeholder} disabled={busy} onChange={event => set(event.target.value)} /></div>
      return <fieldset key={device.id} className="gate-fieldset"><legend>{label}</legend>
        <div className="gate-grid">
          {field('name', 'Nazwa', device.name, name => change(device.id, { name }), undefined, { max: 60, placeholder: 'Biuro' })}
          <div className="form-field"><label htmlFor={at('kind')}>Rodzaj</label>
            <select id={at('kind')} value={device.kind} disabled={busy} onChange={event => { const kind = event.target.value as Kind; change(device.id, { kind, ...(kind === 'computer' ? { ask_off: true } : {}) }) }}>{KINDS.map(([id, text]) => <option key={id} value={id}>{text}</option>)}</select></div>
          <div className="form-field"><label htmlFor={at('driver')}>Połączenie</label>
            <select id={at('driver')} value={device.driver} disabled={busy} onChange={event => { const driver = event.target.value as DeviceConfig['driver']
              change(device.id, { driver, http: driver === 'http' ? http ?? HTTP : null, tuya_local: driver === 'tuya_local' ? tuya ?? TUYA : null, home_assistant: driver === 'home_assistant' ? home ?? HOME : null }) }}>
              <option value="tuya_local">Setti / Tuya w sieci</option><option value="http">Adres w sieci (Shelly, Tasmota, ESP32)</option><option value="home_assistant">Home Assistant</option></select></div>
        </div>
        {tuya && <>
          <div className="gate-actions">
            <button type="button" className="button subtle" disabled={busy} onClick={() => { void run(async () => { const list = await scanTuyaLocal(credential, signal()); setFound({ for: device.id, list }); return list.length ? null : 'Nie znalazłem urządzeń Setti/Tuya w tej sieci.' }) }}><Search aria-hidden="true" />Znajdź w sieci</button>
            <button type="button" className="button subtle" disabled={busy || !tuya.device_id} onClick={() => { void run(async () => { const key = await fetchTuyaLocalKey(credential, signal(), tuya.device_id); change(device.id, { tuya_local: { ...tuya, local_key: key.local_key }, name: device.name || key.name }); return 'Klucz pobrany. Zapisz ustawienia.' }) }}><KeyRound aria-hidden="true" />Pobierz klucz</button></div>
          {found?.for === device.id && found.list.length > 0 && <ul className="gate-found">{found.list.map(item => <li key={item.device_id}><button type="button" className="button subtle" onClick={() => { change(device.id, { tuya_local: { ...tuya, address: item.address, device_id: item.device_id, local_key: item.device_id === tuya.device_id ? tuya.local_key : '' } }); setFound(null) }}>{item.address} ({item.device_id})</button></li>)}</ul>}
          <div className="gate-grid">
            {field('address', 'Adres IP', tuya.address, address => change(device.id, { tuya_local: { ...tuya, address } }), undefined, { max: 45, placeholder: '192.168.1.50' })}
            {field('device', 'ID urządzenia', tuya.device_id, device_id => change(device.id, { tuya_local: { ...tuya, device_id } }), undefined, { max: 64 })}
            {field('key', 'Klucz lokalny', tuya.local_key, local_key => change(device.id, { tuya_local: { ...tuya, local_key } }), 'Przycisk „Pobierz klucz” wpisze go sam, jeśli w zakładce Brama jest zapisany dostęp do chmury Tuya.', { type: 'password', max: 64 })}
            <div className="form-field"><FieldLabel htmlFor={at('dp')} help="Numer włącznika w urządzeniu. Gniazdka i przekaźniki mają zwykle 1, żarówki 20.">Numer funkcji (DP)</FieldLabel>
              <input id={at('dp')} type="number" min={1} max={255} value={tuya.dp} disabled={busy} onChange={event => change(device.id, { tuya_local: { ...tuya, dp: Number(event.target.value) } })} /></div>
          </div></>}
        {http && <div className="gate-grid">
          {field('on', 'Adres włączenia', http.on_url, on_url => change(device.id, { http: { ...http, on_url } }), undefined, { placeholder: 'http://192.168.1.50/relay/0?turn=on' })}
          {field('off', 'Adres wyłączenia', http.off_url, off_url => change(device.id, { http: { ...http, off_url } }), 'Przycisk zasilania komputera ma ten sam adres w obu polach. Wtedy podaj też adres stanu: JARVIS naciśnie go tylko, gdy zna stan.', { placeholder: 'http://192.168.1.50/relay/0?turn=off' })}
          {field('status', 'Adres stanu', http.status_url, status_url => change(device.id, { http: { ...http, status_url } }), 'Bez niego JARVIS powie tylko, że wysłał polecenie.', { placeholder: 'http://192.168.1.50/relay/0' })}
          {field('match', 'Tekst oznaczający „włączone”', http.status_on_match, status_on_match => change(device.id, { http: { ...http, status_on_match } }), 'Fragment odpowiedzi z adresu stanu, gdy urządzenie jest włączone.', { max: 120, placeholder: '"ison":true' })}
          {field('user', 'Login (opcjonalnie)', http.username, username => change(device.id, { http: { ...http, username } }), undefined, { max: 120 })}
          {field('password', 'Hasło (opcjonalnie)', http.password, password => change(device.id, { http: { ...http, password } }), undefined, { type: 'password', max: 200 })}
        </div>}
        {home && <div className="gate-grid">
          {field('entity', 'Encja', home.entity_id, entity_id => change(device.id, { home_assistant: { ...home, entity_id } }), undefined, { max: 120, placeholder: 'light.biuro' })}
          {field('url', 'Adres Home Assistant', home.url, url => change(device.id, { home_assistant: { ...home, url } }), undefined, { max: 300, placeholder: 'http://192.168.1.10:8123' })}
          {field('token', 'Token', home.token, token => change(device.id, { home_assistant: { ...home, token } }), 'Profil w Home Assistant → Długoterminowe tokeny dostępu.', { type: 'password', max: 4096 })}
        </div>}
        <label className="gate-check"><input type="checkbox" checked={device.enabled} disabled={busy} onChange={event => change(device.id, { enabled: event.target.checked })} />Używaj w panelu i głosem</label>
        <label className="gate-check"><input type="checkbox" checked={device.ask_on} disabled={busy} onChange={event => change(device.id, { ask_on: event.target.checked })} />Pytaj przed włączeniem</label>
        <label className="gate-check"><input type="checkbox" checked={device.ask_off} disabled={busy} onChange={event => change(device.id, { ask_off: event.target.checked })} />Pytaj przed wyłączeniem</label>
        <div className="gate-actions">
          {saved.includes(device.id) && device.enabled && <button type="button" className="button subtle" disabled={busy} onClick={() => { void run(async () => { const on = await readSwitch(credential, signal(), device.id); return label + ': ' + (on === null ? 'odpowiada, ale nie podaje stanu.' : on ? 'włączone.' : 'wyłączone.') }) }}>Sprawdź zapisane połączenie</button>}
          <button type="button" className="button subtle" disabled={busy} onClick={() => setDevices(devices.filter(d => d.id !== device.id))}><Trash2 aria-hidden="true" />Usuń {label}</button></div>
      </fieldset>
    })}
    <p className="gate-caption">Zaznacz „Pytaj przed włączeniem” przy wszystkim, co może kogoś zranić albo wzniecić pożar bez nadzoru: sprężarce, podnośniku, grzejniku, elektronarzędziach.</p>
    <div className="gate-actions">
      <button type="button" className="button secondary" disabled={busy || devices.length >= 40} onClick={() => { setStatus(null); setDevices([...devices, newDevice()]) }}><Plus aria-hidden="true" />Dodaj urządzenie</button>
      <button type="button" className="button primary" disabled={busy} onClick={() => { void save() }}><Save aria-hidden="true" />Zapisz</button></div>
    {status && <p className="workshop-caption" role="status">{status}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </div>
}
