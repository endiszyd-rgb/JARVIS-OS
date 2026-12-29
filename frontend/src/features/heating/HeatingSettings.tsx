import { useEffect, useState } from 'react'
import { Flame, Plus, Radar, Save, Trash2 } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'
import { FieldLabel } from '../../components/HelpTip'
import { DAYS } from './api'
import type { ScheduleEntry } from './api'
import './heating.css'

interface Config {
  enabled: boolean; name: string; url: string; token: string; token_set?: boolean; poll_seconds: number; offline_alarm_seconds: number
  default_ramp: number | null; schedule_enabled: boolean; schedule: ScheduleEntry[]
}
const object = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)
const newId = () => Math.random().toString(36).slice(2, 10).padEnd(8, '0')

/** The burner controller (ESP32) in JARVIS: address, token from the burner panel, alarms and the weekly schedule. */
export function HeatingSettings({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [draft, setDraft] = useState<Config | null>(null)
  const [revision, setRevision] = useState(0)
  const [missing, setMissing] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const fail = (failure: unknown) => {
    if (failure instanceof ApiError && failure.status === 401) { onUnauthorized(); return }
    setError(failure instanceof ApiError && (failure.status === 422 || failure.status === 502) && failure.detail ? failure.detail.replace('Invalid configuration: ', '')
      : failure instanceof ApiError && failure.status === 409 ? 'Ustawienia zmieniły się w innym oknie — odśwież stronę.' : 'Nie udało się zapisać.')
  }
  const apply = (value: Record<string, unknown>) => {
    setDraft(value.config as Config); setRevision(value.revision as number); setMissing(Array.isArray(value.missing) ? value.missing as string[] : [])
  }
  useEffect(() => {
    const controller = new AbortController()
    apiRequest('/api/v1/config/burner', controller.signal, credential).then(value => { if (object(value)) apply(value) })
      .catch(failure => { if (!controller.signal.aborted) fail(failure) })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [credential])

  async function save() {
    if (!draft) return
    setBusy(true); setError(null); setStatus(null)
    try {
      const value = await apiRequest('/api/v1/config/burner', new AbortController().signal, credential, { method: 'PUT', body: { revision, config: draft } })
      if (object(value)) { apply(value); setStatus('Zapisano.') }
    } catch (failure) { fail(failure) } finally { setBusy(false) }
  }
  async function test() {
    setBusy(true); setError(null); setStatus(null)
    try {
      const value = await apiRequest('/api/v1/config/burner/test', new AbortController().signal, credential, { method: 'POST', body: {}, timeoutMs: 15000 })
      if (object(value)) setStatus('Połączenie działa. ' + String(value.summary))
    } catch (failure) { fail(failure) } finally { setBusy(false) }
  }

  if (!draft) return error ? <p className="form-error" role="alert">{error}</p> : <p className="workshop-caption">Wczytuję…</p>
  const set = (changes: Partial<Config>) => setDraft({ ...draft, ...changes })
  const entry = (index: number, changes: Partial<ScheduleEntry>) => set({ schedule: draft.schedule.map((item, i) => i === index ? { ...item, ...changes } : item) })
  const toggleDay = (index: number, day: string) => {
    const days = draft.schedule[index].days
    entry(index, { days: days.includes(day) ? days.filter(d => d !== day) : [...days, day] })
  }
  return <div className="settings-block heating-settings">
    <h2 className="panel-heading"><Flame aria-hidden="true" />Ogrzewanie — palnik</h2>
    <p className="panel-description">Sterownik palnika (ESP32) sam pilnuje bezpieczeństwa i temperatury. JARVIS jest jego panelem: zadaje temperaturę, prowadzi harmonogram, zapisuje historię, zgłasza awarie i słucha poleceń głosowych.</p>
    <label className="voice-check"><input type="checkbox" checked={draft.enabled} disabled={busy} onChange={event => set({ enabled: event.target.checked })} />Palnik podłączony do JARVIS-a</label>
    {missing.length > 0 && <p className="workshop-caption">Do uzupełnienia: {missing.join(', ')}.</p>}
    <div className="gate-grid">
      <div className="form-field"><label htmlFor="burner-name">Nazwa</label>
        <input id="burner-name" value={draft.name} maxLength={40} disabled={busy} onChange={event => set({ name: event.target.value })} /></div>
      <div className="form-field"><FieldLabel htmlFor="burner-url" help="Adres sterownika w sieci warsztatu: http://palnik.local albo adres IP z routera (np. http://192.168.1.50). Raspberry z JARVIS-em musi być w tej samej sieci.">Adres palnika</FieldLabel>
        <input id="burner-url" value={draft.url} maxLength={120} placeholder="http://palnik.local" disabled={busy} onChange={event => set({ url: event.target.value })} /></div>
      <div className="form-field"><FieldLabel htmlFor="burner-token" help="Na panelu palnika: Ustawienia → JARVIS i dostęp → Wygeneruj → Zapisz ustawienia. Skopiuj token tutaj. Bez niego JARVIS tylko odczytuje stan.">Token z panelu palnika</FieldLabel>
        <input id="burner-token" type="password" autoComplete="off" value={draft.token} maxLength={64} disabled={busy} onChange={event => set({ token: event.target.value })} /></div>
      <div className="form-field"><FieldLabel htmlFor="burner-ramp" help="W ile minut dojść do zadanej temperatury, gdy polecenie nie mówi inaczej. Puste = jak ustawiono w palniku.">Domyślne dojście (min)</FieldLabel>
        <input id="burner-ramp" type="number" min={0} max={600} value={draft.default_ramp ?? ''} disabled={busy} onChange={event => set({ default_ramp: event.target.value === '' ? null : Number(event.target.value) })} /></div>
      <div className="form-field"><FieldLabel htmlFor="burner-offline" help="Po ilu sekundach bez odpowiedzi palnika JARVIS zgłasza alarm „brak kontaktu”. Palnik w tym czasie pracuje dalej sam.">Alarm braku kontaktu (s)</FieldLabel>
        <input id="burner-offline" type="number" min={30} max={3600} value={draft.offline_alarm_seconds} disabled={busy} onChange={event => set({ offline_alarm_seconds: Number(event.target.value) })} /></div>
      <div className="form-field"><label htmlFor="burner-poll">Odczyt co (s)</label>
        <input id="burner-poll" type="number" min={3} max={120} value={draft.poll_seconds} disabled={busy} onChange={event => set({ poll_seconds: Number(event.target.value) })} /></div>
    </div>

    <fieldset className="gate-fieldset heating-schedule"><legend>Harmonogram</legend>
      <label className="voice-check"><input type="checkbox" checked={draft.schedule_enabled} disabled={busy} onChange={event => set({ schedule_enabled: event.target.checked })} />Włącz harmonogram (wykonuje JARVIS na Raspberry)</label>
      {draft.schedule.map((item, index) => <div key={item.id} className="heating-entry">
        <div className="heating-days" role="group" aria-label={'Dni wpisu ' + (index + 1)}>{DAYS.map(([day, label]) =>
          <button key={day} type="button" className={'heating-day' + (item.days.includes(day) ? ' on' : '')} aria-pressed={item.days.includes(day)} disabled={busy} onClick={() => toggleDay(index, day)}>{label}</button>)}</div>
        <input type="time" aria-label="Godzina" value={item.time} disabled={busy} onChange={event => entry(index, { time: event.target.value })} />
        <select aria-label="Czynność" value={item.on ? 'on' : 'off'} disabled={busy} onChange={event => entry(index, { on: event.target.value === 'on' })}><option value="on">grzej do</option><option value="off">wyłącz</option></select>
        {item.on && <input type="number" aria-label="Temperatura" min={5} max={28} step={0.5} value={item.target} disabled={busy} onChange={event => entry(index, { target: Number(event.target.value) })} />}
        <button type="button" className="icon-button" aria-label={'Usuń wpis ' + (index + 1)} disabled={busy} onClick={() => set({ schedule: draft.schedule.filter((_, i) => i !== index) })}><Trash2 aria-hidden="true" /></button>
      </div>)}
      <button type="button" className="button subtle" disabled={busy || draft.schedule.length >= 24} onClick={() => set({ schedule: [...draft.schedule, { id: newId(), days: ['pn', 'wt', 'sr', 'cz', 'pt'], time: '06:30', on: true, target: 18, ramp: null }] })}><Plus aria-hidden="true" />Dodaj wpis</button>
      <p className="gate-caption">Gdy Raspberry jest wyłączone, palnik trzyma ostatnią nastawę. Pominięte wyłączenie JARVIS nadrobi po starcie, pominiętego włączenia nie.</p>
    </fieldset>

    <div className="gate-actions">
      <button type="button" className="button primary" disabled={busy} onClick={() => { void save() }}><Save aria-hidden="true" />Zapisz</button>
      <button type="button" className="button secondary" disabled={busy} onClick={() => { void test() }}><Radar aria-hidden="true" />Sprawdź połączenie</button>
    </div>
    {status && <p className="workshop-caption" role="status">{status}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </div>
}
