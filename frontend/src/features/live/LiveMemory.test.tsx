import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { CallHistory, TasksPanel } from './LiveMemory'
import { LivePanel } from './LivePanel'
import type { LiveAudioEngine } from './liveAudio'

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers() })

it('lists, adds, completes and deletes owner tasks', async () => {
  let tasks = [{ id: 't1', text: 'Zamówić olej 5W30', due: '2026-12-04', status: 'open', source: 'voice', call_id: 'c1', created: 1 }]
  const calls: [string, string, unknown][] = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, options: RequestInit = {}) => {
    const url = String(input), method = options.method ?? 'GET'
    calls.push([method, url, options.body ? JSON.parse(String(options.body)) : null])
    if (url === '/api/v1/tasks' && method === 'POST') { const body = JSON.parse(String(options.body)); tasks = [...tasks, { ...tasks[0], id: 't2', text: body.text, due: body.due, source: 'panel' }]; return json({ task: tasks[1], created: true }, 201) }
    if (url === '/api/v1/tasks/t1' && method === 'PATCH') { tasks = tasks.filter(t => t.id !== 't1'); return json({ task: {} }) }
    if (url === '/api/v1/tasks/t2' && method === 'DELETE') { tasks = tasks.filter(t => t.id !== 't2'); return json({ deleted: 't2' }) }
    if (url === '/api/v1/tasks') return json({ tasks })
    return json({ detail: 'unexpected' }, 404)
  }))
  const user = userEvent.setup()
  render(<TasksPanel credential="k" onUnauthorized={vi.fn()} />)
  expect(await screen.findByText('Zamówić olej 5W30')).toBeInTheDocument()
  expect(screen.getByText('04.12.2026')).toBeInTheDocument()
  expect(screen.getByText(/z rozmowy/)).toBeInTheDocument()
  await user.type(screen.getByLabelText('Nowe zadanie'), 'Wymienić żarówkę')
  await user.click(screen.getByRole('button', { name: 'Dodaj zadanie' }))
  expect(await screen.findByText('Wymienić żarówkę')).toBeInTheDocument()
  expect(calls.find(c => c[0] === 'POST')?.[2]).toEqual({ text: 'Wymienić żarówkę', due: '' })
  await user.click(screen.getByRole('button', { name: 'Zrobione: Zamówić olej 5W30' }))
  await waitFor(() => expect(screen.queryByText('Zamówić olej 5W30')).not.toBeInTheDocument())
  expect(calls.find(c => c[0] === 'PATCH')?.[2]).toEqual({ status: 'done' })
  await user.click(screen.getByRole('button', { name: 'Usuń: Wymienić żarówkę' }))
  expect(await screen.findByText('Brak otwartych zadań.')).toBeInTheDocument()
})

