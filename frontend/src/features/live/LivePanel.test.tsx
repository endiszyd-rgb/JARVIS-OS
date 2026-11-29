import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { LivePanel, liveUrl } from './LivePanel'
import { downsample, fromPcm16, toPcm16 } from './liveAudio'
import type { LiveAudioEngine } from './liveAudio'

class FakeSocket {
  static OPEN = 1
  readyState = 0
  binaryType = ''
  sent: unknown[] = []
  onopen: (() => void) | null = null
  onmessage: ((event: { data: unknown }) => void) | null = null
  onclose: (() => void) | null = null
  onerror: (() => void) | null = null
  constructor(public url: string) {}
  send(data: unknown) { this.sent.push(typeof data === 'string' ? JSON.parse(data) : data) }
  close() { this.readyState = 3 }
  open() { this.readyState = 1; this.onopen?.() }
  event(data: unknown) { this.onmessage?.({ data: typeof data === 'object' && !(data instanceof ArrayBuffer) ? JSON.stringify(data) : data }) }
}

function fakeEngine() {
  const engine = { played: [] as ArrayBuffer[], flushed: 0, stopped: 0, chunk: null as ((pcm: ArrayBuffer) => void) | null,
    async start(onChunk: (pcm: ArrayBuffer) => void) { engine.chunk = onChunk },
    play(pcm: ArrayBuffer) { engine.played.push(pcm) }, flush() { engine.flushed++ }, speaking: () => false,
    async stop() { engine.stopped++ } }
  return engine
}

describe('LivePanel', () => {
  it('connects, authenticates, streams microphone audio and shows the conversation, tools and barge-in', async () => {
    vi.stubGlobal('WebSocket', FakeSocket)
    const sockets: FakeSocket[] = []
    const engine = fakeEngine()
    const user = userEvent.setup()
    render(<LivePanel credential="owner-session-token" engineFactory={() => engine as unknown as LiveAudioEngine} socketFactory={url => { const s = new FakeSocket(url); sockets.push(s); return s as unknown as WebSocket }} />)
    await user.click(screen.getByRole('button', { name: 'Rozpocznij rozmowę' }))
    const ws = sockets[0]
    expect(ws.url).toBe(liveUrl())
    act(() => ws.open())
    expect(ws.sent[0]).toEqual({ type: 'auth', token: 'owner-session-token', mode: 'conversation' })
    act(() => ws.event({ type: 'ready', model: 'gemini-3.8-live', voice: 'Charon' }))
    expect(await screen.findByText('Słucham…')).toBeInTheDocument()
    expect(screen.getByText(/gemini-3.8-live · głos Charon/)).toBeInTheDocument()
    act(() => engine.chunk?.(new ArrayBuffer(8)))
    expect(ws.sent.at(-1)).toBeInstanceOf(ArrayBuffer)
    act(() => {
      ws.event({ type: 'transcript', role: 'jarvis', text: 'Dobry ' }); ws.event({ type: 'transcript', role: 'jarvis', text: 'wieczór.' }); ws.event({ type: 'turn_complete' })
      ws.event({ type: 'transcript', role: 'user', text: 'stan bramy' })
      ws.event({ type: 'tool', name: 'brama', status: 'running' })
      ws.event(new ArrayBuffer(4))
      ws.event({ type: 'tool', name: 'brama', status: 'ok' })
      ws.event({ type: 'latency', ms: 820 })
      ws.event({ type: 'interrupted' })
    })
    expect(screen.getByText('Dobry wieczór.')).toBeInTheDocument()
    expect(screen.getByText('stan bramy')).toBeInTheDocument()
    expect(screen.getByText('Brama ✓')).toBeInTheDocument()
    expect(screen.getByText(/odpowiedź po 0.8 s/)).toBeInTheDocument()
    expect(engine.played).toHaveLength(1)
    expect(engine.flushed).toBe(1)
    await user.type(screen.getByLabelText('Napisz do JARVIS-a'), 'co mam jutro{Enter}')
    expect(ws.sent.at(-1)).toEqual({ type: 'text', text: 'co mam jutro' })
    await user.click(screen.getByRole('button', { name: 'Zakończ rozmowę' }))
    expect(ws.sent.at(-1)).toEqual({ type: 'stop' })
    await waitFor(() => expect(engine.stopped).toBe(1))
    expect(screen.getByText('Rozmowa zakończona.')).toBeInTheDocument()
    vi.unstubAllGlobals()
  })

  it('explains a missing configuration in Polish', async () => {
    vi.stubGlobal('WebSocket', FakeSocket)
    const sockets: FakeSocket[] = []
    const user = userEvent.setup()
    render(<LivePanel credential="t" engineFactory={() => fakeEngine() as unknown as LiveAudioEngine} socketFactory={url => { const s = new FakeSocket(url); sockets.push(s); return s as unknown as WebSocket }} />)
    await user.click(screen.getByRole('button', { name: 'Rozpocznij rozmowę' }))
    act(() => { sockets[0].open(); sockets[0].event({ type: 'error', code: 'not_configured', message: 'x' }) })
    expect(await screen.findByRole('alert')).toHaveTextContent('Ustawienia → Głos')
    expect(screen.getByRole('button', { name: 'Rozpocznij rozmowę' })).toBeInTheDocument()
    vi.unstubAllGlobals()
  })
})

