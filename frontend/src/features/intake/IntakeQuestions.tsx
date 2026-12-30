import { useEffect, useRef, useState } from 'react'
import { ClipboardCheck } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'

interface Item { id: string; text: string }
interface Answer { saved: boolean | null; order_number: number | null; message: string | null; items: Item[] }
const PATH = '/api/v1/intake/questions'

/** What JARVIS has just read and only this button may save. Hidden when nothing waits. */
export function IntakeQuestions({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [items, setItems] = useState<Item[]>([])
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const unauthorized = useRef(onUnauthorized)
  unauthorized.current = onUnauthorized
  const epoch = useRef(0)  // an answer read before the click must not bring the question back
  useEffect(() => {
    const controller = new AbortController()
    const read = () => {
      const mine = epoch.current
      apiRequest(PATH, controller.signal, credential).then(value => { if (!controller.signal.aborted && epoch.current === mine) setItems((value as { items: Item[] }).items ?? []) })
        .catch(failure => { if (!controller.signal.aborted && failure instanceof ApiError && failure.status === 401) unauthorized.current() })
    }
    read()
    const timer = window.setInterval(read, 3000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [credential])
  const answer = async (id: string, save: boolean) => {
    epoch.current += 1; setBusy(true); setMessage('')
    try {
      const result = await apiRequest(`${PATH}/${id}`, new AbortController().signal, credential, { method: 'POST', body: { save }, timeoutMs: 40000 }) as Answer
      setItems(result.items)
      setMessage(result.saved ? `Zapisano w AutoLogice. Zlecenie nr ${String(result.order_number)}.` : result.message ?? (save ? 'Nie zapisano.' : 'Odrzucono, nic nie zapisano.'))
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) unauthorized.current()
      else setMessage(failure instanceof ApiError && failure.status === 404 && failure.detail ? failure.detail : 'Nie wiadomo, czy się zapisało. Sprawdź w AutoLogice, zanim przyjmiesz to auto drugi raz.')
    } finally { epoch.current += 1; setBusy(false) }
  }
  if (!items.length && !message) return null
  return <section className="panel" aria-labelledby="intake-question-title"><h2 className="panel-heading" id="intake-question-title"><ClipboardCheck aria-hidden="true" />Przyjęcie auta do potwierdzenia</h2>
    {items.map(item => <div key={item.id} role="group" aria-label="Dane przyjęcia"><p><strong>{item.text}</strong></p>
      <div className="camera-actions"><button type="button" className="button primary" disabled={busy} onClick={() => void answer(item.id, true)}>Zapisz w AutoLogice</button>{' '}
      <button type="button" className="button secondary" disabled={busy} onClick={() => void answer(item.id, false)}>Nie zapisuj</button></div></div>)}
    {message && <p role="status">{message}</p>}
  </section>
}
