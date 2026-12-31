# Plan międzyprojektowy JARVIS OS × AutoLogika OS

Źródło: decyzja Andreasa z 2026-12-28 (MASTER PLAN, identyfikatory GPT-xxx i CL-xxx). Plan M0–M8 w `JARVIS_MASTER_PLAN.md` i jego historia pozostają bez zmian. Zadania GPT-xxx są prowadzone w rejestrze AutoLogiki (`ai/workflow-state`, `.ai/agent-status.json`); tutaj są tylko zadania CL-xxx i zależności.

Zasady: autor testuje, drugi agent robi recenzję, GOTOWE dopiero po recenzji. Nieuruchomione = NOT_RUN. Scalanie, wydania i produkcyjna baza: tylko zgoda Andreasa w sesji danego agenta.

## Sprint 1

Właściciel wszystkich zadań: Claude, zastępca i recenzent: ChatGPT. Priorytet P1.

| ID | Zakres plików | Zależy od | Kryterium odbioru | Stan |
|---|---|---|---|---|
| CL-101 | `docs/audits/CL-101-JARVIS-2026-12-28.md` | — | Lista: istnieje / działa z dowodem / brakuje | RECENZJA |
| CL-105 | `jarvis/active_order.py`, `live_tools` w `main.py`, `live_voice.py` | — | „To auto” działa w rozmowie i między rozmowami, wygasa, nie przenosi się między bazami, nic nie zapisuje w AutoLogice | RECENZJA |
| CL-106 | `jarvis/owner_proof.py`, `live_voice.py` | kontrakt GPT-103 | Zapis niemożliwy bez wypowiedzi właściciela po prośbie o potwierdzenie; ponowienie nie wykonuje drugi raz | W TOKU: podpisany dowód gotowy (PR #18); podłączony do rozmowy w `feature/cl-104-glos`; parowanie z AutoLogiką (`jarvis/bridge_link.py`, gałąź `feature/cl-106-parowanie`) do recenzji. Nowe urządzenie zaczyna od potwierdzania przyciskiem w panelu, zapis po samym „tak” właściciel włącza w AutoLogice |
| CL-102 | `jarvis/tool_catalog.py` | kontrakt GPT-103 | Jeden opis narzędzia: schemat argumentów, poziom ryzyka, zakres uprawnień | GOTOWE DO RECENZJI; narzędzia zapisu po GPT-104 |
| CL-103 | `jarvis/bridge.py` | GPT-103, do prób na żywo GPT-102/104 | Testy kontraktu na przykładach z GPT-103, błędy i powtórzenia | GOTOWE DO RECENZJI (PR #19); próby na żywo po GPT-104 |
| CL-104 | `jarvis/intake_draft.py`, `jarvis/intake_flow.py`, `live_voice.py` | CL-103, CL-106 | Przyjęcie auta w kilku krokach, wznowienie po częściowym błędzie, odwołanie w trakcie | W TOKU: szkic (PR #15) i przebieg przyjęcia (gałąź `feature/cl-104-rozmowa`) do recenzji; podłączenie do rozmowy (gałąź `feature/cl-104-glos`) do recenzji; wznawianie i trwały dziennik (gałąź `feature/cl-104-wznawianie`) do recenzji; zostają ustawienia i parowanie |

Gałąź: `feature/cl-1-fundamenty`. Wyniki testów i ograniczenia: wpis w `README.md`.

## Sprinty 2–5

CL-201–207 zależą od odpowiednich GPT-201–206, CL-401–406 od GPT-3xx i GPT-4xx. CL-301–308 nie zależą od AutoLogiki; istniejące sterowniki bramy, palnika i paczka Raspberry są punktem wyjścia. Szczegóły dopisujemy przy starcie sprintu.

| ID | Zakres plików | Zależy od | Kryterium odbioru | Stan |
|---|---|---|---|---|
| CL-301 | `jarvis/gate.py`, `jarvis/live_voice.py` | — | Model nie potwierdza za właściciela; osobny „stop” bez opóźnień; próba z prawdziwą bramą | W TOKU: kod do recenzji (gałąź `feature/cl-301-potwierdzenie-bramy`), brama NOT_RUN |
| CL-303 | `jarvis/mqtt.py`, `jarvis/sensors.py`, `jarvis/sensor_alerts.py`, `frontend/src/features/sensors/` | — | Odczyt czujników przez MQTT; stary i zerwany odczyt nazwany wprost; bez możliwości wysłania; powiadomienie raz, tylko z wyboru właściciela | W TOKU: część 1 (odczyt) i 2 (powiadomienia) do recenzji (gałąź `feature/cl-303-mqtt`), prawdziwy broker, czujniki i telefon NOT_RUN |
| CL-304 | `jarvis/switches.py`, `frontend/src/features/switches/` | — | Włączanie po nazwie z panelu i głosem; stan tylko z odczytu; pytanie tam, gdzie ustawił właściciel; brama i palnik poza listą | W TOKU: kod do recenzji (gałąź `feature/cl-304-urzadzenia`), urządzenia NOT_RUN |
| CL-305 | `jarvis/push.py`, `jarvis/burner.py`, panel powiadomień | — | Alarm palnika dociera na telefon właściciela; błąd wysyłki nie wpływa na monitor | W TOKU: kod do recenzji (gałąź `feature/cl-305-powiadomienia`), telefon NOT_RUN |
| CL-306 | `jarvis/host.py`, `jarvis/db_check.py`, `scripts/rpi/` | — | Start bez opieki po zaniku prądu, uszkodzonej bazie i zawieszeniu; próba na arm64 z systemd | W TOKU: kod do recenzji (gałąź `feature/cl-306-raspberry`), Raspberry NOT_RUN |
| CL-504 | `jarvis/watch.py`, `jarvis/gate.py`, panel powiadomień | — | Otwarta brama i rzeczy włączone po godzinach zgłoszone raz; nieznany stan nigdy nie udaje znanego; nic nie jest przełączane | W TOKU: kod do recenzji (gałąź `feature/cl-504-czujnosc`), urządzenia NOT_RUN |

Decyzje Andreasa z 2026-12-28:

- **CL-301:** naciśnięcie przycisku w trakcie ruchu zatrzymuje bramę. „Jarvis, stop” wysyła impuls od razu, ale tylko gdy brama na pewno jedzie.
- **CL-104 / CL-106 / GPT-104:** przyjęcie auta wolno zapisać po samym „tak” powiedzianym głosem, bez kliknięcia. Kanał `voice` w dowodzie jest więc dozwolony. Nadal obowiązuje: odczytanie podsumowania z `display`, dopiero potem wyraźne „tak” w transkrypcji; cisza i niejasna mowa to brak zgody.
