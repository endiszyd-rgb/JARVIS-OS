import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { LiveSettings } from './LiveSettings'

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
afterEach(() => vi.unstubAllGlobals())

it('saves the Google key, voice and notes without showing the key again', async () => {
  const saved: Record<string, unknown>[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, options: RequestInit = {}) => {
    if (String(input) !== '/api/v1/config/live-voice') return json({ detail: 'unexpected' }, 404)
    if (options.method === 'PUT') { const body = JSON.parse(String(options.body)); saved.push(body.config); return json({ config: { ...body.config, api_key: '••••••••', api_key_set: true }, revision: 1 }) }
    return json({ config: { enabled: false, provider: 'gemini', api_key: '', api_key_set: false, model: 'gemini-3.8-live', voice: 'Charon', max_minutes: 30, instructions: '' }, revision: 0, voices: [] })
  }))
  const user = userEvent.setup()
  render(<LiveSettings credential="token" onUnauthorized={vi.fn()} />)
  await user.click(await screen.findByLabelText('Włącz rozmowę na żywo'))
  await user.type(screen.getByLabelText('Klucz Google AI Studio'), 'AIzaSecretSecretSecretSecretSecret12345')
  await user.selectOptions(screen.getByLabelText('Głos'), 'Orus')
  await user.type(screen.getByLabelText('Twoje wskazówki dla JARVIS-a'), 'Mów do mnie Endi.')
  await user.click(screen.getByRole('button', { name: 'Zapisz' }))
  await waitFor(() => expect(saved).toHaveLength(1))
  expect(saved[0]).toEqual({ enabled: true, provider: 'gemini', api_key: 'AIzaSecretSecretSecretSecretSecret12345', model: 'gemini-3.8-live', voice: 'Orus', max_minutes: 30, instructions: 'Mów do mnie Endi.' })
  await waitFor(() => expect(screen.getByLabelText('Klucz Google AI Studio')).toHaveValue(''))
  expect(document.body.innerHTML).not.toContain('AIzaSecretSecret')
})

it('saves the conversation memory options', async () => {
  const saved: Record<string, unknown>[] = []
  vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, options: RequestInit = {}) => {
    if (options.method === 'PUT') { const body = JSON.parse(String(options.body)); saved.push(body.config); return json({ config: body.config, revision: 2 }) }
    return json({ config: { enabled: true, provider: 'gemini', api_key: '••••••••', api_key_set: true, model: 'gemini-3.8-live', voice: 'Charon', max_minutes: 30, instructions: '',
      remember_calls: true, keep_transcripts: true, retention_days: 90, summaries: true, summary_model: 'gemini-3.8-flash', context_calls: 5 }, revision: 1, voices: [] })
  }))
  const user = userEvent.setup()
  render(<LiveSettings credential="token" onUnauthorized={vi.fn()} />)
  await user.click(await screen.findByLabelText('Zachowuj pełną transkrypcję'))
  const retention = screen.getByLabelText('Przechowuj rozmowy (dni)')
  await user.clear(retention); await user.type(retention, '30')
  const context = screen.getByLabelText('Ile ostatnich rozmów pamięta')
  await user.clear(context); await user.type(context, '3')
  await user.click(screen.getByRole('button', { name: 'Zapisz' }))
  await waitFor(() => expect(saved).toHaveLength(1))
  expect(saved[0]).toMatchObject({ api_key: '••••••••', remember_calls: true, keep_transcripts: false, retention_days: 30, summaries: true, context_calls: 3, summary_model: 'gemini-3.8-flash' })
  await user.click(screen.getByLabelText('Zapisuj notatki z rozmów (Głos → Historia rozmów)'))
  expect(screen.getByLabelText('Twórz podsumowanie: auta, usterki, ustalenia, zadania')).toBeDisabled()
})

it('chooses standby, follow-up time and the daily limit, and warns when the wake models are missing', async () => {
  const saved: Record<string, unknown>[] = []
  vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, options: RequestInit = {}) => {
    if (options.method === 'PUT') { const body = JSON.parse(String(options.body)); saved.push(body.config); return json({ config: body.config, revision: 2 }) }
    return json({ config: { enabled: true, provider: 'gemini', api_key: '••••••••', api_key_set: true, model: 'gemini-3.8-live', voice: 'Charon', max_minutes: 30, instructions: '',
      listen_mode: 'button', follow_up_seconds: 40, daily_minutes: 120 }, revision: 1, voices: [], wake: { available: false, reason: 'Brak modeli słowa „Jarvis”.' }, used_today_minutes: 12.5 })
  }))
  const user = userEvent.setup()
  render(<LiveSettings credential="token" onUnauthorized={vi.fn()} />)
  expect(await screen.findByText('Dziś: 12.5 min rozmów z 120.')).toBeInTheDocument()
  expect(screen.getByLabelText('Powrót do czuwania po (s)')).toBeDisabled()
  await user.click(screen.getByLabelText(/Czuwanie — budzi się na „Jarvis”/))
  expect(screen.getByRole('alert')).toHaveTextContent('Brak modeli słowa „Jarvis”.')
  const follow = screen.getByLabelText('Powrót do czuwania po (s)')
  await user.clear(follow); await user.type(follow, '60')
  const daily = screen.getByLabelText('Dzienny limit rozmów (min)')
  await user.clear(daily); await user.type(daily, '90')
  await user.click(screen.getByRole('button', { name: 'Zapisz' }))
  await waitFor(() => expect(saved).toHaveLength(1))
  expect(saved[0]).toMatchObject({ listen_mode: 'wake', follow_up_seconds: 60, daily_minutes: 90, api_key: '••••••••' })
})