describe('live audio helpers', () => {
  it('downsamples 48 kHz to 16 kHz by averaging and keeps the phase between blocks', () => {
    const state = { carry: 0 }
    const out = downsample(Float32Array.from([0, 0.3, 0.6, 0.9, 0.9, 0.9, 1]), 48000, state)
    expect(Array.from(out).map(v => Number(v.toFixed(2)))).toEqual([0.3, 0.9])
    expect(state.carry).toBeCloseTo(-1)
    expect(downsample(Float32Array.from([0.1, 0.2]), 16000)).toEqual(Float32Array.from([0.1, 0.2]))
  })

  it('converts to little-endian PCM16 and back', () => {
    const pcm = toPcm16(Float32Array.from([0, 1, -1, 0.5, 2]))
    expect(Array.from(new Int16Array(pcm))).toEqual([0, 32767, -32768, 16383, 32767])
    expect(Array.from(fromPcm16(pcm)).map(v => Number(v.toFixed(3)))).toEqual([0, 1, -1, 0.5, 1])
  })

  it('standby: waits for „Jarvis”, chimes, talks, goes back to standby and can be switched off', async () => {
    vi.stubGlobal('WebSocket', FakeSocket)
    const sockets: FakeSocket[] = []
    const chimes: string[] = []
    const engine = Object.assign(fakeEngine(), { chime: (kind: string) => { chimes.push(kind) } })
    const ended = vi.fn()
    const user = userEvent.setup()
    render(<LivePanel credential="k" mode="wake" onEnded={ended} engineFactory={() => engine as unknown as LiveAudioEngine}
      socketFactory={url => { const s = new FakeSocket(url); sockets.push(s); return s as unknown as WebSocket }} />)
    await user.click(screen.getByRole('button', { name: 'Włącz czuwanie' }))
    const ws = sockets[0]
    act(() => { ws.open() })
    expect(ws.sent[0]).toEqual({ type: 'auth', token: 'k', mode: 'standby' })
    act(() => { ws.event({ type: 'standby', follow_up_seconds: 30 }) })
    expect(await screen.findByText('Czuwam — powiedz „Jarvis”')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Mów teraz (bez słowa „Jarvis”)' }))
    expect(ws.sent.at(-1)).toEqual({ type: 'wake' })
    act(() => { ws.event({ type: 'wake', how: 'voice', heard: 'Jarvis, brama' }) })
    expect(chimes).toEqual(['wake'])
    expect(screen.getByText('Usłyszałem: „Jarvis, brama”')).toBeInTheDocument()
    act(() => { ws.event({ type: 'ready', model: 'gemini-3.8-live', voice: 'Charon', mode: 'standby' }) })
    expect(await screen.findByText('Słucham… (po 30 s ciszy wracam do czuwania)')).toBeInTheDocument()
    act(() => { ws.event({ type: 'tool', name: 'brama', status: 'running' }); ws.event({ type: 'tool', name: 'brama', status: 'ok', silent: true }) })
    expect(chimes).toEqual(['wake', 'done'])
    expect(screen.getByText('Brama ✓ (po cichu)')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Zakończ tę rozmowę i czuwaj dalej' }))
    expect(ws.sent.at(-1)).toEqual({ type: 'hangup' })
    act(() => { ws.event({ type: 'ended', reason: 'idle', call_id: 'c1', seconds: 12 }); ws.event({ type: 'standby', follow_up_seconds: 30 }) })
    expect(ended).toHaveBeenCalledWith('c1')
    expect(await screen.findByText('Czuwam — powiedz „Jarvis”')).toBeInTheDocument()
    expect(engine.stopped).toBe(0)
    act(() => { ws.event({ type: 'wake', how: 'voice', heard: 'Jarvis' }); ws.event({ type: 'ended', reason: 'idle', call_id: 'c2', seconds: 3 }) })
    expect(ended).toHaveBeenLastCalledWith('c2')
    await user.click(screen.getByRole('button', { name: 'Wyłącz czuwanie' }))
    expect(ws.sent.at(-1)).toEqual({ type: 'stop' })
    expect(engine.stopped).toBe(1)
    expect(await screen.findByText('Kliknij, aby JARVIS czuwał i reagował na „Jarvis”')).toBeInTheDocument()
  })

  it('standby without the wake models explains why and stops', async () => {
    vi.stubGlobal('WebSocket', FakeSocket)
    const sockets: FakeSocket[] = []
    const engine = fakeEngine()
    const user = userEvent.setup()
    render(<LivePanel credential="k" mode="wake" engineFactory={() => engine as unknown as LiveAudioEngine}
      socketFactory={url => { const s = new FakeSocket(url); sockets.push(s); return s as unknown as WebSocket }} />)
    await user.click(screen.getByRole('button', { name: 'Włącz czuwanie' }))
    act(() => { sockets[0].open(); sockets[0].event({ type: 'error', code: 'wake_unavailable', message: 'Brak modeli słowa „Jarvis” — są w instalatorze 0.22.0 lub nowszym.' }) })
    expect(await screen.findByRole('alert')).toHaveTextContent('Brak modeli słowa „Jarvis”')
    await waitFor(() => expect(engine.stopped).toBe(1))
  })

  it('reads the listening mode from the settings', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ config: { listen_mode: 'continuous', follow_up_seconds: 40 }, revision: 1 }), { status: 200, headers: { 'Content-Type': 'application/json' } })))
    render(<LivePanel credential="k" />)
    expect(await screen.findByRole('button', { name: 'Włącz ciągłe słuchanie' })).toBeInTheDocument()
    vi.unstubAllGlobals()
  })
})
