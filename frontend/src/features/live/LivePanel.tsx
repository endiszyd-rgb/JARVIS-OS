import { useEffect, useRef, useState } from 'react'
import { Ear, Mic, PhoneOff, Power, Send, Sparkles } from 'lucide-react'
import { apiRequest } from '../../api'
import { BrowserLiveAudio } from './liveAudio'
import type { LiveAudioEngine } from './liveAudio'
import './live.css'
import { TOOL_NAMES } from './toolNames'

type Phase = 'idle' | 'connecting' | 'standby' | 'live' | 'ended' | 'error'
export type ListenMode = 'button' | 'wake' | 'continuous'
interface Line { role: 'user' | 'jarvis'; text: string }
interface Tool { id: number; name: string; status: 'running' | 'ok' | 'error'; summary?: string | null; silent?: boolean }

const ERRORS: Record<string, string> = {
  not_configured: 'Rozmowa na żywo nie jest jeszcze skonfigurowana — wpisz klucz Google AI Studio w Ustawienia → Głos.',
  unauthorized: 'Brak dostępu do rozmowy na żywo (tylko właściciel; z zewnątrz — konto z 2FA).',
  busy: 'Trwają już dwie rozmowy na żywo. Zakończ jedną z nich.',
  origin: 'Połączenie odrzucone (inny adres strony).',
}
// errors after which the connection is over; others (e.g. one conversation failed) leave standby running
const FATAL = new Set(['not_configured', 'unauthorized', 'busy', 'origin', 'wake_unavailable'])
const SOCKET_MODE: Record<ListenMode, string> = { button: 'conversation', wake: 'standby', continuous: 'continuous' }

