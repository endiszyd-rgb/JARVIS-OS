import { useEffect, useRef, useState } from 'react'
import { Activity, Bell, DoorOpen, Droplets, Gauge, Thermometer } from 'lucide-react'
import { ApiError } from '../../api'
import { readSensors } from './api'
import type { Kind, Snapshot } from './api'
import '../switches/switches.css'
import './sensors.css'

const ICONS: Record<Kind, typeof Gauge> = { temperature: Thermometer, humidity: Droplets, opening: DoorOpen, motion: Activity, alarm: Bell, number: Gauge }

/** Readings of the sensors the owner picked. Hidden when there are none. */
export function SensorsTile({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [seen, setSeen] = useState<Snapshot | null>(null)
  const [lost, setLost] = useState(false)
  const unauthorized = useRef(onUnauthorized)
  unauthorized.current = onUnauthorized
  useEffect(() => {
    const controller = new AbortController()
    let timer: number | undefined
    const read = async () => {
      try { const value = await readSensors(credential, controller.signal); if (!controller.signal.aborted) { setSeen(value); setLost(false) } }
      catch (failure) {
        if (controller.signal.aborted) return
        if (failure instanceof ApiError && failure.status === 401) { unauthorized.current(); return }
        setLost(true)
      }
      if (!controller.signal.aborted) timer = window.setTimeout(() => { void read() }, 10000)
    }
    void read()
    return () => { controller.abort(); window.clearTimeout(timer) }
  }, [credential])
  if (!seen?.sensors.length) return null
  return <section className="panel switches-tile" aria-labelledby="sensors-title">
    <h2 className="panel-heading" id="sensors-title"><Gauge aria-hidden="true" />Czujniki</h2>
    {(lost || seen.problem) && <p className="workshop-caption" role="status">{lost ? 'JARVIS nie odpowiada, odczyty mogą być nieaktualne.' : seen.problem}</p>}
    <ul className="switches-list">{seen.sensors.map(sensor => {
      const Icon = ICONS[sensor.kind], current = sensor.state === 'ok' && !lost
      return <li key={sensor.id} className={current && (sensor.kind === 'alarm' || sensor.kind === 'opening') && sensor.value === true ? 'is-on' : ''}>
        <Icon aria-hidden="true" /><div className="switches-name"><strong>{sensor.name}</strong></div>
        <span className={current ? 'sensor-value' : 'sensor-value is-old'}>{sensor.text}</span></li>
    })}</ul>
  </section>
}
