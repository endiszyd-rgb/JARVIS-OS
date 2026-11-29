import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { LiveRules } from './LiveRules'

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
afterEach(() => vi.unstubAllGlobals())

it('shows learned rules, adds and forgets them and toggles silent actions', async () => {
  let rules = [{ id: 'r1', text: 'Mów do mnie po imieniu: Endi.', source: 'voice', created: 1 }]
  let silent = ['brama']
  const calls: [string, string, unknown][] = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, options: RequestInit = {}) => {
    const url = String(input), method = options.method ?? 'GET', body = options.body ? JSON.parse(String(options.body)) : null
    calls.push([method, url, body])
    if (url === '/api/v1/voice/rules' && method === 'POST') { rules = [...rules, { id: 'r2', text: body.text, source: 'panel', created: 2 }]; return json({ created: true }, 201) }
    if (url === '/api/v1/voice/rules/r1' && method === 'DELETE') { rules = rules.filter(r => r.id !== 'r1'); return json({ deleted: 'r1' }) }
    if (url === '/api/v1/voice/silent') { silent = body.tools; return json({ silent }) }
    return json({ rules, silent, silentable: ['brama', 'dodaj_zadanie', 'zakoncz_zadanie', 'zapamietaj'] })
  }))
  const user = userEvent.setup()
  render(<LiveRules credential="k" onUnauthorized={vi.fn()} />)
  expect(await screen.findByText('Mów do mnie po imieniu: Endi.')).toBeInTheDocument()
  expect(screen.getByText(/z rozmowy/)).toBeInTheDocument()
  expect(screen.getByLabelText('Brama — tylko dźwięk zamiast „brama ruszona”')).toBeChecked()
  await user.type(screen.getByLabelText('Nowa zasada'), 'Odpowiadaj krótko')
  await user.click(screen.getByRole('button', { name: 'Dodaj zasadę' }))
  expect(await screen.findByText('Odpowiadaj krótko')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Zapomnij: Mów do mnie po imieniu: Endi.' }))
  await waitFor(() => expect(screen.queryByText('Mów do mnie po imieniu: Endi.')).not.toBeInTheDocument())
  await user.click(screen.getByLabelText('Dodawanie zadań'))
  await waitFor(() => expect(calls.find(c => c[1] === '/api/v1/voice/silent')?.[2]).toEqual({ tools: ['brama', 'dodaj_zadanie'] }))
  await user.click(screen.getByLabelText('Brama — tylko dźwięk zamiast „brama ruszona”'))
  await waitFor(() => expect(calls.filter(c => c[1] === '/api/v1/voice/silent').at(-1)?.[2]).toEqual({ tools: ['dodaj_zadanie'] }))
})
