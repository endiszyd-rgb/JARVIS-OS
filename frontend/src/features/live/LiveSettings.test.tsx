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
