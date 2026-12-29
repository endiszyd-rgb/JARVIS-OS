import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { HostCard } from './HostCard'

const PI = { disk_free: 5 * 1024 ** 3, disk_total: 32 * 1024 ** 3, celsius: 51.5, low_voltage_now: false, low_voltage_since_start: true, clock_trusted: false, last_backup: null, problems: ['Zegar nie jest jeszcze ustawiony z sieci.'] }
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
