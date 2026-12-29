import { apiRequest } from '../../api'

export type Kind = 'light' | 'plug' | 'computer' | 'other'
export interface SwitchInfo { id: string; name: string; kind: Kind; ask_on: boolean; ask_off: boolean }
export interface SwitchResult { on: boolean | null; sent: boolean; message: string }
export interface HttpSection { on_url: string; off_url: string; status_url: string; status_on_match: string; method: 'GET' | 'POST'; username: string; password: string; password_set?: boolean }
export interface TuyaSection { device_id: string; local_key: string; local_key_set?: boolean; address: string; version: string; dp: number }
export interface HomeSection { url: string; token: string; token_set?: boolean; entity_id: string }
export interface DeviceConfig {
  id: string; name: string; kind: Kind; enabled: boolean; ask_on: boolean; ask_off: boolean; driver: 'http' | 'tuya_local' | 'home_assistant'
  http: HttpSection | null; tuya_local: TuyaSection | null; home_assistant: HomeSection | null
}
export interface SwitchesConfig { config: { devices: DeviceConfig[] }; revision: number }

export const KINDS: [Kind, string][] = [['light', 'Światło'], ['plug', 'Gniazdko'], ['computer', 'Komputer'], ['other', 'Inne']]
export const listSwitches = async (credential: string, signal: AbortSignal) =>
  ((await apiRequest('/api/v1/devices/switches', signal, credential)) as { devices: SwitchInfo[] }).devices
export const readSwitch = async (credential: string, signal: AbortSignal, id: string) =>
  ((await apiRequest('/api/v1/devices/switches/' + id, signal, credential, { timeoutMs: 60000 })) as { on: boolean | null }).on
export const setSwitch = (credential: string, id: string, on: boolean, confirmed: boolean) =>
  apiRequest('/api/v1/devices/switches/' + id, new AbortController().signal, credential, { method: 'POST', body: { on, confirmed }, timeoutMs: 60000 }) as Promise<SwitchResult>
export const readSettings = (credential: string, signal: AbortSignal) => apiRequest('/api/v1/config/switches', signal, credential) as Promise<SwitchesConfig>
export const saveSettings = (credential: string, value: SwitchesConfig) =>
  apiRequest('/api/v1/config/switches', new AbortController().signal, credential, { method: 'PUT', body: value }) as Promise<SwitchesConfig>
