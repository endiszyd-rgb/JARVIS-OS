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
    expect(ws.sent[0]).toEqual({ type: 'auth', token: 'owner-session-token' })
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
})
