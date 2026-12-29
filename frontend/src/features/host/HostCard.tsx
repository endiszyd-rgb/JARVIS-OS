import { useEffect, useRef, useState } from 'react'
import { HardDrive } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'

interface Offcard { devices: { id: string; name: string; size: number }[]; chosen: string | null; connected: boolean; working: boolean; last_copy: number | null; error: string | null }
interface Host {
  disk_free: number; disk_total: number; celsius: number | null; low_voltage_now: boolean | null; low_voltage_since_start: boolean | null
  clock_trusted: boolean; last_backup: number | null; problems: string[]; offcard: Offcard | null
}
const gigabytes = (bytes: number) => (bytes / 1024 ** 3).toLocaleString('pl-PL', { maximumFractionDigits: 1 }) + ' GB'

/** State of the computer JARVIS runs on (usually a Raspberry Pi). Shows only what that computer can measure. */
export function HostCard({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [host, setHost] = useState<Host | null>(null)
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [refused, setRefused] = useState('')
  const unauthorized = useRef(onUnauthorized)
  unauthorized.current = onUnauthorized
  useEffect(() => {
    const controller = new AbortController()
    apiRequest('/api/v1/system/host', controller.signal, credential).then(value => { if (!controller.signal.aborted) setHost(value as Host) })
      .catch(failure => { if (controller.signal.aborted) return; if (failure instanceof ApiError && failure.status === 401) unauthorized.current(); else setFailed(true) })
    return () => controller.abort()
  }, [credential])
  const working = host?.offcard?.working ?? false
  useEffect(() => {  // the copy runs in the background: ask until it is done
    if (!working) return
    const controller = new AbortController()
    const timer = window.setInterval(() => {
      apiRequest('/api/v1/system/host', controller.signal, credential).then(value => { if (!controller.signal.aborted) setHost(value as Host) }).catch(() => undefined)
    }, 3000)
    return () => { controller.abort(); window.clearInterval(timer) }
  }, [working, credential])
  const choose = async (id: string | null) => {
    setBusy(true); setRefused('')
    try { setHost(await apiRequest('/api/v1/system/offcard', new AbortController().signal, credential, { method: 'PUT', body: { id } }) as Host) }
    catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) unauthorized.current()
      else setRefused(failure instanceof ApiError && failure.status === 409 ? 'Tego pendrive’a już nie widać. Podłącz go jeszcze raz.' : 'Nie udało się zapisać wyboru.')
    } finally { setBusy(false) }
  }
  const usb = host?.offcard
  const row = (label: string, value: string) => <div className="detail-row"><dt className="detail-label">{label}</dt><dd className="detail-value">{value}</dd></div>
  return <section className="panel" aria-labelledby="host-title"><h2 className="panel-heading" id="host-title"><HardDrive aria-hidden="true" />Komputer JARVIS-a</h2>
    <p className="panel-description">Raspberry Pi albo komputer, na którym działa JARVIS.</p>
    {failed && <p className="form-error" role="alert">Nie udało się odczytać stanu komputera.</p>}
    {host && <>
      {host.problems.length > 0 && <ul className="app-error" role="alert" aria-label="Wymaga uwagi">{host.problems.map(problem => <li key={problem}>{problem}</li>)}</ul>}
      <dl className="detail-list">
        {row('Wolne miejsce', gigabytes(host.disk_free) + ' z ' + gigabytes(host.disk_total))}
        {host.celsius !== null && row('Temperatura procesora', host.celsius.toLocaleString('pl-PL') + ' °C')}
        {host.low_voltage_now !== null && row('Zasilanie', host.low_voltage_now ? 'Za niskie napięcie' : host.low_voltage_since_start ? 'Teraz dobre, wcześniej za niskie' : 'Dobre')}
        {row('Zegar', host.clock_trusted ? 'Ustawiony' : 'Czeka na czas z sieci')}
        {row('Nocna kopia bazy', host.last_backup === null ? 'Brak nocnych kopii' : new Date(host.last_backup * 1000).toLocaleString('pl-PL'))}
        {usb?.chosen && row('Kopia na pendrivie', usb.working ? 'Zapisuję kopię…' : (usb.last_copy === null ? 'Jeszcze nie zapisana' : new Date(usb.last_copy * 1000).toLocaleString('pl-PL')) + (usb.connected ? '' : ' (pendrive odłączony)'))}
      </dl>
      {usb && <>
        {!usb.chosen && <p className="panel-description">{usb.devices.length ? 'Wybierz pendrive na kopie. JARVIS będzie na nim co noc zapisywał bazę, a po wymianie karty instalator odtworzy z niego wszystko. Pliki, które już na nim są, zostaną.' : 'Kopie są tylko na karcie pamięci. Podłącz pendrive do Raspberry i odśwież tę stronę, żeby zapisywać je też na nim.'}</p>}
        {usb.devices.filter(device => device.id !== usb.chosen).map(device => <button key={device.id} type="button" className="button secondary" disabled={busy} onClick={() => void choose(device.id)}>Zapisuj kopie na: {device.name}, {gigabytes(device.size)}</button>)}
        {!usb.chosen && usb.devices.length > 0 && <p className="panel-description">Kopia zawiera dane i klucze JARVIS-a bez szyfrowania. Trzymaj ten pendrive tak jak klucze do warsztatu.</p>}
        {usb.chosen && <button type="button" className="button secondary" disabled={busy} onClick={() => void choose(null)}>Nie zapisuj już na pendrivie</button>}
        {refused && <p className="form-error" role="alert">{refused}</p>}
      </>}</>}
  </section>
}
