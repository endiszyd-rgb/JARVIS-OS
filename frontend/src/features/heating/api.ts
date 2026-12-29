import { apiRequest } from '../../api'

export interface BurnerState {
  state: number; state_name: string; running: boolean; armed: boolean; fault: string
  room: number | null; target: number | null; setpoint: number | null; ramp_left: number | null; set_by: string
  bowl: number | null; chamber: number | null; water: number | null; oil: number | null
  power: number | null; fan: number | null; flow: number | null; flame: number | null; flame_on: boolean; air_ok: boolean; stb_ok: boolean
}
export interface HeatingEvent { id: string; ts: number; kind: string; message: string; source: string; acknowledged: number }
export interface ScheduleEntry { id: string; days: string[]; time: string; on: boolean; target: number; ramp: number | null }
export interface HeatingOverview {
  configured: boolean; name: string; online: boolean; last_seen: number | null; error: string; state: BurnerState | null
  alarms: HeatingEvent[]; summary: string; events: HeatingEvent[]; limits: { min: number; max: number }
  next_schedule: { day: string; time: string; on: boolean; target: number | null } | null
  schedule: { enabled: boolean; entries: ScheduleEntry[] }
  timer: { until: number; after_target: number | null } | null; paused_until: number | null
}
export interface HistoryPoint { ts: number; room: number | null; setpoint: number | null; target: number | null; power: number | null; state: number }

export const readHeating = (credential: string, signal: AbortSignal, refresh = false) =>
  apiRequest('/api/v1/heating' + (refresh ? '?refresh=true' : ''), signal, credential) as Promise<HeatingOverview>
export const readHistory = (credential: string, signal: AbortSignal, hours = 24) =>
  apiRequest('/api/v1/heating/history?hours=' + hours, signal, credential) as Promise<{ points: HistoryPoint[] }>
export const sendHeat = (credential: string, signal: AbortSignal, body: { on: boolean; target?: number; ramp?: number; minutes?: number }) =>
  apiRequest('/api/v1/heating/heat', signal, credential, { method: 'POST', body, timeoutMs: 15000 }) as Promise<{ message: string }>
export const pauseSchedule = (credential: string, signal: AbortSignal, resumeOn: string | null) =>
  apiRequest('/api/v1/heating/pause', signal, credential, { method: 'PUT', body: { resume_on: resumeOn } }) as Promise<{ message: string }>
export const acknowledgeAlarms = (credential: string, signal: AbortSignal) =>
  apiRequest('/api/v1/heating/alarms/ack', signal, credential, { method: 'POST', body: {} })

export const DAYS: [string, string][] = [['pn', 'Pn'], ['wt', 'Wt'], ['sr', 'Śr'], ['cz', 'Cz'], ['pt', 'Pt'], ['so', 'So'], ['nd', 'Nd']]
export const degrees = (value: number | null | undefined, digits = 1) =>
  value === null || value === undefined ? '—' : value.toLocaleString('pl-PL', { minimumFractionDigits: digits, maximumFractionDigits: digits }) + ' °C'
