import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { HostCard } from './HostCard'

const PI = { disk_free: 5 * 1024 ** 3, disk_total: 32 * 1024 ** 3, celsius: 51.5, low_voltage_now: false, low_voltage_since_start: true, clock_trusted: false, last_backup: null, problems: ['Zegar nie jest jeszcze ustawiony z sieci.'], offcard: null }
const answer = (body: unknown, status = 200) => vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })))
afterEach(() => vi.unstubAllGlobals())

describe('Host card', () => {
  it('shows measurements and problems of a Raspberry Pi', async () => {
    answer(PI)
    render(<HostCard credential="k" onUnauthorized={vi.fn()} />)
    expect(await screen.findByText('51,5 °C')).toBeInTheDocument()
    expect(screen.getByText('5 GB z 32 GB')).toBeInTheDocument()
    expect(screen.getByText('Teraz dobre, wcześniej za niskie')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Zegar nie jest jeszcze ustawiony')
  })
  it('leaves out what the computer does not measure', async () => {
    answer({ ...PI, celsius: null, low_voltage_now: null, low_voltage_since_start: null, clock_trusted: true, problems: [] })
    render(<HostCard credential="k" onUnauthorized={vi.fn()} />)
    await screen.findByText('Ustawiony')
    expect(screen.queryByText('Temperatura procesora')).not.toBeInTheDocument()
    expect(screen.queryByText('Zasilanie')).not.toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
  it('chooses a stick, waits for the copy and lets the owner stop', async () => {
    const stick = { id: '1234-ABCD', name: 'SanDisk Ultra', size: 32 * 1024 ** 3 }
    const usb = (more: object) => ({ ...PI, problems: [], offcard: { devices: [stick], chosen: null, connected: false, working: false, last_copy: null, error: null, ...more } })
    answer(usb({}))
    render(<HostCard credential="k" onUnauthorized={vi.fn()} />)
    const button = await screen.findByRole('button', { name: 'Zapisuj kopie na: SanDisk Ultra, 32 GB' })
    answer(usb({ chosen: stick.id, connected: true, working: true }))
    fireEvent.click(button)
    expect(await screen.findByText('Zapisuję kopię…')).toBeInTheDocument()
    expect(vi.mocked(fetch).mock.calls[0][1]).toMatchObject({ method: 'PUT', body: JSON.stringify({ id: stick.id }) })
    answer(usb({ chosen: stick.id, connected: true, last_copy: 1798500000 }))
    await vi.waitFor(() => expect(screen.queryByText('Zapisuję kopię…')).not.toBeInTheDocument(), { timeout: 5000 })
    answer(usb({}))
    fireEvent.click(screen.getByRole('button', { name: 'Nie zapisuj już na pendrivie' }))
    expect(await screen.findByRole('button', { name: /Zapisuj kopie na/ })).toBeInTheDocument()
  }, 10000)
  it('says when the stick is gone before the click', async () => {
    const offcard = { devices: [{ id: '1234-ABCD', name: 'Pendrive', size: 8 * 1024 ** 3 }], chosen: null, connected: false, working: false, last_copy: null, error: null }
    answer({ ...PI, problems: [], offcard })
    render(<HostCard credential="k" onUnauthorized={vi.fn()} />)
    const button = await screen.findByRole('button', { name: /Zapisuj kopie/ })
    answer({ detail: 'x' }, 409)
    fireEvent.click(button)
    expect(await screen.findByRole('alert')).toHaveTextContent('już nie widać')
  })
  it('reports a failed reading and an ended session', async () => {
    answer({ detail: 'x' }, 500)
    const view = render(<HostCard credential="k" onUnauthorized={vi.fn()} />)
    await screen.findByText('Nie udało się odczytać stanu komputera.')
    view.unmount()
    answer({ detail: 'x' }, 401)
    const unauthorized = vi.fn()
    render(<HostCard credential="k" onUnauthorized={unauthorized} />)
    await vi.waitFor(() => expect(unauthorized).toHaveBeenCalled())
  })
})
