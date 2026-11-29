import { useEffect, useState } from 'react'
import { Copy, PhoneCall, Save } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'
import { FieldLabel } from '../../components/HelpTip'

interface Config {
  enabled: boolean; account_sid: string; auth_token: string; auth_token_set?: boolean; public_url: string; owner_numbers: string[]
  pin: string; pin_set?: boolean; forward_to: string; message: string
}
const object = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)

/** Etap 3: call JARVIS — Twilio number, owner's numbers, optional keypad PIN, forwarding of other callers. */
export function PhoneSettings({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [draft, setDraft] = useState<Config | null>(null)
  const [revision, setRevision] = useState(0)
  const [numbers, setNumbers] = useState('')
  const [webhook, setWebhook] = useState('')
  const [missing, setMissing] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const fail = (failure: unknown) => {
    if (failure instanceof ApiError && failure.status === 401) { onUnauthorized(); return }
    setError(failure instanceof ApiError && failure.status === 422 && failure.detail ? failure.detail.replace('Invalid configuration: ', '')
      : failure instanceof ApiError && failure.status === 409 ? 'Ustawienia zmieniły się w innym oknie — odśwież stronę.' : 'Nie udało się zapisać.')
  }
  const apply = (value: Record<string, unknown>) => {
    const config = value.config as Config
    setDraft(config); setRevision(value.revision as number); setNumbers(config.owner_numbers.join(', '))
    setWebhook(String(value.webhook ?? '')); setMissing(Array.isArray(value.missing) ? value.missing as string[] : [])
  }
  useEffect(() => {
    const controller = new AbortController()
    apiRequest('/api/v1/config/phone', controller.signal, credential).then(value => { if (object(value)) apply(value) })
      .catch(failure => { if (!controller.signal.aborted) fail(failure) })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [credential])
  async function save() {
    if (!draft) return
    setBusy(true); setError(null); setSaved(false)
    try {
      const owner_numbers = numbers.split(/[,;]/).map(item => item.replace(/\s/g, '')).filter(Boolean)
      const value = await apiRequest('/api/v1/config/phone', new AbortController().signal, credential, { method: 'PUT', body: { revision, config: { ...draft, owner_numbers } } })
      if (object(value)) { apply(value); setSaved(true) }
    } catch (failure) { fail(failure) } finally { setBusy(false) }
  }
  if (!draft) return error ? <p className="form-error" role="alert">{error}</p> : <p className="workshop-caption">Wczytuję…</p>
  const field = (key: keyof Config) => (event: { target: { value: string } }) => setDraft({ ...draft, [key]: event.target.value })
  return <div className="settings-block phone-settings">
    <h2 className="panel-heading"><PhoneCall aria-hidden="true" />Zadzwoń do JARVIS-a</h2>
    <p className="panel-description">Dzwonisz na numer JARVIS-a (Twilio) i rozmawiasz jak w warsztacie — także z AirPods i zablokowanym telefonem („Hey Siri, call Jarvis”). JARVIS rozpoznaje Twój numer; inni dzwoniący są przełączani do Ciebie albo słyszą komunikat.</p>
    <label className="voice-check"><input type="checkbox" checked={draft.enabled} disabled={busy} onChange={event => setDraft({ ...draft, enabled: event.target.checked })} />Odbieraj połączenia</label>
    {missing.length > 0 && <p className="workshop-caption">Do uzupełnienia: {missing.join(', ')}.</p>}
    <div className="gate-grid">
      <div className="form-field"><FieldLabel htmlFor="phone-sid" help="Twilio Console → Account Info → Account SID (zaczyna się od AC).">Account SID</FieldLabel>
        <input id="phone-sid" value={draft.account_sid} maxLength={34} placeholder="AC…" disabled={busy} onChange={field('account_sid')} /></div>
      <div className="form-field"><FieldLabel htmlFor="phone-token" help="Twilio Console → Account Info → Auth Token. Służy do sprawdzania, że połączenie naprawdę przyszło z Twilio.">Auth Token</FieldLabel>
        <input id="phone-token" type="password" autoComplete="off" value={draft.auth_token} maxLength={64} disabled={busy} onChange={field('auth_token')} /></div>
      <div className="form-field"><FieldLabel htmlFor="phone-url" help="Publiczny adres https JARVIS-a, przez który łączy się Twilio — np. adres Tailscale Funnel (https://komputer.tailXXXX.ts.net). Bez ścieżki.">Adres publiczny</FieldLabel>
        <input id="phone-url" value={draft.public_url} maxLength={200} placeholder="https://warsztat.tail1234.ts.net" disabled={busy} onChange={field('public_url')} /></div>
      <div className="form-field"><FieldLabel htmlFor="phone-owner" help="Numer(y), z których dzwonisz — tylko one rozmawiają z JARVIS-em. Do 3, oddzielone przecinkiem, w formacie +48…">Twój numer</FieldLabel>
        <input id="phone-owner" value={numbers} placeholder="+48 600 100 200" disabled={busy} onChange={event => setNumbers(event.target.value)} /></div>
      <div className="form-field"><FieldLabel htmlFor="phone-pin" help="Numer dzwoniącego da się podrobić. Z PIN-em JARVIS najpierw prosi o wpisanie go na klawiaturze — i tylko wtedy może sterować bramą przez telefon.">PIN (4–8 cyfr, zalecany)</FieldLabel>
        <input id="phone-pin" type="password" inputMode="numeric" autoComplete="off" value={draft.pin} maxLength={8} disabled={busy} onChange={field('pin')} /></div>
      <div className="form-field"><FieldLabel htmlFor="phone-forward" help="Gdzie przełączyć innych dzwoniących (np. Twój prywatny numer). Puste = komunikat poniżej i rozłączenie. Przełączenie jest płatne jak rozmowa wychodząca Twilio.">Inni dzwoniący → przełącz na</FieldLabel>
        <input id="phone-forward" value={draft.forward_to} maxLength={16} placeholder="+48 …" disabled={busy} onChange={field('forward_to')} /></div>
    </div>
    <div className="form-field"><label htmlFor="phone-message">Komunikat dla innych (gdy nie przełączasz)</label>
      <input id="phone-message" value={draft.message} maxLength={300} disabled={busy} onChange={field('message')} /></div>
    {webhook && <p className="workshop-caption phone-webhook">Adres dla Twilio („A call comes in”, HTTP POST): <code>{webhook}</code>
      <button type="button" className="button subtle" aria-label="Kopiuj adres dla Twilio" onClick={() => { void navigator.clipboard?.writeText(webhook).catch(() => undefined) }}><Copy aria-hidden="true" />Kopiuj</button></p>}
    <div className="gate-actions"><button type="button" className="button primary" disabled={busy} onClick={() => { void save() }}><Save aria-hidden="true" />Zapisz</button></div>
    {saved && <p className="workshop-caption" role="status">Zapisano.</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
    <details className="settings-more"><summary>Jak to uruchomić (raz)</summary><ol className="siri-steps">
      <li>Załóż konto na <strong>twilio.com</strong> i kup numer (polski komórkowy ok. 4 USD/mies.; Twilio poprosi o dane firmy do rejestracji numeru).</li>
      <li>Na komputerze w warsztacie włącz publiczny adres https dla JARVIS-a, np. <strong>Tailscale Funnel</strong> — opis w dokumentacji „Zadzwoń do JARVIS-a”.</li>
      <li>Wpisz tu Account SID, Auth Token, adres publiczny i swój numer, ustaw PIN, zaznacz „Odbieraj połączenia” i zapisz.</li>
      <li>W Twilio: Phone Numbers → Twój numer → Voice → <strong>A call comes in</strong> = Webhook, adres z pola powyżej, HTTP POST.</li>
      <li>Na iPhonie dodaj kontakt <strong>Jarvis</strong> z numerem Twilio. Potem z AirPods: „Hey Siri, call Jarvis”.</li>
    </ol></details>
  </div>
}
