import { useEffect, useRef, useState } from 'react'
import { HardDrive } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'

interface Host {
  disk_free: number; disk_total: number; celsius: number | null; low_voltage_now: boolean | null; low_voltage_since_start: boolean | null
  clock_trusted: boolean; last_backup: number | null; problems: string[]
}
const gigabytes = (bytes: number) => (bytes / 1024 ** 3).toLocaleString('pl-PL', { maximumFractionDigits: 1 }) + ' GB'

/** State of the computer JARVIS runs on (usually a Raspberry Pi). Shows only what that computer can measure. */
export function HostCard({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [host, setHost] = useState<Host | null>(null)
  const [failed, setFailed] = useState(false)
  const unauthorized = useRef(onUnauthorized)
  unauthorized.current = onUnauthorized
  useEffect(() => {
    const controller = new AbortController()
    apiRequest('/api/v1/system/host', controller.signal, credential).then(value => { if (!controller.signal.aborted) setHost(value as Host) })
      .catch(failure => { if (controller.signal.aborted) return; if (failure instanceof ApiError && failure.status === 401) unauthorized.current(); else setFailed(true) })
    return () => controller.abort()
  }, [credential])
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
      </dl></>}
  </section>
}
