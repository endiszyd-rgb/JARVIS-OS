# Rozmowa na żywo z JARVIS-em (0.20.0–0.22.0) — Etapy 1–2 asystenta telefonicznego i czuwanie na „Jarvis”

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

## Pamięć rozmów i zadania (0.21.0) — Etap 2

Po każdej rozmowie JARVIS zapisuje notatkę, a na początku następnej ją pamięta.

- **Historia rozmów** (widok Głos): data, długość, podsumowanie, a pod nim *Auta*, *Usterki*, *Ustalenia* i *Do zrobienia (propozycje)*. Propozycję zamieniasz w zadanie jednym kliknięciem. Po kliknięciu w rozmowę widać działania JARVIS-a i pełną transkrypcję; można *Podsumuj ponownie* albo *Usuń rozmowę*.
- **Podsumowanie** pisze Gemini tym samym kluczem Google (`generateContent`, model `gemini-3.8-flash`, odpowiedź w ustalonym formacie JSON), kilka sekund po rozłączeniu. Model dostaje wyłącznie zapis rozmowy i wyniki narzędzi i ma polecenie niczego nie dopisywać. Gdy Google nie odpowie (limit, zły model, brak sieci), zostaje notatka automatyczna (długość, działania, pierwsze zdanie) z informacją o przyczynie — można ją ponowić.
- **Zadania** (widok Głos): JARVIS dodaje je na prośbę („zapisz, żebym zamówił klocki do Jeepa na piątek” → termin liczony od dzisiejszej daty), czyta („co mam do zrobienia?”) i odhacza („klocki zamówione”). Te same zadania dopisujesz i odhaczasz w panelu. Powtórzone polecenie nie tworzy duplikatu.
- **Pamięć długoterminowa**: „zapamiętaj, że Jeep pana Nowaka to Cherokee 2.8 CRD” zapisuje notatkę w tej samej pamięci co panel *Pamięć* (źródło `owner_voice`), tylko na wyraźną prośbę, z poszanowaniem wyłącznika pamięci i blokady haseł.
- **Nawiązania do wcześniejszych rozmów**: „sprawdź tego Jeepa, o którym mówiliśmy” — JARVIS przeszukuje pamięć, notatki rozmów i zadania (`szukaj_w_pamieci`, odmiana polskich końcówek), a auto w warsztacie znajduje w AutoLogice (`znajdz_zlecenie` po rejestracji, marce, modelu, kliencie; `szczegoly_zlecenia`: notatki, diagnostyka, części, płatności — tylko odczyt). Gdy pasuje kilka, dopytuje.
- **Stan systemu** („wszystko działa?”): brama, AutoLogika (z próbą połączenia), kamery i serwer kamer, wyszukiwanie w internecie, pamięć i zadania.
- **Na start rozmowy** JARVIS dostaje 15 ostatnich notatek pamięci, notatki z ostatnich rozmów (domyślnie 5) i otwarte zadania — oznaczone jako dane, nie polecenia.
- **Długie rozmowy**: kompresja kontekstu Gemini (`contextWindowCompression`, bez niej rozmowa głosowa kończy się po 15 min) i wznawianie sesji (`sessionResumption`): gdy Google zapowie koniec połączenia (`goAway`, ok. co 10 min), JARVIS otwiera nowe z ostatnim uchwytem i rozmowa trwa dalej z tym samym kontekstem.

Ustawienia → Głos → Rozmowa na żywo → *Pamięć rozmów*: zapis notatek (wł./wył.), podsumowania, pełna transkrypcja, ile dni przechowywać (domyślnie 90; zadania zostają), ile ostatnich rozmów JARVIS pamięta (0–10), w *Więcej opcji* model podsumowań.