it('shows call notes, the transcript and turns a suggested task into a real one', async () => {
  const call = { id: 'c1', caller: 'endi', started: 1764350000, seconds: 185, summary: 'Rozmowa o Jeepie Cherokee, który dymi na zimno.',
    notes: { pojazdy: ['Jeep Cherokee 2.8 CRD'], usterki: ['niebieski dym na zimno'], ustalenia: [], zadania: ['Sprawdzić wtryskiwacze'] },
    summary_source: 'model', summary_error: '', tools: [{ name: 'znajdz_zlecenie', ok: true }], transcript_kept: true }
  const auto = { ...call, id: 'c2', summary: 'Krótka rozmowa. Działania: czas.', notes: {}, summary_source: 'auto', summary_error: 'Wyczerpany limit Google — spróbuj później' }
  const posted: unknown[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, options: RequestInit = {}) => {
    const url = String(input), method = options.method ?? 'GET'
    if (url === '/api/v1/voice/calls') return json({ calls: [call, auto], total: 2 })
    if (url === '/api/v1/voice/calls/c1') return json({ ...call, transcript: [['user', 'Sprawdź Jeepa pana Nowaka'], ['jarvis', 'Znalazłem zlecenie.']] })
    if (url === '/api/v1/tasks' && method === 'POST') { posted.push(JSON.parse(String(options.body))); return json({ task: {}, created: true }, 201) }
    return json({ detail: 'unexpected' }, 404)
  }))
  const changed = vi.fn()
  const user = userEvent.setup()
  render(<CallHistory credential="k" onUnauthorized={vi.fn()} onTasksChanged={changed} />)
  expect(await screen.findByText('Rozmowa o Jeepie Cherokee, który dymi na zimno.')).toBeInTheDocument()
  expect(screen.getByText('Jeep Cherokee 2.8 CRD')).toBeInTheDocument()
  expect(screen.getByText('niebieski dym na zimno')).toBeInTheDocument()
  expect(screen.getByText(/Notatka automatyczna — Wyczerpany limit Google/)).toBeInTheDocument()
  expect(screen.getAllByText(/3 min/)).toHaveLength(2)
  await user.click(screen.getByRole('button', { name: /Rozmowa o Jeepie/ }))
  const item = screen.getByRole('button', { name: /Rozmowa o Jeepie/ }).closest('li')!
  expect(await within(item).findByText('Sprawdź Jeepa pana Nowaka')).toBeInTheDocument()
  expect(within(item).getByText('Działania: Szukam zlecenia')).toBeInTheDocument()
  await user.click(within(item).getByRole('button', { name: /Sprawdzić wtryskiwacze/ }))
  await waitFor(() => expect(posted).toEqual([{ text: 'Sprawdzić wtryskiwacze', due: '' }]))
  expect(changed).toHaveBeenCalled()
  expect(within(item).getByRole('button', { name: /Sprawdzić wtryskiwacze ✓/ })).toBeDisabled()
})

it('polls while the summary is being written', async () => {
  let reads = 0
  const base = { id: 'c1', caller: 'endi', started: 1764350000, seconds: 20, notes: {}, summary_error: '', tools: [], transcript_kept: true }
  vi.stubGlobal('fetch', vi.fn(async () => {
    reads++
    return json({ calls: [reads < 2 ? { ...base, summary: 'Krótka rozmowa.', summary_source: 'pending' } : { ...base, summary: 'Pytanie o godzinę.', summary_source: 'model' }], total: 1 })
  }))
  vi.useFakeTimers({ shouldAdvanceTime: true })
  render(<CallHistory credential="k" onUnauthorized={vi.fn()} />)
  expect(await screen.findByText('Przygotowuję notatkę…')).toBeInTheDocument()
  await act(async () => { await vi.advanceTimersByTimeAsync(2100) })
  expect(await screen.findByText('Pytanie o godzinę.')).toBeInTheDocument()
})

it('reports the saved call when the live conversation ends', async () => {
  class Socket { static OPEN = 1; readyState = 1; binaryType = ''; onopen: (() => void) | null = null; onmessage: ((e: { data: unknown }) => void) | null = null
    onclose: (() => void) | null = null; onerror: (() => void) | null = null; send() {} close() { this.readyState = 3 } }
  vi.stubGlobal('WebSocket', Socket)
  const socket = new Socket()
  const ended = vi.fn()
  const engine = { async start() {}, play() {}, flush() {}, speaking: () => false, async stop() {} }
  const user = userEvent.setup()
  render(<LivePanel credential="k" onEnded={ended} engineFactory={() => engine as unknown as LiveAudioEngine} socketFactory={() => socket as unknown as WebSocket} />)
  await user.click(screen.getByRole('button', { name: 'Rozpocznij rozmowę' }))
  act(() => { socket.onmessage?.({ data: JSON.stringify({ type: 'tool', name: 'dodaj_zadanie', status: 'running' }) }) })
  expect(screen.getByText('Nowe zadanie …')).toBeInTheDocument()
  act(() => { socket.onmessage?.({ data: JSON.stringify({ type: 'resumed' }) }); socket.onmessage?.({ data: JSON.stringify({ type: 'ended', seconds: 40, call_id: 'c9' }) }) })
  expect(ended).toHaveBeenCalledWith('c9')
  expect(await screen.findByText('Rozmowa zakończona.')).toBeInTheDocument()
})
