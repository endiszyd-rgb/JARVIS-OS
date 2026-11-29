import { useCallback, useEffect, useRef, useState } from 'react'
import { Check, ClipboardList, History, Plus, RotateCcw, Trash2 } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'
import { TOOL_NAMES } from './toolNames'

export interface Task { id: string; text: string; due: string; status: 'open' | 'done'; source: string; call_id: string | null; created: number }
interface Notes { pojazdy?: string[]; usterki?: string[]; ustalenia?: string[]; zadania?: string[] }
export interface Call {
  id: string; caller: string; started: number; seconds: number; summary: string; notes: Notes; summary_source: 'pending' | 'model' | 'auto'
  summary_error: string; tools: { name: string; ok: boolean }[]; transcript_kept: boolean; transcript?: [string, string][]
}

const object = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)
const when = (seconds: number) => new Date(seconds * 1000).toLocaleString('pl-PL', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
const length = (seconds: number) => seconds < 60 ? `${seconds} s` : `${Math.round(seconds / 60)} min`
const NOTE_LABELS: [keyof Notes, string][] = [['pojazdy', 'Auta'], ['usterki', 'Usterki'], ['ustalenia', 'Ustalenia']]

function useFail(onUnauthorized: () => void, setError: (text: string) => void) {
  return useCallback((failure: unknown) => {
    if (failure instanceof DOMException && failure.name === 'AbortError') return
    if (failure instanceof ApiError && failure.status === 401) { onUnauthorized(); return }
    setError(failure instanceof ApiError ? (failure.status === 422 || failure.status === 409) && failure.detail ? failure.detail : failure.message : 'Nie udało się. Spróbuj ponownie.')
  }, [onUnauthorized, setError])
}

/** Owner to-do list: JARVIS adds to it during a conversation ("zapisz, żebym…"), the owner ticks items off here. */
export function TasksPanel({ credential, onUnauthorized, refreshKey = 0 }: { credential: string; onUnauthorized: () => void; refreshKey?: number }) {
  const [tasks, setTasks] = useState<Task[] | null>(null)
  const [text, setText] = useState('')
  const [due, setDue] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fail = useFail(onUnauthorized, setError)
  const load = useCallback(async (signal: AbortSignal) => {
    const value = await apiRequest('/api/v1/tasks', signal, credential)
    if (!object(value) || !Array.isArray(value.tasks)) throw new ApiError(null, 'response')
    setTasks(value.tasks as Task[])
  }, [credential])
  useEffect(() => {
    const controller = new AbortController()
    load(controller.signal).catch(fail)
    return () => controller.abort()
  }, [load, fail, refreshKey])
  async function act(run: () => Promise<unknown>) {
    setBusy(true); setError(null)
    try { await run(); await load(new AbortController().signal) } catch (failure) { fail(failure) } finally { setBusy(false) }
  }
  const signal = () => new AbortController().signal
  const add = () => act(async () => {
    await apiRequest('/api/v1/tasks', signal(), credential, { method: 'POST', body: { text: text.trim(), due } })
    setText(''); setDue('')
  })
  return <section className="panel live-memory" aria-labelledby="tasks-title">
    <h2 className="panel-heading" id="tasks-title"><ClipboardList aria-hidden="true" />Zadania</h2>
    <p className="panel-description">Powiedz JARVIS-owi „zapisz, żebym…” albo dopisz tutaj. Zrobione odhacz — głosem („zadanie z olejem zrobione”) albo przyciskiem.</p>
    {tasks && tasks.length === 0 && <p className="workshop-caption">Brak otwartych zadań.</p>}
    {tasks && tasks.length > 0 && <ul className="task-list">{tasks.map(task => <li key={task.id}>
      <button type="button" className="button subtle" disabled={busy} aria-label={'Zrobione: ' + task.text}
        onClick={() => { void act(() => apiRequest('/api/v1/tasks/' + task.id, signal(), credential, { method: 'PATCH', body: { status: 'done' } })) }}><Check aria-hidden="true" /></button>
      <span className="task-text">{task.text}{task.source === 'voice' && <small> · z rozmowy</small>}</span>
      {task.due && <span className="task-due">{task.due.split('-').reverse().join('.')}</span>}
      <button type="button" className="button subtle" disabled={busy} aria-label={'Usuń: ' + task.text}
        onClick={() => { void act(() => apiRequest('/api/v1/tasks/' + task.id, signal(), credential, { method: 'DELETE' })) }}><Trash2 aria-hidden="true" /></button>
    </li>)}</ul>}
    <form className="task-add" onSubmit={event => { event.preventDefault(); if (text.trim().length >= 2) void add() }}>
      <input aria-label="Nowe zadanie" value={text} maxLength={300} placeholder="Nowe zadanie…" disabled={busy} onChange={event => setText(event.target.value)} />
      <input aria-label="Termin" type="date" value={due} disabled={busy} onChange={event => setDue(event.target.value)} />
      <button type="submit" className="button subtle" disabled={busy || text.trim().length < 2} aria-label="Dodaj zadanie"><Plus aria-hidden="true" /></button>
    </form>
    {error && <p className="form-error" role="alert">{error}</p>}
  </section>
}

/** Notes of past live conversations: summary, cars, faults, agreements, suggested tasks, transcript. */
export function CallHistory({ credential, onUnauthorized, refreshKey = 0, onTasksChanged }:
  { credential: string; onUnauthorized: () => void; refreshKey?: number; onTasksChanged?: () => void }) {
  const [calls, setCalls] = useState<Call[] | null>(null)
  const [open, setOpen] = useState<Call | null>(null)
  const [busy, setBusy] = useState(false)
  const [added, setAdded] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const newest = useRef<string | null | undefined>(undefined)
  const fail = useFail(onUnauthorized, setError)
  const load = useCallback(async (signal: AbortSignal) => {
    const value = await apiRequest('/api/v1/voice/calls', signal, credential)
    if (!object(value) || !Array.isArray(value.calls)) throw new ApiError(null, 'response')
    setCalls(value.calls as Call[])
    return value.calls as Call[]
  }, [credential])
  useEffect(() => {
    const controller = new AbortController()
    let timer = 0, tries = 0
    const before = newest.current
    const tick = () => load(controller.signal).then(list => {
      const top = list[0]?.id ?? null
      // after a conversation the record appears a moment later and its summary a few seconds after that
      const waitingForNew = refreshKey > 0 && before !== undefined && top === before && tries < 4
      newest.current = top
      if ((waitingForNew || list.some(call => call.summary_source === 'pending')) && tries++ < 15) timer = window.setTimeout(() => { void tick() }, waitingForNew ? 1000 : 2000)
    }).catch(fail)
    void tick()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [load, fail, refreshKey])
  async function show(call: Call) {
    if (open?.id === call.id) { setOpen(null); return }
    setError(null)
    try { setOpen(await apiRequest('/api/v1/voice/calls/' + call.id, new AbortController().signal, credential) as Call) } catch (failure) { fail(failure) }
  }
  async function act(run: () => Promise<unknown>) {
    setBusy(true); setError(null)
    try { await run(); await load(new AbortController().signal) } catch (failure) { fail(failure) } finally { setBusy(false) }
  }
  const signal = () => new AbortController().signal
  return <section className="panel live-memory" aria-labelledby="calls-title">
    <h2 className="panel-heading" id="calls-title"><History aria-hidden="true" />Historia rozmów</h2>
    <p className="panel-description">Po każdej rozmowie JARVIS zapisuje notatkę: o czym była, jakie auta i usterki padły, co ustaliliście. Pamięta je w następnych rozmowach.</p>
    {calls && calls.length === 0 && <p className="workshop-caption">Jeszcze nie było rozmów na żywo.</p>}
    {calls && calls.length > 0 && <ul className="call-list">{calls.map(call => {
      const current = open?.id === call.id ? open : call
      return <li key={call.id} className={'call-item' + (open?.id === call.id ? ' is-open' : '')}>
        <button type="button" className="call-head" aria-expanded={open?.id === call.id} onClick={() => { void show(call) }}>
          <span className="call-when">{when(call.started)} · {length(call.seconds)}</span>
          <span className="call-summary">{call.summary_source === 'pending' ? 'Przygotowuję notatkę…' : call.summary}</span>
        </button>
        {call.summary_source === 'auto' && call.summary_error && <p className="workshop-caption">Notatka automatyczna — {call.summary_error}</p>}
        {NOTE_LABELS.some(([key]) => call.notes[key]?.length) && <dl className="call-notes">{NOTE_LABELS.filter(([key]) => call.notes[key]?.length).map(([key, label]) =>
          <div key={key}><dt>{label}</dt><dd>{call.notes[key]!.join(' · ')}</dd></div>)}</dl>}
        {Boolean(call.notes.zadania?.length) && <div className="call-suggested"><span>Do zrobienia (propozycje):</span>{call.notes.zadania!.map(task =>
          <button key={task} type="button" className="button subtle" disabled={busy || added.includes(call.id + task)}
            onClick={() => { void act(async () => { await apiRequest('/api/v1/tasks', signal(), credential, { method: 'POST', body: { text: task, due: '' } }); setAdded(list => [...list, call.id + task]); onTasksChanged?.() }) }}>
            <Plus aria-hidden="true" />{task}{added.includes(call.id + task) ? ' ✓' : ''}</button>)}</div>}
        {open?.id === call.id && <div className="call-detail">
          {current.tools.length > 0 && <p className="live-meta">Działania: {current.tools.map(tool => (TOOL_NAMES[tool.name] ?? tool.name) + (tool.ok ? '' : ' ✗')).join(', ')}</p>}
          {current.transcript && current.transcript.length > 0
            ? <div className="live-transcript">{current.transcript.map(([role, text], index) => <p key={index} className={'live-line is-' + (role === 'user' ? 'user' : 'jarvis')}>
              <span>{role === 'user' ? 'Ty' : 'JARVIS'}</span>{text}</p>)}</div>
            : <p className="workshop-caption">Transkrypcja nie została zapisana (wyłączona w ustawieniach).</p>}
          <div className="gate-actions">
            {current.transcript && current.transcript.length > 0 && <button type="button" className="button subtle" disabled={busy}
              onClick={() => { void act(async () => setOpen(await apiRequest('/api/v1/voice/calls/' + call.id + '/summarize', signal(), credential, { method: 'POST', timeoutMs: 90000 }) as Call)) }}>
              <RotateCcw aria-hidden="true" />Podsumuj ponownie</button>}
            <button type="button" className="button subtle" disabled={busy}
              onClick={() => { void act(async () => { await apiRequest('/api/v1/voice/calls/' + call.id, signal(), credential, { method: 'DELETE' }); setOpen(null) }) }}>
              <Trash2 aria-hidden="true" />Usuń rozmowę</button>
          </div>
        </div>}
      </li>
    })}</ul>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </section>
}