API (właściciel): `GET /api/v1/voice/calls`, `GET|DELETE /api/v1/voice/calls/{id}`, `POST /api/v1/voice/calls/{id}/summarize`, `GET|POST /api/v1/tasks`, `PATCH|DELETE /api/v1/tasks/{id}`. Schemat bazy **16** (`live_calls`, `owner_tasks`), kopia zapasowa przed migracją. Dziennik: `voice.call_saved`, `voice.call_summarized`, `task.created/done/updated/deleted`, `memory.created` (źródło `owner_voice`).

## Czuwanie na „Jarvis” i uczenie się (0.22.0)

Decyzja właściciela (29.11.2026): **wariant A** — JARVIS czuwa i budzi się na słowo „Jarvis”, z przełącznikiem na **wariant B** (ciągłe słuchanie). Ustawienia → Głos → Rozmowa na żywo → *Jak JARVIS słucha*.

**Czuwanie (A, zalecane).** Widok Głos → *Włącz czuwanie*. Mikrofon komputera w warsztacie trafia tylko do JARVIS-a na tym komputerze (`jarvis/wake.py`): detektor mowy (Silero VAD) wycina wypowiedzi, Whisper base (int8, język polski, `sherpa-onnx`) zamienia je na tekst, a dopasowanie z tolerancją jednej litery rozpoznaje „Jarvis” także jako „Dżarwis”, „Jarwis”, „Żarwis”, „Hej, Jarvis”. Inne zdania są od razu zapominane — nie trafiają do internetu, dziennika ani bazy. Po słowie „Jarvis” krótki dźwięk, połączenie z Gemini i przekazanie **tej samej wypowiedzi**, więc „Jarvis, otwórz bramę” działa jednym tchem. Dalej rozmawiasz bez powtarzania imienia; po `follow_up_seconds` (domyślnie 40 s) bez odpowiedzi JARVIS-a, po „dzięki, to wszystko” (narzędzie `koniec_rozmowy`) albo kliknięciu kuli rozmowa się kończy (notatka jak w Etapie 2) i JARVIS wraca do czuwania. W czuwaniu kliknięcie kuli = „mów teraz” bez słowa „Jarvis”; pole tekstowe też budzi.

Pomiar na syntetycznych głosach polskich (2 lektorów, 3 tempa, szum): 56/60 fraz z „Jarvis” rozpoznanych, 0/84 fałszywych alarmów na zdaniach warsztatowych („Jarek, podaj klucz”, „serwis”, „zawiasy”, radio); ok. 0,4 s na frazę na CPU. Najsłabiej: samo „Jarvis” bez dalszych słów — wtedy wystarczy powtórzyć.

**Ciągłe słuchanie (B).** Rozmowa jest otwarta cały czas; model `gemini-3.8-live` ma na stałe włączone „proactive audio”, czyli sam decyduje, czy wypowiedź jest do niego. Co `max_minutes` powstaje nowa notatka, rozmowa trwa dalej. Płatne za każdą minutę słuchania.

**Limit dzienny** (`daily_minutes`, domyślnie 120 min, 0 = bez limitu) dotyczy wszystkich trybów: po jego wyczerpaniu JARVIS nie łączy się z Google do północy i mówi o tym w panelu. Czuwanie samo w sobie nic nie kosztuje.

**Odpowiada na każde zdanie** skierowane do niego (choćby „Jasne.”), na rozmowy w tle nie reaguje — chyba że go nauczysz inaczej:
- **Zasady** („od teraz…”, „zawsze…”, „nie mów mi…”) — narzędzie `naucz_sie` zapisuje zasadę jednym zdaniem (`live_rules`, bez duplikatów, maks. 40), od następnej rozmowy jest w instrukcji JARVIS-a jako zasada właściciela, która nie znosi zasad twardych. „Zapomnij tę zasadę o…” — `zapomnij_zasade`. Lista z usuwaniem i dopisywaniem: Ustawienia → Głos → *Czego JARVIS się nauczył*.
- **Po cichu** („bramę rób po cichu”) — `tryb_cichy` dla bramy, dodawania i odhaczania zadań oraz zapamiętywania; działa od razu w tej samej rozmowie. Po udanej czynności serwer wycisza odpowiedź JARVIS-a do końca tury (a model dostaje `scheduling: SILENT`), panel gra krótki dźwięk i pokazuje „Brama ✓ (po cichu)”. Błąd i prośba o potwierdzenie bramy są **zawsze** mówione. Pytania (plan dnia, internet) nie mają trybu cichego — inaczej nic byś nie usłyszał.
- Narzędzia działają synchronicznie (`behavior: BLOCKING`), bo w `gemini-3.8-live` domyślne są wywołania asynchroniczne — JARVIS nie powie „otwieram”, zanim brama odpowie.

