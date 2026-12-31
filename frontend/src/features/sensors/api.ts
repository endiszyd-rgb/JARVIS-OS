import { apiRequest } from '../../api'

export type Kind = 'temperature' | 'humidity' | 'opening' | 'motion' | 'alarm' | 'number'
export interface Reading { id: string; name: string; kind: Kind; state: 'ok' | 'old' | 'offline' | 'none' | 'error'; value: number | boolean | null; text: string }
export interface Snapshot { enabled: boolean; connected: boolean; problem: string | null; sensors: Reading[] }
export interface Alert { enabled: boolean; low: number | null; high: number | null; minutes: number; from_time: string; to_time: string; lost: boolean }
export interface Sensor {
  id: string; name: string; kind: Kind; topic: string; field: string; unit: string; on_value: string; off_value: string; availability_topic: string; max_age_minutes: number; alert: Alert; closing: boolean
}
export interface Config { enabled: boolean; host: string; port: number; username: string; password: string; password_set?: boolean; sensors: Sensor[] }
export interface Stored { config: Config; revision: number }

export const KINDS: [Kind, string][] = [['temperature', 'Temperatura'], ['humidity', 'Wilgotność'], ['opening', 'Drzwi albo okno'], ['motion', 'Ruch'], ['alarm', 'Alarm (zalanie, dym, usterka)'], ['number', 'Inna liczba']]
export const ON_OFF: Partial<Record<Kind, [string, string]>> = { opening: ['otwarte', 'zamknięte'], motion: ['ruch', 'brak ruchu'], alarm: ['alarm', 'bez alarmu'] }
export const readSensors = (credential: string, signal: AbortSignal) => apiRequest('/api/v1/devices/sensors', signal, credential) as Promise<Snapshot>
export const readSettings = (credential: string, signal: AbortSignal) => apiRequest('/api/v1/config/sensors', signal, credential) as Promise<Stored>
export const saveSettings = (credential: string, value: Stored) =>
  apiRequest('/api/v1/config/sensors', new AbortController().signal, credential, { method: 'PUT', body: value }) as Promise<Stored>
export const findSensors = (credential: string) =>
  apiRequest('/api/v1/sensors/discover', new AbortController().signal, credential, { method: 'POST', timeoutMs: 30000 }) as Promise<{ sensors: Sensor[]; skipped: number }>
