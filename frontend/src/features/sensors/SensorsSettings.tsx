import { useEffect, useState } from 'react'
import { Plus, Save, Search, Thermometer, Trash2 } from 'lucide-react'
import { ApiError } from '../../api'
import { FieldLabel } from '../../components/HelpTip'
import { KINDS, ON_OFF, findSensors, readSettings, saveSettings } from './api'
import type { Alert, Config, Kind, Sensor, Stored } from './api'
import '../switches/switches.css'
import './sensors.css'

const newSensor = (): Sensor => ({ id: Math.random().toString(36).slice(2, 10).padEnd(8, '0'), name: '', kind: 'temperature', topic: '', field: '', unit: '', on_value: 'ON', off_value: 'OFF', availability_topic: '', max_age_minutes: 30,
  alert: { enabled: false, low: null, high: null, minutes: 0, from_time: '', to_time: '', lost: false }, closing: false })

/** The broker and the sensors JARVIS reads from it. Reading only. */
export function SensorsSettings({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [config, setConfig] = useState<Config | null>(null)
  const [revision, setRevision] = useState(0)
  const [found, setFound] = useState<Sensor[]>([])
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const fail = (failure: unknown) => {
    if (failure instanceof ApiError && failure.status === 401) { onUnauthorized(); return }
    setError(failure instanceof ApiError && failure.detail && (failure.status === 422 || failure.status === 502) ? failure.detail
      : failure instanceof ApiError && failure.status === 409 ? 'Ustawienia zmieniły się w innym oknie. Odśwież stronę.' : failure instanceof ApiError ? failure.message : 'Nie udało się. Spróbuj ponownie.')
  }
  const apply = (value: Stored) => { setConfig(value.config); setRevision(value.revision) }
  useEffect(() => {
    const controller = new AbortController()
    readSettings(credential, controller.signal).then(value => { if (!controller.signal.aborted) apply(value) }).catch(failure => { if (!controller.signal.aborted) fail(failure) })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [credential])
  async function run(work: () => Promise<string>) {
    setBusy(true); setError(null); setStatus(null)
    try { setStatus(await work()) } catch (failure) { fail(failure) } finally { setBusy(false) }
  }
  if (!config) return error ? <p className="form-error" role="alert">{error}</p> : <p className="workshop-caption">Wczytuję…</p>
  const put = (changes: Partial<Config>) => { setStatus(null); setConfig({ ...config, ...changes }) }
  const change = (id: string, changes: Partial<Sensor>) => put({ sensors: config.sensors.map(s => s.id === id ? { ...s, ...changes } : s) })
  const same = (a: Sensor, b: Sensor) => a.topic === b.topic && a.field === b.field
  const find = () => run(async () => {
    apply(await saveSettings(credential, { config, revision }))
    const result = await findSensors(credential), fresh = result.sensors.filter(s => !config.sensors.some(own => same(own, s)))
    setFound(fresh)
    return (fresh.length ? 'Wybierz czujniki z listy, potem zapisz.' : 'Nie znalazłem nowych czujników.') + (result.skipped ? ` Pominąłem ${result.skipped}, których nie umiem odczytać.` : '')
  })
  const field = (id: string, title: string, value: string, set: (value: string) => void, help?: string, more: { type?: string; placeholder?: string; max?: number } = {}) =>
    <div className="form-field">{help ? <FieldLabel htmlFor={id} help={help}>{title}</FieldLabel> : <label htmlFor={id}>{title}</label>}
      <input id={id} type={more.type ?? 'text'} autoComplete="off" value={value} maxLength={more.max ?? 300} placeholder={more.placeholder} disabled={busy} onChange={event => set(event.target.value)} /></div>
  const number = (id: string, title: string, value: number, max: number, set: (value: number) => void, help?: string, min = 1) =>
    <div className="form-field">{help ? <FieldLabel htmlFor={id} help={help}>{title}</FieldLabel> : <label htmlFor={id}>{title}</label>}
      <input id={id} type="number" min={min} max={max} value={value} disabled={busy} onChange={event => set(Number(event.target.value))} /></div>
  const limit = (id: string, title: string, value: number | null, set: (value: number | null) => void) =>
    <div className="form-field"><label htmlFor={id}>{title}</label>
      <input id={id} type="number" step="any" value={value ?? ''} disabled={busy} onChange={event => set(event.target.value === '' ? null : Number(event.target.value))} /></div>
  const hour = (id: string, title: string, value: string, set: (value: string) => void, help?: string) =>
    <div className="form-field">{help ? <FieldLabel htmlFor={id} help={help}>{title}</FieldLabel> : <label htmlFor={id}>{title}</label>}
      <input id={id} type="time" value={value} disabled={busy} onChange={event => set(event.target.value)} /></div>
  const alertFields = (sensor: Sensor, at: (name: string) => string, words?: [string, string]) => {
    const alert = sensor.alert, set = (changes: Partial<Alert>) => change(sensor.id, { alert: { ...alert, ...changes } })
    return <div className="sensor-alert">
      <label className="gate-check"><input type="checkbox" checked={alert.enabled} disabled={busy} onChange={event => set({ enabled: event.target.checked })} />{words ? `Powiadom, gdy: ${words[0]}` : 'Powiadom o przekroczeniu'}</label>
      {alert.enabled && <><div className="gate-grid">
        {!words && <>{limit(at('low'), 'Gdy spadnie poniżej', alert.low, low => set({ low }))}{limit(at('high'), 'Gdy wzrośnie powyżej', alert.high, high => set({ high }))}</>}
        {number(at('minutes'), 'Gdy trwa co najmniej (min)', alert.minutes, 1440, minutes => set({ minutes }), '0 oznacza od razu.', 0)}
        {hour(at('from'), 'Tylko od godziny', alert.from_time, from_time => set({ from_time }), 'Np. od 20:00 do 06:00, żeby ruch i drzwi nie powiadamiały w godzinach pracy. Puste: przez całą dobę.')}
        {hour(at('to'), 'Do godziny', alert.to_time, to_time => set({ to_time }))}
      </div>
        <label className="gate-check"><input type="checkbox" checked={alert.lost} disabled={busy} onChange={event => set({ lost: event.target.checked })} />Powiadom też, gdy czujnik przestanie odpowiadać</label></>}
    </div>
  }

  return <div className="settings-block switches-settings">
    <h2 className="panel-heading"><Thermometer aria-hidden="true" />Czujniki</h2>
    <p className="panel-description">JARVIS odczyta czujniki, które wysyłają dane do brokera MQTT: ESPHome, Zigbee2MQTT albo Tasmota. Tylko czyta, niczego przez MQTT nie włącza. Potem zapytasz „Jarvis, ile jest stopni na hali?”.</p>
    <label className="gate-check"><input type="checkbox" checked={config.enabled} disabled={busy} onChange={event => put({ enabled: event.target.checked })} />Odczytuj czujniki</label>
    <div className="gate-grid">
      {field('mqtt-host', 'Adres IP brokera', config.host, host => put({ host }), 'Komputer albo Raspberry w sieci warsztatu, na którym działa broker, np. Mosquitto. Gdy to ten sam komputer co JARVIS, wpisz 127.0.0.1.', { max: 45, placeholder: '192.168.1.10' })}
      {number('mqtt-port', 'Port', config.port, 65535, port => put({ port }))}
      {field('mqtt-user', 'Login (opcjonalnie)', config.username, username => put({ username }), undefined, { max: 120 })}
      {field('mqtt-password', 'Hasło (opcjonalnie)', config.password, password => put({ password }), 'Połączenie z brokerem nie jest szyfrowane. Użyj hasła, którego nie masz nigdzie indziej.', { type: 'password', max: 200 })}
    </div>
    <div className="gate-actions"><button type="button" className="button secondary" disabled={busy || !config.host.trim()} onClick={() => { void find() }}><Search aria-hidden="true" />Zapisz i znajdź czujniki</button></div>
    {found.length > 0 && <ul className="gate-found" aria-label="Znalezione czujniki">{found.map(item => <li key={item.topic + item.field}><button type="button" className="button subtle" disabled={config.sensors.length >= 60}
      onClick={() => { put({ enabled: true, sensors: [...config.sensors, item] }); setFound(found.filter(s => s !== item)) }}><Plus aria-hidden="true" />{item.name} ({KINDS.find(([id]) => id === item.kind)?.[1]})</button></li>)}</ul>}
    {config.sensors.map((sensor, index) => {
      const label = sensor.name || 'Nowy czujnik ' + (index + 1), at = (name: string) => 'sensor-' + sensor.id + '-' + name, words = ON_OFF[sensor.kind]
      return <fieldset key={sensor.id} className="gate-fieldset"><legend>{label}</legend>
        <div className="gate-grid">
          {field(at('name'), 'Nazwa', sensor.name, name => change(sensor.id, { name }), undefined, { max: 60, placeholder: 'Temperatura hala' })}
          <div className="form-field"><label htmlFor={at('kind')}>Rodzaj</label>
            <select id={at('kind')} value={sensor.kind} disabled={busy} onChange={event => change(sensor.id, { kind: event.target.value as Kind })}>{KINDS.map(([id, text]) => <option key={id} value={id}>{text}</option>)}</select></div>
          {field(at('topic'), 'Temat MQTT', sensor.topic, topic => change(sensor.id, { topic }), undefined, { placeholder: 'hala/sensor/temperatura/state' })}
          {field(at('field'), 'Pole w JSON (opcjonalnie)', sensor.field, value => change(sensor.id, { field: value }), 'Tylko gdy czujnik wysyła kilka wartości naraz, np. temperature.', { max: 120 })}
          {words ? <>
            {field(at('on'), `Wartość „${words[0]}”`, sensor.on_value, on_value => change(sensor.id, { on_value }), undefined, { max: 40 })}
            {field(at('off'), `Wartość „${words[1]}”`, sensor.off_value, off_value => change(sensor.id, { off_value }), undefined, { max: 40 })}</>
            : field(at('unit'), 'Jednostka', sensor.unit, unit => change(sensor.id, { unit }), undefined, { max: 12, placeholder: sensor.kind === 'humidity' ? '%' : '°C' })}
          {field(at('available'), 'Temat dostępności (opcjonalnie)', sensor.availability_topic, availability_topic => change(sensor.id, { availability_topic }), 'Czujnik wysyła tam online albo offline. Dzięki temu JARVIS wie, że zamknięte drzwi nadal są zamknięte.')}
          {number(at('age'), 'Aktualny przez (min)', sensor.max_age_minutes, 1440, max_age_minutes => change(sensor.id, { max_age_minutes }), 'Starszy odczyt JARVIS poda jako ostatni znany, a nie obecny.')}
        </div>
        {(sensor.kind === 'opening' || sensor.kind === 'alarm') && <label className="gate-check"><input type="checkbox" checked={sensor.closing} disabled={busy} onChange={event => change(sensor.id, { closing: event.target.checked })} />Sprawdzaj przy zamykaniu warsztatu i w raporcie wieczornym</label>}
        {alertFields(sensor, at, words)}
        <div className="gate-actions"><button type="button" className="button subtle" disabled={busy} onClick={() => put({ sensors: config.sensors.filter(s => s.id !== sensor.id) })}><Trash2 aria-hidden="true" />Usuń {label}</button></div>
      </fieldset>
    })}
    <p className="gate-caption">Powiadomienia przyjdą na telefony dodane w widoku Powiadomienia. Bez prądu, internetu albo JARVIS-a nie przyjdą, więc to nie jest system alarmowy. Czujników dymu, gazu i czadu nie zastępuj odczytem w JARVIS-ie.</p>
    <div className="gate-actions">
      <button type="button" className="button secondary" disabled={busy || config.sensors.length >= 60} onClick={() => put({ sensors: [...config.sensors, newSensor()] })}><Plus aria-hidden="true" />Dodaj ręcznie</button>
      <button type="button" className="button primary" disabled={busy} onClick={() => { void run(async () => { apply(await saveSettings(credential, { config, revision })); return 'Zapisano.' }) }}><Save aria-hidden="true" />Zapisz</button></div>
    {status && <p className="workshop-caption" role="status">{status}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </div>
}
