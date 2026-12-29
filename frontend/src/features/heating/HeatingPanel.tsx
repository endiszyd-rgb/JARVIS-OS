import { useCallback, useEffect, useRef, useState } from 'react'
import { BellOff, Check, CircleAlert, Flame, Minus, Plus, Power, RefreshCw, Settings2, Thermometer } from 'lucide-react'
import { ApiError } from '../../api'
import { acknowledgeAlarms, degrees, readHeating, pauseSchedule, readHistory, sendHeat } from './api'
import type { HeatingOverview, HistoryPoint } from './api'
import './heating.css'

interface Props { credential: string; onUnauthorized: () => void; owner?: boolean }
const message = (error: unknown) => error instanceof ApiError ? (error.detail && (error.status === 502 || error.status === 503 || error.status === 422) ? error.detail : error.message) : 'Nie udało się wykonać żądania.'
const RAMPS: [string, string][] = [['', 'jak w palniku'], ['0', 'od razu'], ['30', '30 min'], ['60', '1 h'], ['120', '2 h']]
const DURATIONS: [string, string][] = [['', 'bez końca'], ['30', '30 min'], ['60', '1 h'], ['120', '2 h'], ['180', '3 h'], ['240', '4 h'], ['480', '8 h']]
const dayText = (ts: number) => new Date(ts * 1000).toLocaleDateString('pl-PL', { weekday: 'long', day: 'numeric', month: 'long' })
const isoDay = (offset: number) => { const day = new Date(); day.setDate(day.getDate() + offset); return new Intl.DateTimeFormat('sv-SE').format(day) }
const time = (ts: number) => new Date(ts * 1000).toLocaleString('pl-PL', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })

export function HeatingPanel(props: Props) { return <HeatingWorkspace key={props.credential} {...props} /> }

