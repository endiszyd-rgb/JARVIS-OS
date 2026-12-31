import { useEffect, useRef, useState } from 'react'
import { BellRing } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'
import '../routine/routine.css'
import './notifications.css'

interface Config {
  brama: { enabled: boolean; minutes: number }
  po_godzinach: { enabled: boolean; od: string; do: string; devices: string[] | null; heating: boolean }
  komputer: { enabled: boolean }
}
interface Watch { config: Config; revision: number; devices: { id: string; name: string; kind: string }[]; heating: boolean; gate: boolean }

/** What JARVIS mentions by himself, without being asked. He only tells; he never switches or closes anything. */
export function WatchSettings({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [data, setData] = useState<Watch | null>(null)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const unauthorized = useRef(onUnauthorized)
  unauthorized.current = onUnauthorized
  const failed = (failure: unknown, text: string) => { if (failure instanceof ApiError && failure.status === 401) unauthorized.current(); else setError(text) }
  useEffect(() => {
    const controller = new AbortController()
    apiRequest('/api/v1/config/watch', controller.signal, credential).then(value => { if (!controller.signal.aborted) setData(value as Watch) })
      .catch(failure => { if (!controller.signal.aborted) failed(failure, 'Nie udało się odczytać ustawień.') })
    return () => controller.abort()
  }, [credential])

  function change<K extends keyof Config>(rule: K, part: Partial<Config[K]>) {
    setMessage('')
    setData(value => ({ ...value!, config: { ...value!.config, [rule]: { ...value!.config[rule], ...part } } }))
  }
  async function save() {
    setBusy(true); setError(''); setMessage('')
    try { setData(await apiRequest('/api/v1/config/watch', new AbortController().signal, credential, { method: 'PUT', body: { revision: data!.revision, config: data!.config } }) as Watch); setMessage('Zapisano.') }
    catch (failure) { failed(failure, failure instanceof ApiError && failure.status === 409 ? 'Ustawienia zmieniły się w innym oknie. Odśwież stronę.' : failure instanceof ApiError && failure.status === 422 ? 'Podaj od 10 do 600 minut i dwie różne godziny.' : 'Nie udało się zapisać.') }
    finally { setBusy(false) }
  }
  if (!data) return error ? <p className="form-error" role="alert">{error}</p> : null
  const { brama, po_godzinach: late, komputer } = data.config
  const picked = (device: Watch['devices'][number]) => late.devices === null ? device.kind === 'light' : late.devices.includes(device.id)
  const pick = (id: string) => { const now = data.devices.filter(picked).map(device => device.id); change('po_godzinach', { devices: now.includes(id) ? now.filter(x => x !== id) : [...now, id] }) }
  return <section className="panel" aria-labelledby="watch-title"><h2 className="panel-heading" id="watch-title"><BellRing aria-hidden="true" />JARVIS sam zwróci uwagę</h2>
    <p className="panel-description">Powiadomienie w panelu i na telefonach włączonych poniżej. JARVIS sprawdza co 5 minut, mówi raz i niczego sam nie przełącza.</p>
    <div className="report-grid">
      {data.gate && <fieldset className="routine-part"><legend>Otwarta brama</legend>
        <label className="voice-check"><input type="checkbox" checked={brama.enabled} disabled={busy} onChange={event => change('brama', { enabled: event.target.checked })} />Powiadamiaj o otwartej bramie</label>
        <label className="routine-target">Po ilu minutach<input type="number" min={10} max={600} step={5} value={brama.minutes || ''} disabled={busy} onChange={event => change('brama', { minutes: Math.round(Number(event.target.value)) })} /></label>
        <p className="panel-description">Działa tylko z czujnikiem położenia bramy. Bez niego JARVIS nie wie, czy jest otwarta.{late.enabled && ' Po godzinach wystarczy 10 minut.'}</p>
      </fieldset>}
      {(data.devices.length > 0 || data.heating) && <fieldset className="routine-part"><legend>Włączone po godzinach</legend>
        <label className="voice-check"><input type="checkbox" checked={late.enabled} disabled={busy} onChange={event => change('po_godzinach', { enabled: event.target.checked })} />Powiadamiaj, co zostało włączone</label>
        <div className="heating-entry"><label className="routine-target">Od<input type="time" value={late.od} disabled={busy} onChange={event => change('po_godzinach', { od: event.target.value })} /></label>
          <label className="routine-target">Do<input type="time" value={late.do} disabled={busy} onChange={event => change('po_godzinach', { do: event.target.value })} /></label></div>
        {data.devices.map(device => <label className="voice-check" key={device.id}><input type="checkbox" checked={picked(device)} disabled={busy} onChange={() => pick(device.id)} />{device.name}</label>)}
        {data.heating && <label className="voice-check"><input type="checkbox" checked={late.heating} disabled={busy} onChange={event => change('po_godzinach', { heating: event.target.checked })} />Ogrzewanie</label>}
      </fieldset>}
      <fieldset className="routine-part"><legend>Komputer JARVIS-a</legend>
        <label className="voice-check"><input type="checkbox" checked={komputer.enabled} disabled={busy} onChange={event => change('komputer', { enabled: event.target.checked })} />Powiadamiaj o kłopotach</label>
        <p className="panel-description">Mało miejsca, przegrzanie, słaby zasilacz, brak kopii zapasowej.</p>
      </fieldset>
    </div>
    <button type="button" className="button primary" disabled={busy} onClick={() => { void save() }}>Zapisz</button>
    {message && <p className="panel-description" role="status">{message}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </section>
}
