import { useEffect, useState } from 'react'
import { Save, Sparkles } from 'lucide-react'
import { ApiError, apiRequest } from '../../api'
import { FieldLabel } from '../../components/HelpTip'

interface Config {
  enabled: boolean; provider: 'gemini'; api_key: string; api_key_set?: boolean; model: string; voice: string; max_minutes: number; instructions: string
  remember_calls?: boolean; keep_transcripts?: boolean; retention_days?: number; summaries?: boolean; summary_model?: string; context_calls?: number
  listen_mode?: 'button' | 'wake' | 'continuous'; follow_up_seconds?: number; daily_minutes?: number
}
interface Wake { available: boolean; reason: string }

const SECRET_MASK = '••••••••'
const object = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)
const VOICES: Record<string, string> = {
  Charon: 'Charon — męski, spokojny, rzeczowy (zalecany)', Orus: 'Orus — męski, stanowczy', Fenrir: 'Fenrir — męski, żywiołowy',
  Puck: 'Puck — męski, pogodny', Kore: 'Kore — żeński, stanowczy', Aoede: 'Aoede — żeński, swobodny',
}

/** Owner settings for the live conversation (Gemini Live key, voice, persona notes). */
export function LiveSettings({ credential, onUnauthorized }: { credential: string; onUnauthorized: () => void }) {
  const [draft, setDraft] = useState<Config | null>(null)
  const [revision, setRevision] = useState(0)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [wake, setWake] = useState<Wake | null>(null)
  const [used, setUsed] = useState<number | null>(null)
  const fail = (failure: unknown) => {
    if (failure instanceof ApiError && failure.status === 401) { onUnauthorized(); return }
    const detail = failure instanceof ApiError ? failure.detail ?? '' : ''
    setError(/api_key/.test(detail) ? 'To nie wygląda na klucz z Google AI Studio.' : /model/.test(detail) ? 'Nieprawidłowa nazwa modelu.' : failure instanceof ApiError ? failure.message : 'Nie udało się. Spróbuj ponownie.')
  }
  useEffect(() => {
    const controller = new AbortController()
    apiRequest('/api/v1/config/live-voice', controller.signal, credential).then(value => {
      if (!object(value) || !object(value.config) || !Number.isSafeInteger(value.revision)) throw new ApiError(null, 'response')
      setDraft(value.config as unknown as Config); setRevision(value.revision as number)
      if (object(value.wake)) setWake(value.wake as unknown as Wake)
      if (typeof value.used_today_minutes === 'number') setUsed(value.used_today_minutes)
    }).catch(failure => { if (!controller.signal.aborted) fail(failure) })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [credential])
  if (!draft) return error ? <p className="form-error" role="alert">{error}</p> : null
  async function save() {
    if (!draft) return
    setBusy(true); setError(null); setNote(null)
    try {
      const { api_key_set: _flag, ...config } = draft
      const value = await apiRequest('/api/v1/config/live-voice', new AbortController().signal, credential, { method: 'PUT', body: { revision, config } })
      if (!object(value) || !object(value.config) || !Number.isSafeInteger(value.revision)) throw new ApiError(null, 'response')
      setDraft(value.config as unknown as Config); setRevision(value.revision as number); setNote('Zapisano. Rozmowę zaczynasz w widoku Głos.')
    } catch (failure) { fail(failure) } finally { setBusy(false) }
  }
  const storedKey = draft.api_key === SECRET_MASK
  return <div className="settings-block web-answer">
    <h2 className="panel-heading"><Sparkles aria-hidden="true" />Rozmowa na żywo</h2>
    <p className="panel-description">Naturalna rozmowa głosowa z JARVIS-em (Gemini Live): mówisz, przerywasz, JARVIS sam korzysta z bramy, AutoLogiki i internetu. Ten sam silnik obsłuży później telefon.</p>
    <label className="voice-check"><input type="checkbox" checked={draft.enabled} disabled={busy} onChange={event => setDraft({ ...draft, enabled: event.target.checked })} />Włącz rozmowę na żywo</label>
    <div className="gate-grid">
      <div className="form-field"><FieldLabel htmlFor="live-key" help={<><strong>aistudio.google.com</strong> → Get API key → Create API key. Na testy wystarczy darmowy plan (ma limity); do stałego używania włącz płatności w Google AI Studio — rozmowa kosztuje wtedy kilka centów za minutę.</>}>Klucz Google AI Studio</FieldLabel>
        <input id="live-key" type="password" autoComplete="new-password" value={storedKey ? '' : draft.api_key} disabled={busy}
          placeholder={storedKey ? 'zapisany ✓ — wpisz nowy tylko, aby zmienić' : 'AIza…'}
          onChange={event => setDraft({ ...draft, api_key: event.target.value.trim() === '' && draft.api_key_set ? SECRET_MASK : event.target.value.trim() })} /></div>
      <div className="form-field"><FieldLabel htmlFor="live-voice" help="Głos JARVIS-a. Charon brzmi najbardziej jak spokojny, elegancki asystent.">Głos</FieldLabel>
        <select id="live-voice" value={draft.voice} disabled={busy} onChange={event => setDraft({ ...draft, voice: event.target.value })}>
          {Object.entries(VOICES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></div>
    </div>
    <div className="form-field"><FieldLabel htmlFor="live-notes" help="Krótkie wskazówki dla JARVIS-a, np. jak ma się do Ciebie zwracać albo czego nie robić. Nie mogą znieść zasad bezpieczeństwa (np. potwierdzania ruchu bramy).">Twoje wskazówki dla JARVIS-a</FieldLabel>
      <textarea id="live-notes" rows={3} maxLength={1500} value={draft.instructions} disabled={busy} placeholder="np. Mów do mnie Endi. Odpowiadaj krótko." onChange={event => setDraft({ ...draft, instructions: event.target.value })} /></div>
    {draft.listen_mode !== undefined && <fieldset className="settings-fieldset">
      <legend>Jak JARVIS słucha</legend>
      <label className="voice-check"><input type="radio" name="listen-mode" checked={draft.listen_mode === 'wake'} disabled={busy} onChange={() => setDraft({ ...draft, listen_mode: 'wake' })} />
        Czuwanie — budzi się na „Jarvis” (zalecane; czekanie nic nie kosztuje, słowo rozpoznaje ten komputer)</label>
      {draft.listen_mode === 'wake' && wake && !wake.available && <p className="form-error" role="alert">{wake.reason}</p>}
      <label className="voice-check"><input type="radio" name="listen-mode" checked={draft.listen_mode === 'continuous'} disabled={busy} onChange={() => setDraft({ ...draft, listen_mode: 'continuous' })} />
        Ciągłe słuchanie — rozmowa otwarta cały czas, Gemini sam ocenia, co jest do niego (płatne za każdą minutę)</label>
      <label className="voice-check"><input type="radio" name="listen-mode" checked={draft.listen_mode === 'button'} disabled={busy} onChange={() => setDraft({ ...draft, listen_mode: 'button' })} />
        Przycisk — rozmowa tylko po kliknięciu</label>
      <div className="gate-grid">
        <div className="form-field"><FieldLabel htmlFor="live-follow" help="Po tylu sekundach bez odpowiedzi JARVIS-a rozmowa się kończy i JARVIS wraca do czuwania. Możesz też powiedzieć „dzięki, to wszystko”.">Powrót do czuwania po (s)</FieldLabel>
          <input id="live-follow" type="number" min={10} max={300} value={draft.follow_up_seconds} disabled={busy || draft.listen_mode !== 'wake'} onChange={event => setDraft({ ...draft, follow_up_seconds: Number(event.target.value) })} /></div>
        <div className="form-field"><FieldLabel htmlFor="live-daily" help="Ochrona przed kosztami: po tylu minutach rozmów dziennie JARVIS przestaje łączyć się z Google do północy. 0 = bez limitu.">Dzienny limit rozmów (min)</FieldLabel>
          <input id="live-daily" type="number" min={0} max={1440} value={draft.daily_minutes} disabled={busy} onChange={event => setDraft({ ...draft, daily_minutes: Number(event.target.value) })} /></div>
      </div>
      {used !== null && <p className="workshop-caption">Dziś: {used} min rozmów{draft.daily_minutes ? ` z ${draft.daily_minutes}` : ''}.</p>}
    </fieldset>}
    {draft.remember_calls !== undefined && <fieldset className="settings-fieldset">
      <legend>Pamięć rozmów</legend>
      <label className="voice-check"><input type="checkbox" checked={draft.remember_calls} disabled={busy} onChange={event => setDraft({ ...draft, remember_calls: event.target.checked })} />Zapisuj notatki z rozmów (Głos → Historia rozmów)</label>
      <label className="voice-check"><input type="checkbox" checked={draft.summaries} disabled={busy || !draft.remember_calls} onChange={event => setDraft({ ...draft, summaries: event.target.checked })} />Twórz podsumowanie: auta, usterki, ustalenia, zadania</label>
      <label className="voice-check"><input type="checkbox" checked={draft.keep_transcripts} disabled={busy || !draft.remember_calls} onChange={event => setDraft({ ...draft, keep_transcripts: event.target.checked })} />Zachowuj pełną transkrypcję</label>
      <div className="gate-grid">
        <div className="form-field"><FieldLabel htmlFor="live-retention" help="Starsze rozmowy (notatki i transkrypcje) są usuwane automatycznie. Zadania zostają.">Przechowuj rozmowy (dni)</FieldLabel>
          <input id="live-retention" type="number" min={1} max={3650} value={draft.retention_days} disabled={busy || !draft.remember_calls} onChange={event => setDraft({ ...draft, retention_days: Number(event.target.value) })} /></div>
        <div className="form-field"><FieldLabel htmlFor="live-context" help="Tyle ostatnich notatek JARVIS dostaje na początek rozmowy — dzięki temu wie, o którym aucie mówiłeś ostatnio. 0 = nie pamięta poprzednich rozmów.">Ile ostatnich rozmów pamięta</FieldLabel>
          <input id="live-context" type="number" min={0} max={10} value={draft.context_calls} disabled={busy || !draft.remember_calls} onChange={event => setDraft({ ...draft, context_calls: Number(event.target.value) })} /></div>
      </div>
    </fieldset>}
    <details className="settings-more"><summary>Więcej opcji</summary><div className="gate-grid">
      <div className="form-field"><FieldLabel htmlFor="live-model" help="Model Gemini Live. Domyślny gemini-3.8-live to obecny zalecany model Google do rozmów głosowych.">Model</FieldLabel>
        <input id="live-model" value={draft.model} maxLength={80} disabled={busy} onChange={event => setDraft({ ...draft, model: event.target.value.trim() })} /></div>
      <div className="form-field"><FieldLabel htmlFor="live-minutes" help="Rozmowa kończy się sama po tylu minutach (ochrona przed kosztami, gdy zapomnisz się rozłączyć).">Maksymalna długość rozmowy (min)</FieldLabel>
        <input id="live-minutes" type="number" min={1} max={120} value={draft.max_minutes} disabled={busy} onChange={event => setDraft({ ...draft, max_minutes: Number(event.target.value) })} /></div>
      {draft.summary_model !== undefined && <div className="form-field"><FieldLabel htmlFor="live-summary-model" help="Model Gemini, który po rozmowie pisze notatkę (ten sam klucz Google). Domyślny gemini-3.8-flash jest szybki i tani.">Model podsumowań</FieldLabel>
        <input id="live-summary-model" value={draft.summary_model} maxLength={80} disabled={busy} onChange={event => setDraft({ ...draft, summary_model: event.target.value.trim() })} /></div>}
    </div></details>
    <div className="gate-actions"><button type="button" className="button primary" disabled={busy} onClick={() => { void save() }}><Save aria-hidden="true" />Zapisz</button></div>
    {note && <p className="workshop-caption" role="status">{note}</p>}
    {error && <p className="form-error" role="alert">{error}</p>}
  </div>
}
