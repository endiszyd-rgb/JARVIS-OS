# Rozmowa na żywo z JARVIS-em (0.20.0) — Etap 1 asystenta telefonicznego

Naturalna rozmowa głosowa: mówisz normalnie, możesz przerwać JARVIS-owi w pół zdania, JARVIS sam korzysta ze swoich narzędzi. To pierwszy etap specyfikacji „JARVIS OS – inteligentny system rozmów telefonicznych”: ten sam silnik i ta sama sesja obsłużą później połączenie telefoniczne (Etap 3, Twilio).

```
mikrofon (przeglądarka) ─PCM16 16 kHz─▶ JARVIS /api/v1/voice/live ─▶ Gemini Live (speech-to-speech)
głośnik  (przeglądarka) ◀─PCM16 24 kHz─ JARVIS ◀── audio + transkrypcja + „interrupted” + wywołania narzędzi
                                          └─ narzędzia wykonuje JARVIS: brama, plan dnia, części, internet, czas
```

## Uruchomienie

1. Klucz: **aistudio.google.com** → *Get API key* → *Create API key*. Na testy wystarczy plan darmowy (z limitami); do codziennej pracy włącz płatności w Google AI Studio.
2. *Ustawienia → Głos → Rozmowa na żywo*: zaznacz „Włącz rozmowę na żywo”, wklej klucz (po zapisie ukryty), głos **Charon** (męski, spokojny), opcjonalnie wskazówki („Mów do mnie Endi”), *Zapisz*.
3. Widok **Głos** → okrągły przycisk → zgoda na mikrofon → rozmowa. Najlepiej w słuchawkach (przeglądarka ma redukcję echa, ale głośniki + mikrofon blisko siebie mogą przerywać JARVIS-owi).

## Co działa

- Strumień audio w obie strony; wykrywanie mowy, końca wypowiedzi i przerwanie (barge-in) robi Gemini Live, JARVIS przekazuje „interrupted”, a przeglądarka natychmiast ucisza odtwarzanie.
- Transkrypcja na żywo obu stron, lista wykonywanych działań (Brama ✓, Plan dnia …), czas do pierwszego dźwięku odpowiedzi.
- Narzędzia z uprawnieniami właściciela: `brama` (stan/uruchom/otwórz/zamknij/stop; przy „Pytaj czy na pewno” JARVIS pyta i wykonuje dopiero po „tak”, potwierdzenie ważne 12 s), `plan_dnia` i `czesci_do_zamowienia` (AutoLogika, tylko odczyt), `pytanie_z_internetu` (Groq/Claude z 0.19.0), `czas`.
- Powitanie używa wyłącznie prawdziwych danych pobranych przed rozmową (stan bramy, plan dnia z AutoLogiki, gdy jest połączona).
- Persona i zasady: nie wymyśla danych, nie potwierdza operacji bez sukcesu narzędzia, błędy narzędzi mówi wprost.
- Pisanie zamiast mówienia (pole „…albo napisz”).

## Bezpieczeństwo

- Tylko właściciel (klucz właściciela lokalnie albo konto właściciela). Spoza warsztatu — te same zasady co API: konto z 2FA przez tunel z `JARVIS_REMOTE_ACCESS=true`; klucz właściciela przez tunel jest odrzucany.
- Przeglądarka loguje się pierwszą wiadomością `{type:"auth"}` (nagłówki w WebSocket są niedostępne); połączenia z innej strony (Origin ≠ Host) są odrzucane.
- Klucz Google tylko na serwerze JARVIS, maskowany w API; nie trafia do przeglądarki.
- Limity: maks. 2 rozmowy naraz, długość rozmowy (domyślnie 30 min), 25 s na narzędzie, ramka audio ≤ 64 KB.
- Dziennik: `voice.live_started`, `voice.live_tool` (nazwa, wynik), `voice.live_ended` (czas, liczba tur, narzędzi) — bez treści rozmowy.

## API

- `GET/PUT /api/v1/config/live-voice` — `{enabled, provider:"gemini", api_key (maskowany), model, voice, max_minutes, instructions}`.
- `WS /api/v1/voice/live` — klient: `{type:"auth",token}`, potem binarne PCM16 16 kHz mono, `{type:"text",text}`, `{type:"stop"}`. Serwer: `ready`, binarne PCM16 24 kHz, `transcript{role,text}`, `tool{name,status}`, `interrupted`, `turn_complete`, `latency{ms}`, `error{code,message}`, `ended{seconds,turns,tools}`.

## Ograniczenia (stan na 0.20.0)

- **Nie testowane z prawdziwym kluczem Google** w tej sesji. Format protokołu sprawdzony testem z lokalnym serwerem WebSocket według dokumentacji Live API; pełny tor w przeglądarce (mikrofon → 16 kHz → WebSocket → narzędzie → odtwarzanie → przerwanie) sprawdzony w Chrome z atrapą dostawcy.
- Brak pamięci między rozmowami (Etap 2), telefonu (Etap 3), terminarza AutoLogiki (Etap 4), połączeń wychodzących (Etap 5), trybu klienta (Etap 6).
- Jakość polskiego głosu i opóźnienia zależą od Gemini Live; dostawcę można wymienić (interfejs `LiveProvider` w `jarvis/live_voice.py`).
