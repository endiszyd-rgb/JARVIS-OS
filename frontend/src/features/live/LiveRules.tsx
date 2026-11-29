import { useCallback, useEffect, useState } from 'react'
import { GraduationCap, Plus, Trash2 } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'

interface Rule { id: string; text: string; source: string; created: number }
const SILENT_LABELS: Record<string, string> = {
  brama: 'Brama — tylko dźwięk zamiast „brama ruszona”', dodaj_zadanie: 'Dodawanie zadań', zakoncz_zadanie: 'Odhaczanie zadań', zapamietaj: 'Zapamiętywanie',
}

/** What JARVIS learned during conversations („od teraz…”) and which actions it does silently. Everything can be undone here. */
export function LiveRules({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [rules, setRules] = useState<Rule[] | null>(null)
  const [silent, setSilent] = useState<string[]>([])
  const [options, setOptions] = useState<string[]>([])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fail = useCallback((failure: unknown) => {
    if (failure instanceof ApiError && failure.status === 401) { onUnauthorized(); return }
    setError(failure instanceof ApiError ? (failure.status === 409 || failure.status === 422) && failure.detail ? failure.detail : failure.message : 'Nie udało się. Spróbuj ponownie.')
  }, [onUnauthorized])
  const load = useCallback(async (signal: AbortSignal) => {
    const value = await apiRequest('/api/v1/voice/rules', signal, credential) as { rules?: Rule[]; silent?: string[]; silentable?: string[] }
    if (!Array.isArray(value?.rules)) throw new ApiError(null, 'response')
    setRules(value.rules); setSilent(value.silent ?? []); setOptions(value.silentable ?? [])
  }, [credential])
  useEffect(() => { const controller = new AbortController(); load(controller.signal).catch(fail); return () => controller.abort() }, [load, fail])
  async function act(run: () => Promise<unknown>) {
    setBusy(true); setError(null)
    try { await run(); await load(new AbortController().signal) } catch (failure) { fail(failure) } finally { setBusy(false) }
  }
  const signal = () => new AbortController().signal
  if (!rules) return error ? <p className="form-error" role="alert">{error}</p> : null
  return <div className="settings-block web-answer live-rules">
    <h2 className="panel-heading"><GraduationCap aria-hidden="true" />Czego JARVIS się nauczył</h2>
    <p className="panel-description">Powiedz w rozmowie „od teraz…”, „zawsze…” albo „rób bramę po cichu” — JARVIS zapisze to tutaj i będzie stosował w kolejnych rozmowach. Zasady nie wyłączają potwierdzeń bramy ani zabezpieczeń.</p>
    {rules.length === 0 ? <p className="workshop-caption">Na razie niczego się nie nauczył.</p>
      : <ul className="task-list">{rules.map(rule => <li key={rule.id} className="rule-item">
        <span className="task-text">{rule.text}<small> · {rule.source === 'voice' ? 'z rozmowy' : 'z panelu'}</small></span>
        <button type="button" className="button subtle" disabled={busy} aria-label={'Zapomnij: ' + rule.text}
          onClick={() => { void act(() => apiRequest('/api/v1/voice/rules/' + rule.id, signal(), credential, { method: 'DELETE' })) }}><Trash2 aria-hidden="true" /></button>
      </li>)}</ul>}
    <form className="task-add rule-add" onSubmit={event => { event.preventDefault(); if (text.trim().length >= 4) void act(async () => {
      await apiRequest('/api/v1/voice/rules', signal(), credential, { method: 'POST', body: { text: text.trim() } }); setText('') }) }}>
      <input aria-label="Nowa zasada" value={text} maxLength={300} placeholder="np. Mów do mnie po imieniu" disabled={busy} onChange={event => setText(event.target.value)} />
      <button type="submit" className="button subtle" disabled={busy || text.trim().length < 4} aria-label="Dodaj zasadę"><Plus aria-hidden="true" /></button>
    </form>
    <fieldset className="settings-fieldset">
      <legend>Po cichu (bez odpowiedzi głosem, tylko krótki dźwięk)</legend>
      {options.map(tool => <label key={tool} className="voice-check"><input type="checkbox" checked={silent.includes(tool)} disabled={busy}
        onChange={event => { const tools = event.target.checked ? [...silent, tool] : silent.filter(item => item !== tool)
          void act(() => apiRequest('/api/v1/voice/silent', signal(), credential, { method: 'PUT', body: { tools } })) }} />{SILENT_LABELS[tool] ?? tool}</label>)}
      <p className="workshop-caption">Błąd albo prośba o potwierdzenie bramy są zawsze mówione.</p>
    </fieldset>
    {error && <p className="form-error" role="alert">{error}</p>}
  </div>
}