export function liveUrl(location: Location = window.location) {
  return (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/api/v1/voice/live'
}

/** Live voice conversation with JARVIS. Button mode: start/stop. Standby (wake): JARVIS waits for „Jarvis” on this
 *  computer, talks until a moment of silence and waits again. Continuous: the conversation stays open. */
export function LivePanel({ credential, engineFactory = () => new BrowserLiveAudio(), socketFactory = (url: string) => new WebSocket(url), onEnded, mode: forcedMode }:
  { credential: string; engineFactory?: () => LiveAudioEngine; socketFactory?: (url: string) => WebSocket; onEnded?: (callId: string | null) => void; mode?: ListenMode }) {
  const [phase, setPhase] = useState<Phase>('idle')
  const [mode, setMode] = useState<ListenMode>(forcedMode ?? 'button')
  const [followUp, setFollowUp] = useState(40)
  const [lines, setLines] = useState<Line[]>([])
  const [tools, setTools] = useState<Tool[]>([])
  const [error, setError] = useState<string | null>(null)
  const [latency, setLatency] = useState<number | null>(null)
  const [mic, setMic] = useState(0)
  const [talking, setTalking] = useState(false)
  const [info, setInfo] = useState<string>('')
  const [heard, setHeard] = useState<string>('')
  const [typed, setTyped] = useState('')
  const socket = useRef<WebSocket | null>(null)
  const engine = useRef<LiveAudioEngine | null>(null)
  const micOn = useRef<Promise<void> | null>(null)
  const toolId = useRef(0)
  const reported = useRef(true)
  const reportEnd = (callId: string | null) => { if (!reported.current) { reported.current = true; onEnded?.(callId) } }
  const listEnd = useRef<HTMLDivElement | null>(null)

  useEffect(() => () => { void stop() }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { listEnd.current?.scrollIntoView?.({ block: 'end' }) }, [lines])
  useEffect(() => {
    if (forcedMode) return
    const controller = new AbortController()
    apiRequest('/api/v1/config/live-voice', controller.signal, credential).then(value => {
      const config = (value as { config?: { listen_mode?: ListenMode; follow_up_seconds?: number } }).config
      if (config?.listen_mode) setMode(config.listen_mode)
      if (config?.follow_up_seconds) setFollowUp(config.follow_up_seconds)
    }).catch(() => { /* button mode */ })
    return () => controller.abort()
  }, [credential, forcedMode])
  useEffect(() => {
    if (phase !== 'live') return
    const timer = window.setInterval(() => setTalking(Boolean(engine.current?.speaking())), 150)
    return () => window.clearInterval(timer)
  }, [phase])

  function add(role: Line['role'], text: string, fresh = false) {
    setLines(current => {
      const last = current.at(-1)
      if (!fresh && last && last.role === role) return [...current.slice(0, -1), { role, text: (last.text + text).slice(-4000) }]
      return [...current, { role, text }].slice(-200)
    })
  }

  async function start() {
    setError(null); setLines([]); setTools([]); setLatency(null); setInfo(''); setHeard(''); setPhase('connecting')
    const audio = engineFactory()
    engine.current = audio
    micOn.current = null
    const socketMode = SOCKET_MODE[mode]
    let ws: WebSocket
    try { ws = socketFactory(liveUrl()) } catch { setPhase('error'); setError('Nie można połączyć się z JARVIS-em.'); return }
    ws.binaryType = 'arraybuffer'
    socket.current = ws
    reported.current = false
    let breakTurn = true
    const microphone = () => {
      micOn.current ??= audio.start(pcm => { if (ws.readyState === WebSocket.OPEN) ws.send(pcm) }, setMic)
      return micOn.current.catch(() => { setError('Brak dostępu do mikrofonu — zezwól w przeglądarce i spróbuj ponownie.'); void stop('error'); throw new Error('mic') })
    }
    ws.onopen = () => ws.send(JSON.stringify({ type: 'auth', token: credential, mode: socketMode }))
    ws.onmessage = event => {
      if (event.data instanceof ArrayBuffer) { engine.current?.play(event.data); return }
      let data: Record<string, unknown>
      try { data = JSON.parse(String(event.data)) } catch { return }
      switch (data.type) {
        case 'standby':
          if (typeof data.follow_up_seconds === 'number') setFollowUp(data.follow_up_seconds)
          microphone().then(() => { if (socket.current === ws) { setPhase('standby'); setTalking(false) } }).catch(() => undefined)
          break
        case 'wake':
          engine.current?.chime?.('wake')
          setHeard(typeof data.heard === 'string' ? data.heard : ''); setPhase('connecting'); breakTurn = true
          reported.current = false
          break
        case 'ready':
          setInfo(`${String(data.model)} · głos ${String(data.voice)}`)
          microphone().then(() => { if (socket.current === ws) setPhase('live') }).catch(() => undefined)
          break
        case 'transcript':
          add(data.role === 'user' ? 'user' : 'jarvis', String(data.text ?? ''), breakTurn || data.final === true); breakTurn = false
          break
        case 'turn_complete': breakTurn = true; break
        case 'interrupted': engine.current?.flush(); breakTurn = true; break
        case 'latency': setLatency(Number(data.ms)); break
        case 'tool': {
          const name = String(data.name ?? '')
          if (data.status === 'running') setTools(current => [...current, { id: ++toolId.current, name, status: 'running' as const }].slice(-12))
          else {
            if (data.silent === true) engine.current?.chime?.('done')
            setTools(current => { const index = current.map(t => t.name === name && t.status === 'running').lastIndexOf(true); if (index < 0) return current
              const next = [...current]; next[index] = { ...next[index], status: data.status === 'ok' ? 'ok' : 'error', summary: typeof data.summary === 'string' ? data.summary : null, silent: data.silent === true }; return next })
          }
          break
        }
        case 'error':
          setError(ERRORS[String(data.code)] ?? String(data.message ?? 'Błąd rozmowy.'))
          if (socketMode === 'conversation' ? Boolean(data.code) : FATAL.has(String(data.code))) void stop('error')
          break
        case 'resumed': break  // Gemini renewed its connection; the conversation goes on
        case 'ended':
          reportEnd(typeof data.call_id === 'string' ? data.call_id : null)
          if (socketMode === 'conversation' || data.reason === 'stop' || data.reason === 'limit') void stop(data.reason === 'limit' ? 'error' : 'ended')
          else { engine.current?.flush(); breakTurn = true }
          break
      }
    }
    ws.onclose = () => { if (socket.current === ws) void stop(socketMode === 'conversation' ? 'ended' : 'idle') }
    ws.onerror = () => setError(current => current ?? 'Połączenie z JARVIS-em zostało przerwane.')
  }

  async function stop(next: Phase = 'ended') {
    const ws = socket.current, audio = engine.current
    socket.current = null; engine.current = null; micOn.current = null
    if (ws) reportEnd(null)  // ended here: the server saves the call note a moment later
    if (ws && ws.readyState === WebSocket.OPEN) { try { ws.send(JSON.stringify({ type: 'stop' })) } catch { /* ignore */ } ws.close() }
    await audio?.stop()
    setMic(0); setTalking(false)
    setPhase(current => (current === 'idle' && !ws ? current : current === 'error' && next !== 'error' ? current : next))
  }

  function send(message: Record<string, unknown>) {
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify(message))
  }

  function sendTyped() {
    const text = typed.trim()
    if (!text || socket.current?.readyState !== WebSocket.OPEN) return
    send({ type: 'text', text }); setTyped('')
  }

  function orb() {
    if (mode === 'wake') {
      if (phase === 'standby') send({ type: 'wake' })
      else if (phase === 'live') send({ type: 'hangup' })
      else if (!socket.current) void start()
      return
    }
    if (phase === 'live' || phase === 'connecting') void stop(); else void start()
  }

  const live = phase === 'live', standby = phase === 'standby', open = socket.current !== null && phase !== 'ended' && phase !== 'error'
  const label = mode === 'wake'
    ? (standby ? 'Mów teraz (bez słowa „Jarvis”)' : live ? 'Zakończ tę rozmowę i czuwaj dalej' : 'Włącz czuwanie')
    : mode === 'continuous' ? (open ? 'Wyłącz ciągłe słuchanie' : 'Włącz ciągłe słuchanie') : live ? 'Zakończ rozmowę' : 'Rozpocznij rozmowę'
  const status = phase === 'connecting' ? (heard ? `Usłyszałem: „${heard}”` : 'Łączę…')
    : standby ? 'Czuwam — powiedz „Jarvis”'
    : live ? (talking ? 'JARVIS mówi — możesz przerwać' : mode === 'wake' ? `Słucham… (po ${followUp} s ciszy wracam do czuwania)` : 'Słucham…')
    : phase === 'ended' ? 'Rozmowa zakończona.'
    : mode === 'wake' ? 'Kliknij, aby JARVIS czuwał i reagował na „Jarvis”' : mode === 'continuous' ? 'Kliknij — JARVIS będzie słuchał bez przerwy' : 'Kliknij, aby porozmawiać'
  return <section className="panel live-panel" aria-labelledby="live-title">
    <h2 className="panel-heading" id="live-title"><Sparkles aria-hidden="true" />Rozmowa z JARVIS-em</h2>
    <p className="panel-description">{mode === 'wake'
      ? 'Czuwanie: JARVIS słucha na tym komputerze i budzi się na „Jarvis” — nic nie idzie do internetu, dopóki go nie zawołasz. Po chwili ciszy wraca do czuwania.'
      : 'Mów normalnie, możesz przerwać mu w pół zdania. JARVIS sam sprawdza bramę, zlecenia, części i internet, pamięta poprzednie rozmowy i zapisuje zadania.'}</p>
    <div className="live-stage">
      <button type="button" className={'live-orb' + (live ? ' is-live' : '') + (standby ? ' is-standby' : '') + (talking ? ' is-talking' : '')} style={{ ['--mic' as string]: String(mic) }}
        disabled={phase === 'connecting'} onClick={orb} aria-label={label}>
        {live && mode !== 'wake' ? <PhoneOff aria-hidden="true" /> : standby ? <Ear aria-hidden="true" /> : <Mic aria-hidden="true" />}
      </button>
      <p className="live-status" role="status">{status}</p>
      {(info || latency !== null) && <p className="live-meta">{info}{latency !== null ? ` · odpowiedź po ${(latency / 1000).toFixed(1)} s` : ''}</p>}
      {mode !== 'button' && open && <button type="button" className="button subtle live-off" onClick={() => { void stop('idle') }}>
        <Power aria-hidden="true" />{mode === 'wake' ? 'Wyłącz czuwanie' : 'Wyłącz słuchanie'}</button>}
    </div>
    {tools.length > 0 && <ul className="live-tools" aria-label="Działania JARVIS-a">{tools.map(tool => <li key={tool.id} className={'is-' + tool.status}>
      {TOOL_NAMES[tool.name] ?? tool.name}{tool.status === 'running' ? ' …' : tool.status === 'ok' ? ' ✓' : ' ✗'}{tool.silent ? ' (po cichu)' : ''}{tool.summary ? ` — ${tool.summary}` : ''}</li>)}</ul>}
    {lines.length > 0 && <div className="live-transcript" aria-live="polite">{lines.map((line, index) => <p key={index} className={'live-line is-' + line.role}>
      <span>{line.role === 'user' ? 'Ty' : 'JARVIS'}</span>{line.text}</p>)}<div ref={listEnd} /></div>}
    {(live || standby) && <div className="live-type"><input aria-label="Napisz do JARVIS-a" value={typed} maxLength={2000} placeholder="…albo napisz" onChange={event => setTyped(event.target.value)}
      onKeyDown={event => { if (event.key === 'Enter') sendTyped() }} /><button type="button" className="button subtle" aria-label="Wyślij" onClick={sendTyped}><Send aria-hidden="true" /></button></div>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </section>
}
