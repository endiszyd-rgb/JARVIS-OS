import { useEffect, useRef, useState } from 'react'
import { CircleAlert } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'

interface Item { id: string; sent_at: string; wait_seconds: number }
const PATH = '/api/v1/intake/unresolved'

/** Intakes sent to AutoLogika whose result is unknown. They stop all further ones, so the owner can settle them here. Hidden when there are none. */
export function UnresolvedIntakes({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [items, setItems] = useState<Item[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const unauthorized = useRef(onUnauthorized)
  unauthorized.current = onUnauthorized
  const epoch = useRef(0)  // an answer read before the click must not bring the entry back
  useEffect(() => {
    const controller = new AbortController()
    const read = () => {
      const mine = epoch.current
      apiRequest(PATH, controller.signal, credential).then(value => { if (!controller.signal.aborted && epoch.current === mine) setItems((value as { items: Item[] }).items) })
        .catch(failure => { if (!controller.signal.aborted && failure instanceof ApiError && failure.status === 401) unauthorized.current() })
    }
    read()
    const timer = window.setInterval(read, 30000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [credential])
  const settle = async (id: string, found: boolean) => {
    epoch.current += 1; setBusy(true); setError('')
    try { setItems((await apiRequest(`${PATH}/${id}`, new AbortController().signal, credential, { method: 'POST', body: { found } }) as { items: Item[] }).items) }
    catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) unauthorized.current()
      else if (failure instanceof ApiError && failure.status === 404) setItems(rows => rows.filter(row => row.id !== id))
      else setError(failure instanceof ApiError && failure.status === 409 && failure.detail ? failure.detail : 'Nie udało się zapisać odpowiedzi. Spróbuj ponownie.')
    } finally { epoch.current += 1; setBusy(false) }
  }
  if (!items.length) return null
  return <section className="panel" aria-labelledby="unresolved-title"><h2 className="panel-heading" id="unresolved-title"><CircleAlert aria-hidden="true" />Czy to przyjęcie się zapisało?</h2>
    <p className="panel-description">Połączenie z AutoLogiką urwało się przy zapisie. Sprawdź, czy jest tam zlecenie z tej godziny. Do tego czasu JARVIS nie przyjmie następnego auta, żeby nie zapisać go dwa razy.</p>
    {items.map(item => { const time = new Date(item.sent_at).toLocaleString('pl-PL', { dateStyle: 'short', timeStyle: 'short' }); return <div key={item.id} role="group" aria-label={`Przyjęcie z ${time}`}>
      <p><strong>Wysłane {time}</strong></p>
      {item.wait_seconds > 0 ? <p className="panel-description">Zapis może jeszcze dotrzeć. Sprawdź za {Math.ceil(item.wait_seconds / 60)} min.</p> : <>
        <button type="button" className="button secondary" disabled={busy} onClick={() => void settle(item.id, true)}>Zlecenie jest w AutoLogice</button>{' '}
        <button type="button" className="button secondary" disabled={busy} onClick={() => void settle(item.id, false)}>Nie ma go, przyjmę jeszcze raz</button>
      </>}
    </div> })}
    {error && <p className="form-error" role="alert">{error}</p>}
  </section>
}
