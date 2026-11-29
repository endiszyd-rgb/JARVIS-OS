/** Audio for the live conversation: microphone → PCM16 16 kHz chunks, PCM16 24 kHz playback with instant flush (barge-in). */

export const IN_RATE = 16000
export const OUT_RATE = 24000

/** Average-downsample a mono Float32 block to 16 kHz. `carry` keeps the fractional position between blocks. */
export function downsample(input: Float32Array, inRate: number, state: { carry: number } = { carry: 0 }): Float32Array {
  if (inRate === IN_RATE) return input
  const ratio = inRate / IN_RATE
  const out: number[] = []
  let position = state.carry
  while (position + ratio <= input.length) {
    const start = Math.floor(position), end = Math.min(input.length, Math.floor(position + ratio))
    let sum = 0
    for (let index = start; index < end; index++) sum += input[index]
    out.push(end > start ? sum / (end - start) : input[start] ?? 0)
    position += ratio
  }
  state.carry = position - input.length
  return Float32Array.from(out)
}

export function toPcm16(samples: Float32Array): ArrayBuffer {
  const view = new DataView(new ArrayBuffer(samples.length * 2))
  for (let index = 0; index < samples.length; index++) {
    const value = Math.max(-1, Math.min(1, samples[index]))
    view.setInt16(index * 2, value < 0 ? value * 0x8000 : value * 0x7fff, true)
  }
  return view.buffer
}

export function fromPcm16(buffer: ArrayBuffer): Float32Array<ArrayBuffer> {
  const view = new DataView(buffer), out = new Float32Array(Math.floor(buffer.byteLength / 2))
  for (let index = 0; index < out.length; index++) out[index] = view.getInt16(index * 2, true) / 0x8000
  return out
}

export function level(samples: Float32Array): number {
  let sum = 0
  for (const value of samples) sum += value * value
  return Math.min(1, Math.sqrt(sum / Math.max(1, samples.length)) * 4)
}

export interface LiveAudioEngine {
  start(onChunk: (pcm: ArrayBuffer) => void, onLevel: (value: number) => void): Promise<void>
  play(pcm: ArrayBuffer): void
  flush(): void
  speaking(): boolean
  stop(): Promise<void>
  /** Short sound: 'wake' after „Jarvis”, 'done' after an action the owner wants done silently. */
  chime?(kind: 'wake' | 'done'): void
}

/** Browser implementation (Web Audio). Echo cancellation and noise suppression come from getUserMedia. */
export class BrowserLiveAudio implements LiveAudioEngine {
  private capture: AudioContext | null = null
  private output: AudioContext | null = null
  private stream: MediaStream | null = null
  private node: AudioWorkletNode | null = null
  private sources = new Set<AudioBufferSourceNode>()
  private next = 0

  async start(onChunk: (pcm: ArrayBuffer) => void, onLevel: (value: number) => void) {
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
    this.capture = new AudioContext()
    await this.capture.audioWorklet.addModule('/ui/pcm_worklet.js')
    this.node = new AudioWorkletNode(this.capture, 'jarvis-pcm-capture', { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1] })
    const rate = this.capture.sampleRate, state = { carry: 0 }
    this.node.port.onmessage = event => {
      const data = event.data as { type?: string; samples?: Float32Array; sequence?: number }
      if (data?.type !== 'samples' || !(data.samples instanceof Float32Array)) return
      this.node?.port.postMessage({ type: 'ack', sequence: data.sequence })
      onLevel(level(data.samples))
      onChunk(toPcm16(downsample(data.samples, rate, state)))
    }
    this.capture.createMediaStreamSource(this.stream).connect(this.node)
    this.node.connect(this.capture.destination)
    this.output = new AudioContext({ sampleRate: OUT_RATE })
  }

  chime(kind: 'wake' | 'done') {
    const context = this.output
    if (!context) return
    ;(kind === 'wake' ? [660, 990] : [880]).forEach((frequency, index) => {
      const tone = context.createOscillator(), gain = context.createGain(), at = context.currentTime + 0.02 + index * 0.12
      tone.type = 'sine'; tone.frequency.value = frequency
      gain.gain.setValueAtTime(0.0001, at); gain.gain.exponentialRampToValueAtTime(0.25, at + 0.01); gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.11)
      tone.connect(gain).connect(context.destination); tone.start(at); tone.stop(at + 0.12)
    })
  }

  play(pcm: ArrayBuffer) {
    const context = this.output
    if (!context || pcm.byteLength < 2) return
    const samples = fromPcm16(pcm)
    const buffer = context.createBuffer(1, samples.length, OUT_RATE)
    buffer.copyToChannel(samples, 0)
    const source = context.createBufferSource()
    source.buffer = buffer
    source.connect(context.destination)
    const at = Math.max(context.currentTime + 0.02, this.next)
    source.start(at)
    this.next = at + buffer.duration
    this.sources.add(source)
    source.onended = () => this.sources.delete(source)
  }

  /** Barge-in: drop everything queued so JARVIS goes silent immediately. */
  flush() {
    for (const source of this.sources) { try { source.stop() } catch { /* already stopped */ } }
    this.sources.clear()
    this.next = 0
  }

  speaking() { return this.sources.size > 0 }

  async stop() {
    this.flush()
    try { this.node?.port.postMessage({ type: 'stop' }) } catch { /* ignore */ }
    this.stream?.getTracks().forEach(track => track.stop())
    await this.capture?.close().catch(() => undefined)
    await this.output?.close().catch(() => undefined)
    this.capture = this.output = null; this.stream = null; this.node = null
  }
}
