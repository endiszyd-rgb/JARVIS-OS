import { useCallback, useEffect, useRef, useState } from 'react'
import { Lightbulb, Monitor, Plug, Power, RefreshCw } from 'lucide-react'
import { ApiError } from '../../api'
import { listSwitches, readSwitch, setSwitch } from './api'
import type { Kind, SwitchInfo } from './api'
import './switches.css'

const ICONS: Record<Kind, typeof Power> = { light: Lightbulb, plug: Plug, computer: Monitor, other: Power }
type State = { on: boolean | null; note?: string; busy?: boolean }

/** Lights, sockets and computers added by the owner. Shows only states the devices answered; hidden when there are none. */
export function SwitchesTile({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [devices, setDevices] = useState<SwitchInfo[]>([])
  const [states, setStates] = useState<Record<string, State>>({})
  const [asking, setAsking] = useState<{ device: SwitchInfo; on: boolean } | null>(null)
  const unauthorized = useRef(onUnauthorized)
  unauthorized.current = onUnauthorized
  // A command makes every reading started before it (or during it) out of date.
  const commands = useRef<Record<string, { count: number; running: number }>>({})
  const order = (id: string) => commands.current[id] ??= { count: 0, running: 0 }
  const put = (id: string, state: State) => setStates(all => ({ ...all, [id]: state }))
  const failed = (failure: unknown) => {
    if (failure instanceof ApiError && failure.status === 401) unauthorized.current()
    return failure instanceof ApiError ? failure.detail ?? failure.message : 'Nie udało się wysłać polecenia.'
  }
  const refresh = useCallback((signal: AbortSignal) => listSwitches(credential, signal).then(list => {
    if (signal.aborted) return
    setDevices(list)
    list.forEach(device => {
      const { count } = order(device.id)
      const current = () => !signal.aborted && order(device.id).count === count && !order(device.id).running
      readSwitch(credential, signal, device.id).then(on => { if (current()) put(device.id, { on }) })
        .catch(failure => { if (current()) put(device.id, { on: null, note: failed(failure) }) })
    })
  }).catch(failure => { if (!signal.aborted) failed(failure) }), [credential])
  useEffect(() => { const controller = new AbortController(); void refresh(controller.signal); return () => controller.abort() }, [refresh])

  async function act(device: SwitchInfo, on: boolean, confirmed = false) {
    if ((on ? device.ask_on : device.ask_off) && !confirmed) { setAsking({ device, on }); return }
    const mine = order(device.id)
    mine.count++; mine.running++
    setAsking(null); put(device.id, { on: states[device.id]?.on ?? null, busy: true })
    try { const result = await setSwitch(credential, device.id, on, confirmed); put(device.id, { on: result.on, note: result.on === on ? undefined : result.message }) }
    catch (failure) { put(device.id, { on: null, note: failed(failure) }) }
    finally { mine.count++; mine.running-- }
  }

  if (!devices.length) return null
  return <section className="panel switches-tile" aria-labelledby="switches-title">
    <div className="switches-head"><h2 className="panel-heading" id="switches-title"><Power aria-hidden="true" />Urządzenia</h2>
      <button type="button" className="icon-button" aria-label="Odczytaj stan urządzeń" onClick={() => { void refresh(new AbortController().signal) }}><RefreshCw aria-hidden="true" /></button></div>
    <ul className="switches-list">{devices.map(device => {
      const Icon = ICONS[device.kind], state = states[device.id]
      return <li key={device.id} className={state?.on ? 'is-on' : ''}>
        <Icon aria-hidden="true" />
        <div className="switches-name"><strong>{device.name}</strong><span role="status">{state?.busy ? 'Wysyłam…' : state?.note ?? (state === undefined ? 'Odczyt stanu…' : state.on === null ? 'Stan nieznany' : state.on ? 'Włączone' : 'Wyłączone')}</span></div>
        <div className="switches-buttons" role="group" aria-label={device.name}>
          <button type="button" className="button secondary" aria-pressed={state?.on === true} disabled={state?.busy} onClick={() => { void act(device, true) }}>Włącz</button>
          <button type="button" className="button secondary" aria-pressed={state?.on === false} disabled={state?.busy} onClick={() => { void act(device, false) }}>Wyłącz</button></div>
        {asking?.device.id === device.id && <div className="switches-ask" role="alertdialog" aria-label="Potwierdzenie"><p>{asking.on ? 'Włączyć' : 'Wyłączyć'}: {device.name}?</p>
          <button type="button" className="button primary" onClick={() => { void act(device, asking.on, true) }}>{asking.on ? 'Tak, włącz' : 'Tak, wyłącz'}</button>
          <button type="button" className="button subtle" onClick={() => setAsking(null)}>Anuluj</button></div>}
      </li>
    })}</ul>
  </section>
}