function HeatingWorkspace({ credential, onUnauthorized, owner = true }: Props) {
  const [data, setData] = useState<HeatingOverview | null>(null)
  const [points, setPoints] = useState<HistoryPoint[]>([])
  const [target, setTarget] = useState<number | null>(null)
  const [ramp, setRamp] = useState('')
  const [minutes, setMinutes] = useState('')
  const [resumeOn, setResumeOn] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const unauthorized = useRef(onUnauthorized)
  unauthorized.current = onUnauthorized

  const fail = (failure: unknown) => {
    if (failure instanceof ApiError && failure.status === 401) { unauthorized.current(); return }
    setError(message(failure))
  }
  const load = useCallback(async (signal: AbortSignal, refresh = false) => {
    try {
      const [next, history] = await Promise.all([readHeating(credential, signal, refresh), readHistory(credential, signal, 24)])
      if (signal.aborted) return
      setData(next); setPoints(history.points); setError(null)
      setTarget(current => current ?? next.state?.target ?? 18)
    } catch (failure) { if (!signal.aborted) fail(failure) }
  }, [credential])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal, true)
    const timer = window.setInterval(() => { void load(controller.signal) }, 10000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [load])

  async function heat(on: boolean) {
    setBusy(true); setError(null); setNotice(null)
    const controller = new AbortController()
    try {
      const body = on ? { on, target: target ?? 18, ...(ramp !== '' ? { ramp: Number(ramp) } : {}), ...(minutes !== '' ? { minutes: Number(minutes) } : {}) } : { on }
      const result = await sendHeat(credential, controller.signal, body)
      setNotice(result.message)
      await load(controller.signal, true)
    } catch (failure) { fail(failure) } finally { setBusy(false) }
  }
  async function pause(value: string | null) {
    setBusy(true); setError(null); setNotice(null)
    const controller = new AbortController()
    try { setNotice((await pauseSchedule(credential, controller.signal, value)).message); setResumeOn(''); await load(controller.signal) }
    catch (failure) { fail(failure) } finally { setBusy(false) }
  }
  async function hideAlarms() {
    try { await acknowledgeAlarms(credential, new AbortController().signal); await load(new AbortController().signal) } catch (failure) { fail(failure) }
  }

  if (!data) return error ? <div className="app-error" role="alert"><CircleAlert aria-hidden="true" /><span>{error}</span></div> : <p className="workshop-caption">Wczytuję…</p>
  if (!data.configured) return <section className="panel heating-empty"><h2 className="panel-heading"><Flame aria-hidden="true" />Ogrzewanie</h2>
    <p className="panel-description">Palnik nie jest jeszcze podłączony do JARVIS-a.{owner ? ' Wpisz adres sterownika i token w Ustawienia → Ogrzewanie.' : ' Poproś właściciela o podłączenie go w ustawieniach.'}</p>
    {owner && <a className="button secondary" href="#/settings/heating"><Settings2 aria-hidden="true" />Ustawienia ogrzewania</a>}</section>

  const state = data.state
  const limits = data.limits
  const step = (delta: number) => setTarget(value => Math.min(limits.max, Math.max(limits.min, Math.round(((value ?? 18) + delta) * 2) / 2)))
  const tone = !data.online ? 'is-offline' : state?.fault ? 'is-fault' : state?.running ? 'is-running' : 'is-idle'
  return <div className="heating-feature">
    {data.alarms.length > 0 && <div className="heating-alarm" role="alert"><CircleAlert aria-hidden="true" />
      <div>{data.alarms.map(alarm => <p key={alarm.id}><strong>{alarm.message}</strong> <span>{time(alarm.ts)}</span></p>)}
        {state?.fault && <p className="heating-alarm-hint">Awarię kasuje się na panelu palnika (palnik.local), po ostygnięciu misy. JARVIS tego nie robi zdalnie.</p>}</div>
      <button type="button" className="button subtle" onClick={() => { void hideAlarms() }}><BellOff aria-hidden="true" />Ukryj</button></div>}
    {error && <div className="app-error" role="alert"><CircleAlert aria-hidden="true" /><span>{error}</span></div>}
    {notice && <p className="gate-notice" role="status"><Check aria-hidden="true" />{notice}</p>}

    <section className="panel" aria-labelledby="heating-title" aria-busy={busy}>
      <div className="gate-head">
        <div><h2 className="panel-heading" id="heating-title"><Flame aria-hidden="true" />{data.name}</h2>
          <p className="panel-description">{data.summary}</p></div>
        <button type="button" className="button subtle" disabled={busy} onClick={() => { void load(new AbortController().signal, true) }}><RefreshCw aria-hidden="true" />Odśwież</button>
      </div>
      <div className={'heating-readout ' + tone} role="status" aria-live="polite">
        <div className="heating-room"><Thermometer aria-hidden="true" /><div><p className="gate-readout-label">W WARSZTACIE</p>
          <p className="heating-big">{degrees(state?.room)}</p>
          <p className="gate-readout-meta">{data.online ? (state?.state_name ?? '—') : 'brak kontaktu' + (data.last_seen ? ' od ' + time(data.last_seen) : '')}
            {state?.target !== null && state?.target !== undefined && (state.armed || state.running) ? ' · zadana ' + degrees(state.target) : ''}
            {state?.ramp_left ? ' · dojście jeszcze ' + Math.round(state.ramp_left) + ' min' : ''}</p></div></div>
        {state && <dl className="heating-values">
          <div><dt>Moc</dt><dd>{state.power === null ? '—' : Math.round(state.power) + '%'}</dd></div>
          <div><dt>Misa</dt><dd>{degrees(state.bowl, 0)}</dd></div>
          <div><dt>Komora</dt><dd>{degrees(state.chamber, 0)}</dd></div>
          <div><dt>Olej</dt><dd>{degrees(state.oil, 0)}</dd></div>
        </dl>}
      </div>
      {state && <p className="heating-flags">{([['Płomień', state.flame_on], ['Nadmuch', state.air_ok], ['STB', state.stb_ok]] as [string, boolean][]).map(([label, on]) =>
        <span key={label} className={'heating-flag' + (on ? ' on' : label === 'STB' ? ' bad' : '')}>{label}</span>)}</p>}

      <div className="heating-controls">
        <div className="heating-stepper" role="group" aria-label="Zadana temperatura">
          <button type="button" className="icon-button" aria-label="Mniej o pół stopnia" disabled={busy} onClick={() => step(-0.5)}><Minus aria-hidden="true" /></button>
          <output aria-live="polite">{degrees(target)}</output>
          <button type="button" className="icon-button" aria-label="Więcej o pół stopnia" disabled={busy} onClick={() => step(0.5)}><Plus aria-hidden="true" /></button>
        </div>
        <label className="heating-ramp">Dojście
          <select value={ramp} disabled={busy} onChange={event => setRamp(event.target.value)}>{RAMPS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <label className="heating-ramp">Jak długo
          <select value={minutes} disabled={busy} onChange={event => setMinutes(event.target.value)}>{DURATIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <div className="gate-actions">
          <button type="button" className="button primary" disabled={busy || !data.online} onClick={() => { void heat(true) }}><Flame aria-hidden="true" />Grzej do {degrees(target)}</button>
          <button type="button" className="button secondary" disabled={busy || !data.online} onClick={() => { void heat(false) }}><Power aria-hidden="true" />Wyłącz ogrzewanie</button>
        </div>
      </div>
      {data.timer && <p className="gate-caption"><strong>Grzanie na czas do {time(data.timer.until)}</strong>, potem {data.timer.after_target === null ? 'wyłączenie' : 'z powrotem ' + degrees(data.timer.after_target)}.</p>}
      {data.next_schedule && <p className="gate-caption">Harmonogram: {data.next_schedule.day} {data.next_schedule.time} — {data.next_schedule.on ? 'grzanie do ' + degrees(data.next_schedule.target) : 'wyłączenie'}.</p>}
      {data.next_schedule && <p className="gate-caption">Harmonogram: {data.next_schedule.day} {data.next_schedule.time} — {data.next_schedule.on ? 'grzanie do ' + degrees(data.next_schedule.target) : 'wyłączenie'}.</p>}
      {data.schedule.enabled && (data.paused_until
        ? <p className="gate-caption"><strong>Harmonogram nie grzeje do: {dayText(data.paused_until)}.</strong> Wyłączanie działa. {owner && <button type="button" className="button subtle" disabled={busy} onClick={() => { void pause(null) }}>Wznów teraz</button>}</p>
        : owner && <div className="heating-pause"><label className="heating-ramp">Wolne, grzej znów od
          <input type="date" value={resumeOn} min={isoDay(1)} max={isoDay(60)} disabled={busy} onChange={event => setResumeOn(event.target.value)} /></label>
          <button type="button" className="button subtle" disabled={busy || !resumeOn} onClick={() => { void pause(resumeOn) }}>Wstrzymaj harmonogram</button></div>)}
      <p className="gate-caption">Palnik pracuje sam według ostatniej nastawy także bez JARVIS-a. Bezpieczeństwo (płomień, temperatury, STB) pilnuje sterownik palnika.</p>
    </section>

    <section className="panel" aria-labelledby="heating-chart-title">
      <h2 className="panel-heading" id="heating-chart-title"><Thermometer aria-hidden="true" />Ostatnie 24 godziny</h2>
      <Chart points={points} />
    </section>

    <section className="panel" aria-labelledby="heating-events-title">
      <h2 className="panel-heading" id="heating-events-title"><Flame aria-hidden="true" />Zdarzenia</h2>
      {data.events.length === 0 ? <p className="workshop-caption">Brak zdarzeń.</p> : <ul className="gate-events heating-events">{data.events.slice(0, 15).map(event =>
        <li key={event.id} className={event.kind === 'awaria' || event.kind === 'brak_kontaktu' || event.kind === 'blad' ? 'is-error' : ''}>
          <span className="gate-event-time">{time(event.ts)}</span><strong>{event.message}</strong>
          <span className="workshop-caption">{event.source === 'voice' ? 'głos' : event.source.startsWith('panel') ? 'panel' : event.source || 'palnik'}</span></li>)}</ul>}
    </section>
  </div>
}

/** Room temperature (line) and setpoint (dashed) for the last 24 h; no chart library. */
export function Chart({ points }: { points: HistoryPoint[] }) {
  const usable = points.filter(p => p.room !== null)
  if (usable.length < 2) return <p className="workshop-caption">Wykres pojawi się po kilku minutach pracy z palnikiem.</p>
  const narrow = typeof window !== 'undefined' && window.innerWidth < 600
  const width = narrow ? 360 : 640, height = narrow ? 200 : 180, pad = 28
  const values = usable.flatMap(p => [p.room, p.setpoint].filter((v): v is number => v !== null))
  const low = Math.floor(Math.min(...values) - 1), high = Math.ceil(Math.max(...values) + 1)
  const first = usable[0].ts, last = usable[usable.length - 1].ts
  const x = (ts: number) => pad + (ts - first) / Math.max(1, last - first) * (width - 2 * pad)
  const y = (value: number) => height - pad - (value - low) / Math.max(1, high - low) * (height - 2 * pad)
  const line = (key: 'room' | 'setpoint') => usable.filter(p => p[key] !== null).map((p, i) => (i ? 'L' : 'M') + x(p.ts).toFixed(1) + ' ' + y(p[key] as number).toFixed(1)).join(' ')
  const hour = (ts: number) => new Date(ts * 1000).toLocaleTimeString('pl-PL', { hour: '2-digit', minute: '2-digit' })
  return <figure className="heating-chart">
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`Temperatura w warsztacie od ${hour(first)} do ${hour(last)}: od ${Math.min(...usable.map(p => p.room as number))} do ${Math.max(...usable.map(p => p.room as number))} °C`}>
      {[low, (low + high) / 2, high].map(v => <g key={v}><line x1={pad} x2={width - pad} y1={y(v)} y2={y(v)} className="grid" /><text x={2} y={y(v) + 4}>{v.toLocaleString('pl-PL', { maximumFractionDigits: 1 })}°</text></g>)}
      <path d={line('setpoint')} className="setpoint" />
      <path d={line('room')} className="room" />
      <text x={pad} y={height - 6}>{hour(first)}</text><text x={width - pad} y={height - 6} textAnchor="end">{hour(last)}</text>
    </svg>
    <figcaption><span className="key room" />w warsztacie <span className="key setpoint" />nastawa chwilowa (z dojściem)</figcaption>
  </figure>
}
