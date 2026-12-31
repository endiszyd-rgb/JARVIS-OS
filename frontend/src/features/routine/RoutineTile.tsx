import { useEffect, useRef, useState } from 'react'
import { DoorClosed, DoorOpen, Settings2, Store } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'
import './routine.css'

type Action = 'otworz' | 'zamknij'
interface Config { otworz: { devices: string[] | null; heat: boolean; target: number }; zamknij: { devices: string[] | null; heat_off: boolean } }
interface Routines { config: Config; revision: number; devices: { id: string; name: string; kind: string }[]; heating: boolean }
interface Result { action: Action; wykonano: string[]; nie_wykonano: string[]; brama?: string; czujniki?: string[] }

/** Start and end of the workday in one click. Hidden until there is something to switch. The gate is only reported. */
export function RoutineTile({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [data, setData] = useState<Routines | null>(null)
  const [draft, setDraft] = useState<Config | null>(null)
  const [result, setResult] = useState<Result | null>(null)
  const [busy, setBusy] = useState<Action | 'save' | null>(null)
  const [error, setError] = useState('')
  const unauthorized = useRef(onUnauthorized)
  unauthorized.current = onUnauthorized
  const failed = (failure: unknown, text: string) => {
    if (failure instanceof ApiError && failure.status === 401) unauthorized.current(); else setError(text)
  }
  useEffect(() => {
    const controller = new AbortController()
    apiRequest('/api/v1/routines', controller.signal, credential).then(value => { if (!controller.signal.aborted) setData(value as Routines) })
      .catch(failure => { if (!controller.signal.aborted && failure instanceof ApiError && failure.status === 401) unauthorized.current() })
    return () => controller.abort()
  }, [credential])

  async function run(action: Action) {
    setBusy(action); setError(''); setResult(null)
    try { setResult({ ...await apiRequest('/api/v1/routines/run', new AbortController().signal, credential, { method: 'POST', body: { akcja: action }, timeoutMs: 40000 }) as Omit<Result, 'action'>, action }) }
    catch (failure) { failed(failure, 'Nie wiadomo, co zostało zrobione. Sprawdź urządzenia i ogrzewanie.') } finally { setBusy(null) }
  }
  async function save() {
    setBusy('save'); setError('')
    try { setData(await apiRequest('/api/v1/routines', new AbortController().signal, credential, { method: 'PUT', body: { revision: data!.revision, config: draft } }) as Routines); setDraft(null) }
    catch (failure) {
      if (failure instanceof ApiError && failure.status === 409) {
        try { setData(await apiRequest('/api/v1/routines', new AbortController().signal, credential) as Routines); setDraft(null) } catch { /* the message below is enough */ }
        setError('Ustawienia zmieniły się w innym oknie. Wczytałem nowe, sprawdź je i zmień jeszcze raz.')
      } else failed(failure, 'Nie udało się zapisać.')
    } finally { setBusy(null) }
  }
  if (!data || (!data.devices.length && !data.heating)) return null
  const picked = (action: Action, id: string, kind: string) => { const list = draft![action].devices; return list === null ? kind === 'light' : list.includes(id) }
  const toggle = (action: Action, id: string) => setDraft(value => {
    const on = data.devices.filter(d => picked(action, d.id, d.kind)).map(d => d.id)
    return { ...value!, [action]: { ...value![action], devices: on.includes(id) ? on.filter(x => x !== id) : [...on, id] } }
  })
  const part = (action: Action, title: string) => <fieldset className="routine-part"><legend>{title}</legend>
    {data.devices.map(d => <label key={d.id} className="voice-check"><input type="checkbox" checked={picked(action, d.id, d.kind)} onChange={() => toggle(action, d.id)} />{action === 'otworz' ? 'Włącz' : 'Wyłącz'}: {d.name}</label>)}
    {data.heating && (action === 'otworz'
      ? <><label className="voice-check"><input type="checkbox" checked={draft!.otworz.heat} onChange={event => setDraft({ ...draft!, otworz: { ...draft!.otworz, heat: event.target.checked } })} />Włącz ogrzewanie</label>
        {draft!.otworz.heat && <label className="routine-target">Temperatura (°C)<input type="number" min={5} max={28} step={0.5} value={draft!.otworz.target} onChange={event => setDraft({ ...draft!, otworz: { ...draft!.otworz, target: Number(event.target.value) } })} /></label>}</>
      : <label className="voice-check"><input type="checkbox" checked={draft!.zamknij.heat_off} onChange={event => setDraft({ ...draft!, zamknij: { ...draft!.zamknij, heat_off: event.target.checked } })} />Wyłącz ogrzewanie</label>)}
  </fieldset>
  return <section className="panel routine-tile" aria-labelledby="routine-title">
    <div className="switches-head"><h2 className="panel-heading" id="routine-title"><Store aria-hidden="true" />Warsztat</h2>
      <button type="button" className="icon-button" aria-label="Ustaw, co się włącza i wyłącza" aria-expanded={draft !== null} onClick={() => setDraft(draft ? null : data.config)}><Settings2 aria-hidden="true" /></button></div>
    <div className="routine-buttons">
      <button type="button" className="button secondary" disabled={busy !== null} onClick={() => { void run('otworz') }}><DoorOpen aria-hidden="true" />{busy === 'otworz' ? 'Otwieram…' : 'Otwieram warsztat'}</button>
      <button type="button" className="button secondary" disabled={busy !== null} onClick={() => { void run('zamknij') }}><DoorClosed aria-hidden="true" />{busy === 'zamknij' ? 'Zamykam…' : 'Zamykam warsztat'}</button>
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {result && <div role="status" className="routine-result">
      {result.nie_wykonano.length > 0 && <><p className="routine-warning"><strong>Do sprawdzenia</strong></p><ul>{result.nie_wykonano.map(text => <li key={text} className="routine-warning">{text}</li>)}</ul></>}
      {result.czujniki?.map(text => <p key={text} className="routine-warning">{text}</p>)}
      {result.brama && <p>{result.brama} {result.action === 'zamknij' && result.brama !== 'Brama jest zamknięta.' && <a href="#/gate">Przejdź do bramy</a>}</p>}
      <ul>{result.wykonano.map(text => <li key={text}>{text}</li>)}</ul></div>}
    {draft && <div className="routine-settings">{part('otworz', 'Przy otwieraniu')}{part('zamknij', 'Przy zamykaniu')}
      <button type="button" className="button primary" disabled={busy !== null} onClick={() => { void save() }}>Zapisz</button></div>}
  </section>
}