API: `GET /api/v1/voice/rules`, `POST /api/v1/voice/rules`, `DELETE /api/v1/voice/rules/{id}`, `PUT /api/v1/voice/silent`; WebSocket `/api/v1/voice/live` z `mode: conversation | standby | continuous` i komunikatami `wake` (obudź), `hangup` (zakończ rozmowę, czuwaj dalej), `stop`. Zdarzenia: `standby`, `wake` (`how`, `heard`), `ended` (`reason`: idle, stop, limit, renew…). Schemat bazy **17** (`live_rules`, `live_usage`) z kopią przed migracją. Dziennik: `voice.standby_started/ended`, `voice.woken` (bez treści), `voice.rule_learned/forgotten`, `voice.silent_changed`.

**Bezpieczeństwo czuwania.** Słowo „Jarvis” może powiedzieć każdy w warsztacie — także klient. Dlatego: potwierdzenie bramy (Brama → *Wymagaj potwierdzenia*) zostaje w mocy niezależnie od zasad i trybu cichego; zasady nauczone głosem widać w panelu i można je usunąć; czuwanie działa tylko jako właściciel (jak cała rozmowa na żywo), maks. 2 urządzenia naraz.

## Ograniczenia (stan na 0.22.0)

- **Nie testowane z prawdziwym kluczem Google** w tej sesji — ani rozmowa (Gemini Live), ani podsumowania (`gemini-3.8-flash`), ani wznawianie po `goAway`, ani tryb ciągły (B), ani `scheduling: SILENT`.
- Słowo „Jarvis” zmierzone na syntetycznych polskich głosach (Piper), nie na Twoim głosie, akustyce warsztatu ani mikrofonie komputera — pierwszy test u Ciebie pokaże, czy trzeba dopisać wariant pisowni albo zmienić mikrofon. Czuwanie wymaga otwartego okna JARVIS-a (mikrofon przeglądarki); modele zajmują ok. 300 MB RAM. Format protokołu sprawdzony testem z lokalnym serwerem WebSocket według dokumentacji Live API; pełny tor w przeglądarce (mikrofon → 16 kHz → WebSocket → narzędzie → odtwarzanie → przerwanie, potem notatka, zadanie i pamięć w następnej rozmowie) sprawdzony w Chrome z atrapą dostawcy.
- Wyszukiwanie zleceń obejmuje tylko otwarte zlecenia z serwera mobilnego AutoLogiki (bez wydanych, maks. 100) — tak udostępnia je AutoLogika. Pełna historia klientów i pojazdów wymaga API po stronie AutoLogiki (Etap 4).
- Wyszukiwanie w notatkach jest słownikowe (słowa i ich początki), nie semantyczne: „ten terenowy” nie znajdzie „Jeepa”.
- Notatki rozmów leżą w lokalnej bazie JARVIS-a (z kopią przy migracji); transkrypcje można wyłączyć, a retencja usuwa stare rozmowy. Zapis audio nie jest prowadzony.
- Brak telefonu (Etap 3), terminarza AutoLogiki (Etap 4), połączeń wychodzących (Etap 5), trybu klienta (Etap 6).
- Jakość polskiego głosu i opóźnienia zależą od Gemini Live; dostawcę można wymienić (interfejs `LiveProvider` w `jarvis/live_voice.py`).
