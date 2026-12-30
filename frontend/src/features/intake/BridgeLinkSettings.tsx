import { useEffect, useRef, useState } from 'react'
import { Link2 } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'

interface Status { state: 'none' | 'waiting' | 'paired'; check?: string; voice?: boolean; ready?: boolean; problem?: string }
const PATH = '/api/v1/bridge/link'

/** Pairing with AutoLogika: paste the code made there, then compare the same short mark on both screens. */
export function BridgeLinkSettings({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [status, setStatus] = useState<Status | null>(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [leaving, setLeaving] = useState(false)
  const unauthorized = useRef(onUnauthorized)
  unauthorized.current = onUnauthorized
  const epoch = useRef(0)
  const state = status?.state
  useEffect(() => {
    const controller = new AbortController()
    let reading = false
    const read = () => {
      if (reading) return
      const mine = epoch.current
      reading = true
      apiRequest(PATH, controller.signal, credential).then(value => { if (!controller.signal.aborted && epoch.current === mine) setStatus(value as Status) })
        .catch(failure => { if (controller.signal.aborted) return; if (failure instanceof ApiError && failure.status === 401) unauthorized.current(); else setMessage('Nie udało się odczytać stanu połączenia.') })
        .finally(() => { reading = false })
    }
    if (state === undefined || state === 'waiting') read()
    const timer = state === 'waiting' ? window.setInterval(read, 2000) : undefined
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [credential, state])
  const act = async (path: string, options: { method: 'POST' | 'DELETE'; body?: unknown }, done?: (value: Status) => void) => {
    epoch.current += 1; setBusy(true); setMessage('')
    try { const value = await apiRequest(path, new AbortController().signal, credential, { ...options, timeoutMs: 40000 }) as Status; setStatus(value); done?.(value) }
    catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) unauthorized.current()
      else setMessage(failure instanceof ApiError && failure.status === 409 && failure.detail ? failure.detail : 'Nie udało się. Spróbuj ponownie.')
    } finally { epoch.current += 1; setBusy(false) }
  }
  return <div className="settings-block" style={{ marginTop: 32 }} aria-labelledby="bridge-link-title">
    <h2 className="panel-heading" id="bridge-link-title"><Link2 aria-hidden="true" />Połączenie do przyjmowania aut</h2>
    <p className="panel-description">Podyktujesz przyjęcie JARVIS-owi, a po Twoim potwierdzeniu zlecenie i termin zapiszą się w AutoLogice.</p>
    {state === 'none' && <>
      {status?.problem && <p role="alert">{status.problem}</p>}
      <div className="form-field"><label htmlFor="bridge-code">Kod z AutoLogiki (Ustawienia → Połączenie z JARVIS-em → Połącz JARVIS-a)</label>
        <input id="bridge-code" autoComplete="off" spellCheck={false} value={text} onChange={event => setText(event.target.value)} placeholder="JARVIS1-…" /></div>
      <div className="camera-actions"><button type="button" className="button primary" disabled={busy || !text.trim()} onClick={() => void act(PATH, { method: 'POST', body: { text } }, () => setText(''))}>{busy ? 'Łączenie…' : 'Połącz'}</button></div></>}
    {state === 'waiting' && <>
      <p role="status">Teraz zatwierdź to urządzenie w AutoLogice. Musi tam być widoczny ten sam odcisk: <strong>{status?.check}</strong></p>
      {status?.problem && <p className="panel-description">{status.problem}</p>}
      <div className="camera-actions"><button type="button" className="button secondary" disabled={busy} onClick={() => void act(PATH, { method: 'DELETE' })}>Anuluj</button></div></>}
    {state === 'paired' && <>
      <p><strong>Połączono z AutoLogiką.</strong> {status?.voice ? 'Zapis działa po Twoim „tak” albo przyciskiem w panelu.' : 'Każde przyjęcie zapisujesz przyciskiem w panelu. Zapis po samym „tak” włączysz w AutoLogice.'}</p>
      <p className="panel-description">Odcisk tego urządzenia: {status?.check}</p>
      {leaving ? <><p>Rozłączyć? Potem odłącz JARVIS-a także w AutoLogice.</p>
        <div className="camera-actions"><button type="button" className="button danger" disabled={busy} onClick={() => void act(PATH, { method: 'DELETE' }, () => setLeaving(false))}>Tak, rozłącz</button>{' '}
        <button type="button" className="button secondary" onClick={() => setLeaving(false)}>Zostaw</button></div></>
        : <div className="camera-actions"><button type="button" className="button secondary" disabled={busy} onClick={() => void act(`${PATH}/test`, { method: 'POST' }, value => setMessage(value.ready ? 'AutoLogika odpowiada i przyjmie zapis.' : 'AutoLogika odpowiada, ale nie pozwala teraz na zapis.'))}>Sprawdź połączenie</button>{' '}
          <button type="button" className="button secondary" onClick={() => setLeaving(true)}>Rozłącz</button></div>}</>}
    {message && <p role="status">{message}</p>}
  </div>
}
