import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { PhoneSettings } from './PhoneSettings'

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } })
afterEach(() => vi.unstubAllGlobals())

it('saves the Twilio settings, keeps secrets masked and shows the webhook for Twilio', async () => {
  const puts: Record<string, unknown>[] = []
  const empty = { enabled: false, account_sid: '', auth_token: '', auth_token_set: false, public_url: '', owner_numbers: [], pin: '', pin_set: false, forward_to: '', message: 'Dzień dobry.' }
  vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, options: RequestInit = {}) => {
    if (options.method === 'PUT') {
      const body = JSON.parse(String(options.body)); puts.push(body.config)
      if (!body.config.auth_token) return json({ detail: 'Invalid configuration: Uzupełnij przed włączeniem: Auth Token' }, 422)
      return json({ config: { ...body.config, auth_token: '••••••••', pin: '••••••••' }, revision: 2, missing: [], webhook: 'https://warsztat.tail1234.ts.net/webhooks/twilio/call' })
    }
    return json({ config: empty, revision: 1, missing: ['Account SID', 'Auth Token', 'adres publiczny (https)', 'Twój numer'], webhook: '' })
  }))
  const user = userEvent.setup()
  render(<PhoneSettings credential="k" onUnauthorized={vi.fn()} />)
  expect(await screen.findByText(/Do uzupełnienia: Account SID, Auth Token/)).toBeInTheDocument()
  await user.click(screen.getByLabelText('Odbieraj połączenia'))
  await user.type(screen.getByLabelText('Account SID'), 'AC' + 'a'.repeat(32))
  await user.type(screen.getByLabelText('Adres publiczny'), 'https://warsztat.tail1234.ts.net')
  await user.type(screen.getByLabelText('Twój numer'), '+48 600 100 200, +48 601 000 000')
  await user.click(screen.getByRole('button', { name: 'Zapisz' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Uzupełnij przed włączeniem: Auth Token')
  await user.type(screen.getByLabelText('Auth Token'), '0123456789abcdef0123456789abcdef')
  await user.type(screen.getByLabelText('PIN (4–8 cyfr, zalecany)'), '2468')
  await user.click(screen.getByRole('button', { name: 'Zapisz' }))
  await waitFor(() => expect(puts).toHaveLength(2))
  expect(puts[1]).toMatchObject({ enabled: true, owner_numbers: ['+48600100200', '+48601000000'], pin: '2468', auth_token: '0123456789abcdef0123456789abcdef' })
  expect(await screen.findByText('https://warsztat.tail1234.ts.net/webhooks/twilio/call')).toBeInTheDocument()
  expect(screen.getByLabelText('Auth Token')).toHaveValue('••••••••')
})
