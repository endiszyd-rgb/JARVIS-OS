import { useEffect, useRef, useState } from 'react'
import { Newspaper } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'
import { DAYS } from '../heating/api'
import '../heating/heating.css'
import '../routine/routine.css'
import './notifications.css'

type Kind = 'poranny' | 'wieczorny'
interface Entry { enabled: boolean; time: string; days: string[] }
interface Reports { config: Record<Kind, Entry>; revision: number }
const TITLES: [Kind, string, string][] = [
  ['poranny', 'Poranny', 'Zlecenia na dziś, po terminie i do odbioru, zadania, alarmy palnika i kłopoty z Raspberry.'],
  ['wieczorny', 'Wieczorny', 'Co zostało włączone, czy brama jest zamknięta i czy ogrzewanie jest wyłączone.'],
]

/** When JARVIS sends the morning and evening report, and what it would say now. */
export function ReportSettings({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [data, setData] = useState<Reports | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [shown, setShown] = useState<{ kind: Kind; text: string } | null>(null)
  const unauthorized = useRef(onUnauthorized)
  unauthorized.current = onUnauthorized
  const failed = (failure: unknown, text: string) => { if (failure instanceof ApiError && failure.status === 401) unauthorized.current(); else setError(text) }
  useEffect(() => {
    const controller = new AbortController()
    apiRequest('/api/v1/config/reports', controller.signal, credential).then(value => { if (!controller.signal.aborted) setData(value as Reports) })
      .catch(failure => { if (!controller.signal.aborted) failed(failure, 'Nie udało się odczytać ustawień raportów.') })
    return () => controller.abort()
  }, [credential])

  async function save() {
    setBusy(true); setError(''); setMessage('')
    try { setData(await apiRequest('/api/v1/config/reports', new AbortController().signal, credential, { method: 'PUT', body: data }) as Reports); setMessage('Zapisano.') }
    catch (failure) { failed(failure, failure instanceof ApiError && failure.status === 409 ? 'Ustawienia zmieniły się w innym oknie. Odśwież stronę.' : failure instanceof ApiError && failure.status === 422 ? 'Podaj godzinę i co najmniej jeden dzień.' : 'Nie udało się zapisać.') }
    finally { setBusy(false) }
  }
  async function show(kind: Kind) {
    setBusy(true); setError(''); setShown(null)
    try { setShown({ kind, text: (await apiRequest('/api/v1/reports/show', new AbortController().signal, credential, { method: 'POST', body: { ktory: kind }, timeoutMs: 40000 }) as { text: string }).text }) }
    catch (failure) { failed(failure, 'Nie udało się przygotować raportu.') } finally { setBusy(false) }
  }
  const change = (kind: Kind, part: Partial<Entry>) => setData(value => ({ ...value!, config: { ...value!.config, [kind]: { ...value!.config[kind], ...part } } }))
  return <section className="panel" aria-labelledby="reports-title"><h2 className="panel-heading" id="reports-title"><Newspaper aria-hidden="true" />Raport poranny i wieczorny</h2>
    <p className="panel-description">Trafia do powiadomień i na telefony włączone poniżej.</p>
    {data && <div className="report-grid">{TITLES.map(([kind, title, about]) => { const entry = data.config[kind]; return <fieldset key={kind} className="routine-part"><legend>{title}</legend>
      <p className="panel-description">{about}</p>
      <label className="voice-check"><input type="checkbox" checked={entry.enabled} disabled={busy} onChange={event => change(kind, { enabled: event.target.checked })} />Wysyłaj</label>
      <div className="heating-entry"><input type="time" aria-label={'Godzina: ' + title.toLowerCase()} value={entry.time} disabled={busy} onChange={event => change(kind, { time: event.target.value })} />
        <div className="heating-days" role="group" aria-label={'Dni: ' + title.toLowerCase()}>{DAYS.map(([day, label]) =>
          <button key={day} type="button" className={'heating-day' + (entry.days.includes(day) ? ' on' : '')} aria-pressed={entry.days.includes(day)} disabled={busy} onClick={() => change(kind, { days: entry.days.includes(day) ? entry.days.filter(d => d !== day) : [...entry.days, day] })}>{label}</button>)}</div></div>
      <button type="button" className="button subtle" disabled={busy} onClick={() => { void show(kind) }}>Pokaż teraz</button>
      {shown?.kind === kind && <p role="status">{shown.text}</p>}
    </fieldset> })}</div>}
    {data && <button type="button" className="button primary" disabled={busy} onClick={() => { void save() }}>Zapisz</button>}
    {message && <p className="panel-description" role="status">{message}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </section>
}
