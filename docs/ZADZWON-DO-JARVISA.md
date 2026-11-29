# Zadzwoń do JARVIS-a (0.23.0) — Etap 3 asystenta telefonicznego

Cel: z AirPods, w aucie albo w sklepie z częściami powiedzieć „Hey Siri, call Jarvis” i rozmawiać z JARVIS-em jak w warsztacie — na żywo, z przerywaniem w pół zdania, z zadaniami, pamięcią, zleceniami AutoLogiki i nauczonymi zasadami. Telefon może być zablokowany.

```
iPhone/AirPods ─ sieć komórkowa ─ numer Twilio ─ POST /webhooks/twilio/call (podpis Twilio)
                                                 ├─ Twój numer (+ PIN z klawiatury) → <Connect><Stream> wss://…/webhooks/twilio/call/stream
                                                 │        dźwięk μ-law 8 kHz ⇄ JARVIS ⇄ Gemini Live (16/24 kHz) — te same narzędzia co w panelu
                                                 └─ inny numer → przełączenie na Twój numer (albo komunikat i rozłączenie)
```

## Co jest potrzebne (raz)

1. **Rozmowa na żywo działa w panelu** (klucz Google AI Studio w Ustawienia → Głos → Rozmowa na żywo).
2. **Konto Twilio i numer.** twilio.com → kup numer z obsługą połączeń głosowych. Polski numer komórkowy kosztuje według cennika Twilio (listopad 2026) 4 USD/mies., odbieranie 0,0107 USD/min; Twilio wymaga przy polskim numerze danych firmy/adresu (rejestracja numeru). Można też wziąć numer z innego kraju — działa tak samo.
3. **Publiczny adres https JARVIS-a**, przez który łączy się Twilio — JARVIS nadal słucha tylko na 127.0.0.1:
   - **Tailscale Funnel** (darmowy): na komputerze warsztatowym `tailscale funnel --bg 17321` → adres `https://<komputer>.<tailnet>.ts.net`.
   - albo **Cloudflare Tunnel** z własną domeną — jak w [DOSTEP-ZDALNY.md](DOSTEP-ZDALNY.md).
   Polityka dostępu zdalnego nie zmienia się: z tunelu przechodzą tylko podpisane webhooki (`/webhooks/…`) — panel i API dalej wymagają `JARVIS_REMOTE_ACCESS=true` i konta z 2FA (sprawdzone: API zadań przez tunel → 403).
4. **Ustawienia → Telefon** w JARVIS-ie: Account SID, Auth Token (Twilio Console → Account Info), adres publiczny, **Twój numer** (do 3), **PIN** (zalecany), „Inni dzwoniący → przełącz na” (np. Twój prywatny numer), zaznacz „Odbieraj połączenia”, Zapisz. Panel pokaże **adres dla Twilio**.
5. **Twilio → Phone Numbers → numer → Voice → „A call comes in”** = Webhook, adres z panelu (`https://…/webhooks/twilio/call`), HTTP POST.
6. **iPhone:** kontakt „Jarvis” z numerem Twilio; Ustawienia → Siri → Siri przy zablokowanym ekranie. Siri nie obsługuje jeszcze polskiego, więc „Hey Siri, call Jarvis” (po angielsku) — rozmowa z JARVIS-em jest po polsku.

## Jak działa rozmowa

- Dzwonisz → (PIN na klawiaturze, jeśli ustawiony; 3 błędne próby = rozłączenie) → JARVIS wita się jednym zdaniem i słucha.
- Te same polecenia co w panelu: „zapisz, żebym zamówił klocki”, „co mówiliśmy o Jeepie?”, „znajdź zlecenie PO12345”, „co mam do zrobienia?”, pytania z internetu, „od teraz…”. Notatka z rozmowy trafia do **Historii rozmów** (kanał „telefon”).
- „Dzięki, to wszystko” → JARVIS żegna się i rozłącza. Przerwanie w pół zdania czyści kolejkę dźwięku po stronie Twilio.
- **Brama przez telefon** działa tylko z ustawionym PIN-em (numer dzwoniącego da się podrobić); potwierdzenie bramy obowiązuje jak zawsze.
- Limity jak w panelu: `max_minutes` na rozmowę, dzienny limit minut, maks. 2 rozmowy na żywo naraz.
- **Inni dzwoniący** (np. po przekierowaniu numeru warsztatu do Twilio) nie rozmawiają z JARVIS-em — są przełączani na Twój numer albo słyszą komunikat. Tryb klienta to Etap 6.

## Bezpieczeństwo

- Każdy webhook jest sprawdzany podpisem `X-Twilio-Signature` (Auth Token + dokładny adres publiczny), kontem Twilio (`AccountSid`) i identyfikatorem połączenia; inne parametry i duplikaty są odrzucane.
- Strumień audio wymaga jednorazowego tokenu z podpisanej odpowiedzi (60 s, związany z `CallSid`); bez niego połączenie jest zamykane (`phone.stream_refused`).
- Auth Token i PIN są maskowane w panelu; dziennik zapisuje tylko skrócone numery innych dzwoniących (`+48…999`).

## API

- `GET|PUT /api/v1/config/phone` (właściciel) — konfiguracja, `missing`, `webhook`.
- `POST /webhooks/twilio/call`, `POST /webhooks/twilio/call/pin` (Twilio, podpisane) → TwiML.
- `WS /webhooks/twilio/call/stream` (Twilio Media Streams, dwukierunkowe: `media`, `clear`).

## Ograniczenia (0.23.0)

- **Nie testowane z prawdziwym kontem Twilio, numerem ani siecią komórkową** — protokół (TwiML, podpisy, Media Streams `start/media/stop/clear`, μ-law 8 kHz) sprawdzony testami i symulacją Twilio na prawdziwym serwerze, według dokumentacji Twilio.
- Jakość dźwięku telefonicznego (8 kHz) jest niższa niż w panelu; opóźnienie zależy od Twilio i Gemini.
- Brak połączeń wychodzących (Etap 5) i trybu klienta (Etap 6). Przekierowanie numeru Play do Twilio ustawiasz sam (kod operatora), gdy zechcesz — wtedy inni dzwoniący trafią na „przełącz na”.
