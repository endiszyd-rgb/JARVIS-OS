## Niewydane — połączenie z AutoLogiką do przyjmowania aut, CL-106 (2026-12-30)

- Ustawienia → AutoLogika → „Połączenie do przyjmowania aut”: wklejasz kod z AutoLogiki i zatwierdzasz tam urządzenie po porównaniu odcisku. Domyślnie nic nie jest połączone, a przyjmowanie aut głosem pozostaje wyłączone.
- Przyjęcie zapisuje przycisk „Zapisz w AutoLogice” w panelu JARVIS-a. Pytanie zostaje w panelu także po końcu rozmowy, najwyżej 5 minut. Samo „tak” wystarcza dopiero po włączeniu tego w AutoLogice.
- Połączenie jest szyfrowane i związane z certyfikatem z kodu. Klucze powstają w JARVIS-ie i go nie opuszczają. Po rozłączeniu JARVIS nie może już nic podpisać, a trwająca rozmowa od razu przestaje czytać dane z AutoLogiki.
- JARVIS sam odbiera zgodę z AutoLogiki, także przy zamkniętych ustawieniach i po ponownym uruchomieniu. Czekanie kończy dopiero wyraźna odmowa AutoLogiki albo „Anuluj”.
- „Nie zapisuj” kliknięte, gdy zapis już trwa, pokazuje prawdziwy wynik zamiast „nic nie zapisano”.
- Adresy spoza sieci prywatnej w kodzie są pomijane, zamiast unieważniać cały kod.
- Klucze połączenia są w bazie zaszyfrowane, więc sama baza ani jej kopia nie wystarczą, by połączyć się z AutoLogiką. Na Windows szyfruje je system dla tego konta, na Raspberry i w Dockerze osobny plik `.link-key` obok bazy, którego kopie nie zawierają. Po przeniesieniu bazy na inny komputer albo odtworzeniu karty trzeba połączyć programy od nowa; panel to powie.
- Gdy komputer z AutoLogiką zmieni adres na inny z tych, które były w kodzie, JARVIS sam go znajdzie. Przy zupełnie nowym adresie trzeba sparować ponownie.

Wykonane kontrole: pytest **1715 PASS / 90 skip** na Windows, w pięciu równoległych częściach (`tests/test_bridge_link.py`, nowe), vitest 253, typecheck, build i `pip check` PASS. Po dołączeniu głównej wersji z CL-504 i CL-303 (2026-12-31): pytest **1797 PASS / 90 skip**, vitest 263, build i `pip check` PASS. Próba obu prawdziwych programów na jednym komputerze i pustej bazie: parowanie przez ekran AutoLogiki, przyjęcie zapisane przyciskiem, powrót połączenia po ponownym uruchomieniu AutoLogiki i po zajętym porcie, odłączenie, drugie parowanie.

Ograniczenia: NOT_RUN przez zaporę między dwoma komputerami, na Raspberry, z prawdziwą bazą warsztatu, Gemini i Siri. Wymaga AutoLogiki z parowaniem (nie ma go w wydaniu 1.1.28). Szyfrowanie kluczy nie chroni przed programem uruchomionym na tym samym koncie Windows ani przed kimś, kto ma całą kartę Raspberry. Po zgubieniu komputera albo karty odłącz JARVIS-a w AutoLogice.

## Niewydane — powiadomienia z czujników, CL-303 część 2 (2026-12-31)

- Ustawienia → Czujniki: przy każdym czujniku można włączyć powiadomienie na telefon: temperatura poniżej albo powyżej granicy, otwarte drzwi, ruch, alarm. Opcjonalnie dopiero po podanym czasie („drzwi otwarte 10 min”) i tylko w podanych godzinach („od 20:00 do 06:00”). Domyślnie wyłączone.
- Osobny wybór: powiadom, gdy czujnik przestanie odpowiadać. Zerwane połączenie z brokerem to jedna wiadomość, a nie osobna dla każdego czujnika. O ciszy JARVIS mówi najwyżej raz na 6 godzin.
- Bez zalewania telefonu: powiadomienie przychodzi raz, a następne dopiero, gdy stan naprawdę minął, i nie wcześniej niż po 15 minutach. Nieaktualna temperatura nie wywołuje powiadomienia o mrozie. Po uśpieniu komputera czas liczy się od nowa.
- Każde powiadomienie zostaje też na liście w widoku Powiadomienia. JARVIS nadal niczego nie wysyła przez MQTT.
- **Poprawki po przeglądzie kodu:** czujnik, który nie wrócił po awarii brokera, jest zgłaszany; czujnik nadający rzadko nie wysyła wiadomości po każdym odczycie; przy drzwiach, ruchu i alarmie powiadomienie o braku odpowiedzi wymaga tematu dostępności, bo bez niego nic by nie dawało.

Wykonane kontrole: pytest **1744 PASS / 90 skip** na Windows, w czterech równoległych częściach (nowe `tests/test_sensor_alerts.py`), vitest 249, typecheck i build PASS. Po poprawkach z przeglądu: testy czujników 63 PASS oraz pełny zestaw na lokalnej gałęzi próbnej łączącej szkice 32, 33 i 34 (pytest **1797 PASS / 90 skip**, vitest 263). Test wieku odczytu nie zależy już od zaokrąglenia zegara na Windows. Ustawienia obejrzane na ekranie komputera i w szerokości telefonu.

Ograniczenia: NOT_RUN na prawdziwym telefonie i z prawdziwymi czujnikami. Po ponownym uruchomieniu JARVIS-a trwający stan zostanie zgłoszony jeszcze raz. Bez prądu, internetu, brokera albo JARVIS-a powiadomienie nie przyjdzie, więc to nie jest system alarmowy.

## Niewydane — czujniki przez MQTT, CL-303 część 1 (2026-12-30)

- Ustawienia → Czujniki: JARVIS odczytuje temperaturę, wilgotność, drzwi i okna, ruch oraz alarmy z brokera MQTT (ESPHome, Zigbee2MQTT, Tasmota). „Zapisz i znajdź czujniki” pokazuje te, które same się ogłosiły; właściciel wybiera, które dodać. Domyślnie wyłączone.
- Odczyty są na Pulpicie i w widoku Warsztat, a głosem: „Jarvis, ile jest stopni na hali?”.
- Tylko odczyt: JARVIS nie umie niczego wysłać przez MQTT, więc żadne ustawienie czujnika nie ruszy urządzenia. Brama i palnik nie korzystają z tych odczytów.
- Stary odczyt, odczyt zapamiętany przez brokera i zerwane połączenie są nazwane wprost, nigdy podane jako stan obecny. Tekst przysłany przez urządzenie nie trafia do rozmowy: liczy się tylko liczba w rozsądnym zakresie albo ustalone słowo.

Wykonane kontrole: pytest **1720 PASS / 90 skip** na Windows, w czterech równoległych częściach (`tests/test_sensors.py`, 33, na atrapie brokera: zerwane połączenie, milczący broker, stary stan, fałszywe urządzenie), vitest 248, typecheck i build PASS. Klient MQTT sprawdzony też z niezależnym brokerem amqtt.

Ograniczenia: NOT_RUN z prawdziwym Mosquitto, ESPHome, Zigbee2MQTT i Gemini. Połączenie z brokerem nie jest szyfrowane, więc tylko w sieci warsztatu. Hasło brokera leży w bazie jak pozostałe ustawienia. Czujniki przeliczane wzorem Home Assistant są pomijane. To nie jest system alarmowy.

## Niewydane — JARVIS sam zwraca uwagę, CL-504 (2026-12-29)

- **Otwarta brama** dłużej niż ustawiony czas, a po godzinach już po 10 minutach. Powiadomienie dodaje, że działa ogrzewanie.
- **Włączone po godzinach:** wybrane światła i urządzenia oraz ogrzewanie. Grzanie na czas jest pomijane, bo samo się skończy.
- **Komputer JARVIS-a:** mało miejsca, przegrzanie, słaby zasilacz, brak kopii.
- Ustawienia: Powiadomienia → JARVIS sam zwróci uwagę. Domyślnie wszystko jest wyłączone. JARVIS sprawdza co 5 minut, mówi raz i niczego sam nie przełącza. Nieudany odczyt nie znaczy ani „otwarte”, ani „zamknięte”.
- Bramy na jeden przycisk JARVIS nie odczytuje sam z siebie, dopóki może jeszcze jechać. Inaczej taki odczyt odebrałby możliwość zatrzymania jej głosem.
- **Poprawka raportu wieczornego i procedury zamykania:** brama bez czujnika miała po wysłaniu „zamknij” stan zapamiętany i raport mówił „Sprawdzone: brama zamknięta”, choć nikt tego nie odczytał. Teraz mówi „Nie wiem, czy brama jest zamknięta”, a w panelu i w rozmowie stan ma dopisek „prawdopodobnie”.

Wykonane kontrole: `pytest -q` **1719 PASS / 77 skip** (`tests/test_watch.py`, 18), vitest 249, typecheck i build PASS, podgląd w Chrome na komputerze i w szerokości telefonu, z symulatorem urządzeń.

Ograniczenia: NOT_RUN z prawdziwą bramą, czujnikiem, światłami, palnikiem i telefonem. Bez czujnika położenia JARVIS nie ostrzeże o otwartej bramie. Zamknięcia i ponownego otwarcia między dwoma sprawdzeniami nie zauważy. Po restarcie trwający problem zgłosi jeszcze raz.

## Niewydane — raport poranny i wieczorny, CL-502 (2026-12-29)

- **Wieczorny** mówi, co zostało włączone, czy brama jest zamknięta i czy ogrzewanie jest wyłączone. Uspokajające „Sprawdzone: …” pojawia się tylko wtedy, gdy każde urządzenie odpowiedziało. Czego JARVIS nie wie, to nazywa.
- **Poranny** mówi, ile aut jest na dziś, po terminie i do odbioru w AutoLogice, jakie są zadania z terminem, alarmy palnika i kłopoty z Raspberry.
- Trafiają do powiadomień i na telefon o ustawionej godzinie (Powiadomienia → Raport poranny i wieczorny). Domyślnie są wyłączone. „Pokaż teraz” i „Jarvis, raport wieczorny” niczego nie wysyłają.
- Po restarcie spóźniony raport przychodzi najwyżej godzinę później. Każdy najwyżej raz dziennie. Bez zegara z sieci raport czeka.
- Raport niczego nie przełącza i nie rusza bramy. Na telefon nie idą nazwiska klientów ani numery rejestracyjne z AutoLogiki; treść własnych zadań jest pokazana.

Wykonane kontrole: `pytest -q` **1700 PASS / 77 skip** (`tests/test_report.py`, 18), vitest 244, typecheck i build PASS, podgląd w Chrome na komputerze i w szerokości telefonu, z symulatorem urządzeń.

Ograniczenia: NOT_RUN z prawdziwym telefonem, urządzeniami, AutoLogiką, Gemini i Siri. Raport nie przyjdzie, gdy Raspberry jest wyłączone albo bez internetu. Urządzenie bez odczytu stanu zawsze będzie na liście „nie znam stanu”.

## Niewydane — otwieranie i zamykanie warsztatu, CL-503 (2026-12-29)

- „Jarvis, zamykamy warsztat” albo przycisk w widoku Warsztat: światła i ogrzewanie wyłączają się naraz. „Otwieramy” włącza światła, a ogrzewanie tylko wtedy, gdy właściciel to ustawi. Listę urządzeń wybiera się na tej samej karcie.
- Najpierw JARVIS podaje to, co się nie udało, i urządzenia wymagające osobnego potwierdzenia. Wolne urządzenie nie wstrzymuje odpowiedzi i nie jest przerywane.
- **Bramy ta funkcja nie rusza.** JARVIS mówi, czy brama jest zamknięta. Zamknięcie to osobne polecenie z osobnym „tak”.
- Gdy przy zamykaniu palnik nie odpowiada, wyłączenie jest ponawiane do skutku, także po wyraźnym błędzie.
- Karta „Czy to przyjęcie się zapisało?” jest teraz także w widoku Warsztat, do którego odsyła JARVIS. Wcześniej była tylko na Pulpicie i w widoku AutoLogika.

Wykonane kontrole: `pytest -q` **1682 PASS / 77 skip** (`tests/test_routine.py`, 14), vitest 239, typecheck i build PASS, podgląd w Chrome na komputerze i w szerokości telefonu, z symulatorem urządzeń.

Ograniczenia: NOT_RUN z prawdziwymi światłami, palnikiem, bramą, Gemini i Siri. Brama jednoprzyciskowa bez czujnika nie podaje stanu, więc JARVIS każe ją sprawdzić. Alarm, okna i kompresor bez sterowania zostają po stronie człowieka.

## Niewydane — wszystkie gotowe zmiany razem, Sprint 1 (2026-12-29)

- Gałąź `integracja/sprint-1` łączy PR #14–#28 w jedną całość. Poza kodem z tych PR-ów są w niej trzy rzeczy:
- **Alarm na telefon** obejmuje też nieudane wyłączenie palnika i niewykonany koniec grzania na czas.
- **Powrót do 0.25.0 nie psuje bramy.** Potwierdzenie działania „stop” jest zapisane osobno. Wcześniej stara wersja nie rozumiała zapisanych ustawień i po cichu przechodziła na symulator bramy.
- Po takim powrocie i zmianie sterownika bramy w starej wersji „stop” trzeba sprawdzić od nowa.

Wykonane kontrole: `pytest -q` **1668 PASS / 77 skip**, vitest 234, typecheck i build PASS. Baza utworzona przez 0.25.0 (brama, palnik, zadania) otwarta w tej wersji, zapisana i otwarta z powrotem w 0.25.0: dane i ustawienia zachowane.

Ograniczenia: takie jak w poszczególnych opisach niżej. NOT_RUN z prawdziwymi urządzeniami, telefonem, Gemini i AutoLogiką. Zapis przyjęcia auta do AutoLogiki pozostaje ukryty do czasu sparowania.

## Niewydane — ogrzewanie: pewne wyłączanie, grzanie na czas, wolne, CL-302 (2026-12-29)

- **Wyłączenie jest ponawiane do skutku**: z harmonogramu także po restarcie JARVIS-a, a ręczne wtedy, gdy nie wiadomo, czy doszło (nie czeka przy tym na zegar z sieci). Wcześniej jedno nieudane polecenie albo restart w tej chwili zostawiały palnik włączony, np. na cały weekend. Spóźnionego włączenia (ponad 3 minuty) JARVIS nadal nie nadrabia. Jeśli po takim nieudanym wyłączeniu palnik grzeje, a według harmonogramu trwa już czas grzania, JARVIS ustawia temperaturę z harmonogramu.
- **Grzanie na czas** (15 minut–12 godzin): „grzej do 20 przez dwie godziny”. Potem wraca poprzednia temperatura albo ogrzewanie się wyłącza. Harmonogram w tym czasie czeka. Koniec jest zapisany przed wysłaniem polecenia, więc przetrwa restart. Palnika wyłączonego w międzyczasie na jego panelu JARVIS nie zapali.
- **Wolne:** „nie grzej do poniedziałku” wstrzymuje włączanie z harmonogramu do 60 dni; wyłączanie działa dalej. Ustawia to właściciel w panelu albo głosem.
- Ręczne polecenie zastępuje to, czego harmonogram jeszcze nie wykonał. Zmieniony harmonogram liczy się od chwili zapisu.

Wykonane kontrole: `pytest -q` **1634 PASS / 77 skip** (`tests/test_heating.py`, 25), vitest 228, typecheck i build PASS, podgląd panelu w Chrome na komputerze i w szerokości telefonu, z symulatorem palnika.

Ograniczenia: NOT_RUN z prawdziwym palnikiem, Gemini i Siri. Koniec grzania na czas i harmonogram wykonuje JARVIS: przy wyłączonym Raspberry palnik trzyma ostatnią nastawę. Gdy wyłączenie nie doszło, a ktoś potem włączył grzanie na panelu palnika, JARVIS po odzyskaniu kontaktu je wyłączy.

## Niewydane — „sprawdziłem” dla niepewnych przyjęć, CL-104 (2026-12-29)

- Gdy połączenie urwie się przy zapisie i AutoLogika nie odpowie, JARVIS nie przyjmuje następnych aut. Teraz właściciel może to sam rozstrzygnąć na Pulpicie albo w widoku Warsztat.
- „Zlecenie jest w AutoLogice”: podyktowany szkic znika, więc auto nie zapisze się drugi raz. „Nie ma go”: szkic zostaje i można go potwierdzić od nowa.
- Odpowiedzieć można dopiero 10 minut po wysłaniu (po restarcie: 10 minut od startu), bo wcześniej spóźniony zapis mógłby jeszcze dotrzeć. Czas nie zależy od zegara komputera.

Wykonane kontrole: `pytest -q` **1621 PASS / 77 skip** (`tests/test_intake_resume.py`, 23), vitest 226, typecheck i build PASS.

Ograniczenia: NOT_RUN z prawdziwą AutoLogiką, Gemini i mikrofonem. Karta pokazuje tylko godzinę wysłania, bo dziennik celowo nie trzyma danych klienta. Do czasu parowania z AutoLogiką karta się nie pojawi.

## Niewydane — kopia bazy na pendrivie, CL-306 (2026-12-29)

- Podłączasz dowolny pendrive do Raspberry i w System → Komputer JARVIS-a raz klikasz „Zapisuj kopie na…”. Od tej chwili kopia powstaje co noc i po każdym podłączeniu tego pendrive'a. Zostaje 14 ostatnich, a inne pliki na nim są nietknięte.
- Pendrive, którego właściciel nie wybrał, jest tylko pokazany na liście. JARVIS go nie otwiera i niczego na nim nie zapisuje.
- Kopia jest sprawdzana przed zapisem i jeszcze raz odczytywana z pendrive'a. Uszkodzona baza na niego nie trafia. Brak miejsca, błąd zapisu i kopia starsza niż 3 dni są w ostrzeżeniach.
- **Nowa karta pamięci:** instalator sam znajduje kopię na podłączonym pendrivie i odtwarza bazę, ustawienia i klucz właściciela.

Wykonane kontrole: `pytest -q` **1617 PASS / 77 skip** (`tests/test_usb_backup.py`, 15; z zastępczym poleceniem `sqlite3`), vitest 221, typecheck i build PASS. Próba na arm64 z systemd (wybór, kopia po kliknięciu i po nocnej, nowa karta) jest w `scripts/rpi_ci_check.sh`, krok 6: PASS na 3620d3d. Testy Windows wykryły tam brak `os.O_NONBLOCK`; po poprawce PASS na 8c91b9f.

Ograniczenia: NOT_RUN z prawdziwym pendrive'em i fizycznym Raspberry Pi; wykrycie podłączenia (udev) nie jest sprawdzone. Kopia na pendrivie nie jest szyfrowana i zawiera klucze JARVIS-a. Formaty: FAT32, exFAT, ext4.

## Niewydane — Raspberry Pi bez opieki, CL-306 (2026-12-29)

- **Po zaniku prądu:** Raspberry nie ma własnego zegara, więc harmonogram ogrzewania czeka, aż zegar ustawi się z sieci. Bez sieci harmonogram nie ruszy; ogrzewanie włączysz ręcznie.
- **Uszkodzona baza:** przed startem JARVIS sprawdza bazę i w razie prawdziwego uszkodzenia przywraca najnowszą dobrą kopię. Uszkodzony plik zostaje w folderze kopii, a właściciel dostaje powiadomienie. Bez dobrej kopii niczego nie zmienia.
- **Zawieszenie:** gdy program nie odpowiada przez 3 minuty, systemd uruchamia go ponownie. Po powrocie do starszej wersji ten nadzór się nie włącza.
- **Nieudane starty:** JARVIS próbuje co 10 s bez końca. Wcześniej poddawał się po 10 próbach.
- **System → Komputer JARVIS-a** i „Jarvis, stan systemu”: wolne miejsce, temperatura, za niskie napięcie zasilacza, zegar i ostatnia nocna kopia.

Wykonane kontrole: `pytest -q` **1600 PASS / 79 skip** (`tests/test_host.py`, 27), vitest 219, typecheck i build PASS. Próba na arm64 z systemd na GitHubie (zawieszenie, uszkodzona baza, aktualizacja, powrót): PASS na pierwszej wersji tej zmiany.

Ograniczenia: NOT_RUN na fizycznym Raspberry Pi. Przywrócona kopia jest z ostatniej nocy, więc późniejsze zadania i notatki przepadają. Kopie leżą na tej samej karcie; kopia poza kartą to osobna zmiana wyżej.

## Niewydane — światła, gniazdka i komputery, CL-304 (2026-12-29)

- Ustawienia → Urządzenia: właściciel dodaje światła, gniazdka, komputery i inne włączniki po nazwie. Połączenia: Setti/Tuya w sieci lokalnej (z wyszukiwaniem i pobraniem klucza), adres HTTP (Shelly, Tasmota, ESP32) i Home Assistant. Przyciski są na Pulpicie i w widoku Warsztat.
- Głosem i przez Siri: „zgaś światło w biurze”, „włącz wszystkie światła”, „co jest włączone”. Gdy nazwa pasuje do kilku urządzeń, JARVIS pyta.
- JARVIS podaje stan odczytany z urządzenia. Gdy go nie zna, mówi tylko, że wysłał polecenie.
- Przycisk zasilania komputera (jeden sygnał włącza i wyłącza) jest naciskany tylko przy znanym, przeciwnym stanie i nie częściej niż co 20 s.
- „Pytaj przed włączeniem/wyłączeniem” wymaga „tak” właściciela w rozmowie albo kliknięcia w panelu. Przez Siri takiego urządzenia nie da się przełączyć. Bramy i palnika nie można dodać jako zwykłego włącznika.

Wykonane kontrole: `pytest -q` **1567 PASS / 78 skip** (`tests/test_switches.py`, 40), vitest 216, typecheck i build PASS, podgląd panelu w Chrome na komputerze i w szerokości telefonu.

Ograniczenia: NOT_RUN z prawdziwym urządzeniem Setti/Tuya, Shelly, Home Assistant, komputerem, Gemini i Siri. Bez ściemniania, scen i harmonogramu. Lista dla głosu odświeża się przy następnej rozmowie.

## Niewydane — wznawianie przyjęcia i trwały dziennik, CL-104 (2026-12-29)

- Niedokończone przyjęcie czeka 2 godziny na następną rozmowę tego samego właściciela. JARVIS raz pyta, czy je dokończyć, i nie miesza go z nowo dyktowanym autem. Podsumowanie trzeba potwierdzić od nowa.
- Wysłane operacje o nieznanym wyniku zostają w bazie JARVIS-a (`jarvis/intake_journal.py`), więc blokada dubla działa także po restarcie. Zapisane są tylko identyfikatory i skrót, bez danych klienta. Nieczytelny wpis zatrzymuje zapis.
- Zakończenie rozmowy czeka na trwający zapis. Spóźnione „tak” po jej końcu niczego nie zapisuje.
- Nadal ukryte do czasu parowania z AutoLogiką.

Wykonane kontrole: `pytest -q` **1529 PASS / 78 skip**, w tym `tests/test_intake_resume.py` (19).

Ograniczenia: NOT_RUN z Gemini, mikrofonem i prawdziwym Bridge. Odłożone szkice są tylko w pamięci: restart JARVIS-a je usuwa. Przyjęcia wysłanego z nieznanym wynikiem nie da się wznowić w innej rozmowie; jeśli się nie zapisało, trzeba je podyktować od nowa.

## Niewydane — przyjęcie auta w rozmowie głosowej, CL-104 (2026-12-29)

- Nowe narzędzie `przyjecie_auta`: model przekazuje dyktowane dane, zadaje pytania i czyta podsumowanie. Zapisać może tylko wyraźne „tak” właściciela na ostatnio odczytane pytanie. Kontrola „tak” z bramy jest teraz wspólna: „tak” dla bramy nie zapisze auta i odwrotnie.
- Model nie dostaje dowodu ani identyfikatora pytania i nie ma argumentu, którym mógłby potwierdzić. Poprawka wysłana razem z „zapisz” jest najpierw czytana. Powtórzone „zapisz” podaje wynik i nie zapisuje drugi raz.
- Narzędzie działa tylko w rozmowie na żywo w panelu, nie przez Siri ani telefon. **Bez sparowanej AutoLogiki model go nie widzi**, a parowania jeszcze nie ma, więc w programie nic się na razie nie zmienia.

Wykonane kontrole: `pytest -q` **1510 PASS / 78 skip**, w tym `tests/test_intake_voice.py` (20) przez prawdziwy WebSocket JARVIS-a, z udawanym modelem i atrapą AutoLogiki.

Ograniczenia: NOT_RUN z Gemini, mikrofonem i prawdziwym Bridge. JARVIS nie sprawdza, czy model przeczytał podsumowanie słowo w słowo.

## Niewydane — przyjęcie auta do AutoLogiki krok po kroku, CL-104 (2026-12-29)

- `jarvis/intake_flow.py` łączy szkic przyjęcia, klienta Bridge i podpisane potwierdzenie. Szuka auta i klienta w bazie, wybiera pierwsze wolne stanowisko, czyta podsumowanie i zapisuje dopiero po „tak” właściciela na to konkretne pytanie.
- Kilku podobnych klientów, inne auto pod tą rejestracją albo auto przypisane do kogoś innego to pytanie do właściciela, nigdy domysł. Każda poprawka unieważnia wcześniejsze pytanie.
- „Zapisano” wynika tylko z potwierdzenia AutoLogiki. Gdy wynik jest nieznany, następne przyjęcie czeka na wyjaśnienie, także w kolejnej rozmowie. Dziennik takich operacji nie zawiera danych klienta.
- Brakuje jeszcze ustawień i parowania.

Wykonane kontrole: `pytest -q` **1486 PASS / 78 skip**, w tym `tests/test_intake_flow.py` (41) na atrapie sprawdzającej każde żądanie i odpowiedź kontraktem.

Ograniczenia: NOT_RUN z prawdziwym Bridge, bazą AutoLogiki i głosem. Po zmianie bazy AutoLogiki w trakcie nieznanego wyniku JARVIS blokuje kolejne przyjęcia, dopóki właściciel nie sprawdzi AutoLogiki.

## Niewydane — jeden opis narzędzi głosowych, CL-102 (2026-12-28)

- `jarvis/tool_catalog.py`: nazwa, argumenty, poziom ryzyka (odczyt, rozmowa, notatki, ruch w warsztacie), wymagane potwierdzenie, tryb cichy i dostępność w Siri są zapisane raz. Wcześniej te same listy były w czterech miejscach.
- Argumenty od modelu są sprawdzane przed wykonaniem. Polecenie zmieniające coś z nieznanym argumentem („wyłącz grzanie w biurze”) jest odrzucane, a nie wykonywane częściowo. Zatrzymania bramy zbędny argument nie blokuje.
- Błąd w opisie narzędzia albo brak jego obsługi zatrzymuje program lub rozmowę zamiast osłabiać zasadę.

Wykonane kontrole: `pytest -q` **1292 PASS / 78 skip**; opis narzędzi dla modelu identyczny z poprzednim poza kolejnością jednej listy.

Ograniczenia: NOT_RUN z prawdziwym modelem Google. Zapisu do AutoLogiki tu nie ma; dojdzie po GPT-104 razem z dowodem właściciela.

## Niewydane — brama: potwierdzenie i „stop”, część CL-301 (2026-12-28)

- **Model nie potwierdzi ruchu bramy sam.** Samo `potwierdzone=true` nie jest dowodem. Ruch wymaga otwartego pytania o tę samą akcję, zadanego w poprzedniej turze, i wyraźnego „tak” właściciela w transkrypcji. Cisza, hałas, niejasna mowa i „nie” w tym samym zdaniu oznaczają brak zgody; JARVIS pyta wtedy ponownie. Jedno „tak” to jeden ruch.
- **„Stop” bez pytania i bez przerwy** działa tylko po zaznaczeniu w *Ustawienia → Brama* „Stop ma osobny sygnał, sprawdzony na bramie”. Różne adresy lub nazwy tego nie dowodzą. Domyślnie wyłączone. Zmiana urządzenia lub sygnałów kasuje zaznaczenie. „Tak”, które przerywa pytanie, liczy się także wtedy, gdy Gemini przyśle je w jednej wiadomości z przerwaniem. „Stop” na przycisku ruchu nigdy nie jest tak traktowany.
- **„Stop” na bramie z jednym przyciskiem** (decyzja właściciela z 2026-12-28: naciśnięcie w trakcie ruchu zatrzymuje bramę). JARVIS od razu wysyła impuls, bez pytania i bez przerwy, ale tylko gdy sam uruchomił bramę z położenia krańcowego i minęło mniej niż 80% ustawionego „czasu ruchu”. W każdym innym przypadku odmawia i mówi dlaczego, bo ten sam impuls uruchomiłby stojącą bramę. Drugie „stop” nic nie wysyła. Po starcie JARVIS-a, błędzie sterownika i zmianie ustawień bramy pierwszy przejazd musi się skończyć, zanim „stop” zacznie działać, bo wcześniej nie wiadomo, skąd brama ruszyła.

Wykonane kontrole: `pytest -q` **1264 PASS / 78 skip** (`tests/test_gate_confirmation.py`, 52), vitest, typecheck i build PASS.

Ograniczenia: NOT_RUN z prawdziwą bramą i Gemini. Zgoda zależy od transkrypcji Gemini (do 1,5 s oczekiwania), więc w hałasie JARVIS może zapytać drugi raz. To nie jest rozpoznanie głosu właściciela. „Stop” czeka na polecenie właśnie wysyłane do sterownika (do limitu czasu sterownika, kilkanaście sekund). Do awaryjnego zatrzymania służy pilot lub przycisk. „Czas ruchu” trzeba ustawić na prawdziwy czas otwierania (domyślnie 15 s), bo za długi pozwoliłby uruchomić bramę, która już stanęła. JARVIS nie widzi, że ktoś zatrzymał ją pilotem.

## Niewydane — klient AutoLogika Bridge, CL-103 (2026-12-28)

- `jarvis/bridge.py`: klient API Bridge v1 według kontraktu GPT-103 (kopia zatwierdzonego OpenAPI: `docs/contracts/bridge-v1.openapi.json`, commit `06d6182`). Rozpoznanie właściwego warsztatu, wyszukiwanie klienta i auta, stanowiska, wolny termin, podgląd przyjęcia, zapis i sprawdzenie wyniku.
- „Zapisane” wynika wyłącznie z odczytanego potwierdzenia zgodnego z operacją, treścią, warsztatem i stanem bazy. Po utraconej odpowiedzi klient pyta o wynik tej samej operacji i nie wysyła jej drugi raz; gdy nie da się go ustalić, zwraca „nie wiadomo”.
- Podgląd jest odrzucany, jeśli skrót, plan albo tekst do odczytania różni się od podanych danych. Klucz urządzenia i dowód nie trafiają do błędów. Bez szyfrowania łączy się tylko z tym samym komputerem albo w trybie laboratoryjnym.
- **Niepodłączone**: brak ustawień, parowania i narzędzia dla modelu. Dotychczasowe połączenie tylko do odczytu działa bez zmian.

Wykonane kontrole: `pytest -q` **1275 PASS / 78 skip**, w tym `tests/test_bridge.py` (67): atrapa serwera sprawdza każde żądanie i odpowiedź schematem z kontraktu oraz podpis dowodu.

Ograniczenia: NOT_RUN z prawdziwym Bridge (GPT-102/GPT-104 jeszcze nie istnieją). Atrapa nie sprawdza transakcji ani bazy AutoLogiki. Przypięcie certyfikatu przy parowaniu do zrobienia.

## Niewydane — podpisane potwierdzenie właściciela, część CL-106 (2026-12-28)

- `jarvis/owner_proof.py`: wystawianie i wzorcowe sprawdzanie dowodu potwierdzenia według kontraktu GPT-103 (Ed25519, ważność do 60 s, związany z operacją, treścią, warsztatem, sesją i turą). `docs/contracts/owner-proof-vectors.json`: syntetyczne przykłady dla strony AutoLogiki.
- **Niepodłączone do rozmowy ani do AutoLogiki.** Model nie ma narzędzia ani parametru na dowód.

- Dowód nie żyje dłużej niż podgląd, bo AutoLogika taki odrzuca.
- Bez jawnej polityki serwera przyjmowany jest tylko kanał `panel`. Właściciel zgodził się 2026-12-28 na zapis przyjęcia po „tak” głosem, więc GPT-104 ma włączyć `voice` świadomie, dla przyjęcia.

Wykonane kontrole: `tests/test_owner_proof.py` **37 PASS**, w tym zgodność podpisów z modułem `crypto` w Node. Pełny `pytest` uruchamia CI.

Ograniczenia: dowód chroni przed modelem i skradzionym kluczem urządzenia, nie przed przejętym serwerem JARVIS. „Tak” głosem potwierdza wypowiedź, nie tożsamość. Brak jeszcze przechowywania klucza i parowania.

## Niewydane — szkic przyjęcia auta, część CL-104 (2026-12-28)

- `jarvis/intake_draft.py`: dane przyjęcia zbierane w kilku wypowiedziach (klient, telefon, auto, rejestracja lub VIN, przebieg, usterka, termin). Każde pole jest sprawdzane, a odrzucona poprawka kasuje starą wartość, bo właściciel właśnie uznał ją za błędną.
- Każda poprawka zmienia odcisk szkicu, więc potwierdzenie starszej wersji nie zadziała. Niedokończony szkic przejmuje dokładnie jedna późniejsza rozmowa tego samego konta, przez 2 godziny; poprzednia nie może go już zmienić ani odłożyć drugi raz. Godzina, która przy zmianie czasu wypada dwa razy, jest odrzucana.
- **Narzędzie nie jest jeszcze dostępne w rozmowie.** Zapis wymaga kontraktu Bridge 2.0 (GPT-103) i potwierdzeń (CL-106).

Wykonane kontrole: `pytest -q` **1208 PASS / 78 skip** (nowe `tests/test_intake_draft.py`, 40). Panel bez zmian, nie testowany ponownie.

Ograniczenia: szkice są tylko w pamięci, znikają po restarcie i same po 2 godzinach. Rozpoznawanie mowy, prawdziwy Gemini i AutoLogika: NOT_RUN.
## Niewydane — alarmy ogrzewania na telefon, część CL-305 (2026-12-28)

- **Powiadomienia na telefon** (`jarvis/push.py`): awaria palnika, brak kontaktu z palnikiem i niewykonany harmonogram. *Powiadomienia → Alarmy na telefon → Włącz na tym urządzeniu*, potem *Wyślij próbę*. Do 10 urządzeń właściciela.
- Standard Web Push, bez konta i bez opłat. Treść jest szyfrowana dla konkretnego telefonu, a JARVIS łączy się tylko z sieciami powiadomień Apple, Google, Mozilla i Microsoft. Adres i klucze urządzenia nie wracają do panelu ani do dziennika.
- Nieudane wysłanie jest ponawiane trzy razy, a rejestracja telefonu sprawdzana przed każdą próbą: usunięty telefon nie dostaje już nic, z wyjątkiem żądania będącego w drodze. Wypisane urządzenie znika z listy. Błąd powiadomień nie zatrzymuje monitora palnika.
- `push-worker.js` tylko pokazuje powiadomienie i otwiera właściwy ekran. Nie przechowuje panelu offline.

Wykonane kontrole: `pytest -q` **1201 PASS / 78 skip** (nowe `tests/test_push.py`; szyfrowanie zgodne z przykładem z RFC 8291), vitest **216 PASS**, typecheck i build PASS. Chrome 390 px: ekran bez błędów, `push-worker.js` się rejestruje.

Po recenzji: usunięte urządzenie nie dostaje już żadnej nowej próby, adres telefonu nie trafia do logów, a włączanie działa też pod adresem `/control` bez ukośnika. Po próbie połączenia gałęzi: `push` ma w `main.py` osobny import, żeby gałąź łączyła się w kodzie bez konfliktu z CL-102 (bez zmiany działania).

Ograniczenia: **NOT_RUN na prawdziwym telefonie i z prawdziwą siecią powiadomień.** Potrzebny adres https (np. Tailscale), a na iPhonie ikona JARVIS-a na ekranie początkowym. Gdy warsztat nie ma internetu albo Raspberry nie działa, alarm nie wyjdzie. Bezpieczeństwo palnika od powiadomień nie zależy.

## Niewydane — audyt CL-101 i pamięć aktualnego zlecenia CL-105 (2026-12-28)

- **CL-105 „to auto”** (`jarvis/active_order.py`): JARVIS pamięta zlecenie AutoLogiki, o którym mowa, w rozmowie na żywo, przez telefon i w Siri. Ustawia je jednoznaczne wyszukanie, otwarcie szczegółów albo „pracuję teraz przy…”. `szczegoly_zlecenia` działa bez numeru, nowe narzędzie `aktualne_zlecenie` (pokaż / ustaw / wyczyść).
- Każda rozmowa ma własne wskazanie, więc dwa urządzenia sobie nie przeszkadzają. Nowa rozmowa przejmuje ostatnie zlecenie raz, na starcie, i oznacza je jako „z poprzedniej rozmowy”. Zapisany jest tylko numer, auto i rejestracja, na 4 godziny; stan jest zawsze czytany na nowo. Wskazanie znika po wydaniu auta, po zmianie połączenia z AutoLogiką (także w trakcie odpowiedzi) i gdy nowe auto nie zostało jednoznacznie znalezione albo odczytane. Odpowiedź AutoLogiki, która przyszła po zmianie połączenia, jest odrzucana, a numer zlecenia nigdy nie jest wysyłany do innego połączenia niż to, z którego pochodzi. Bez zmiany schematu bazy (19) i bez zapisów do AutoLogiki.
- **Przerwane polecenie nie wykona się dwa razy** (`live_voice.Session`): użytkownicy Gemini Live zgłaszają, że `gemini-3.8-live` po przerwaniu potrafi zgubić wynik i wydać to samo polecenie z nowym numerem ([186229](https://discuss.ai.google.dev/t/186229), [196216](https://discuss.ai.google.dev/t/196216)). Przy bramie jednoprzyciskowej byłby to drugi impuls. Powtórka dostaje teraz jednorazowo pierwszy wynik, kolejna prośba wykonuje się normalnie. „Stop” i odczyt stanu nigdy nie są wstrzymywane.
- **CL-101**: audyt `docs/audits/CL-101-JARVIS-2026-12-28.md` i `docs/PLAN-MIEDZYPROJEKTOWY.md`.

Wykonane kontrole: `pytest -q` **1212 PASS / 78 skip** (nowe `tests/test_active_order.py`, 49, i `tests/test_live_interruption.py`, 27), zgodność pakietów PASS, `node --check jarvis/app.js` PASS, vitest PASS, typecheck i build PASS.

Ograniczenia: NOT_RUN z prawdziwym kluczem Google, telefonem i prawdziwą AutoLogiką. Wersja programu bez zmian, wydanie wymaga zgody właściciela.

## 0.25.0 — Ogrzewanie: palnik warsztatu w JARVIS-ie (2026-12-01)

- **Podział ról (decyzja właściciela)**: sterownik palnika (ESP32) zostaje automatem palnikowym — rozruch, czujnik płomienia, limity, regulacja, sprzętowa pętla STB i presostatu, kasowanie awarii tylko na jego panelu; bez JARVIS-a pracuje według ostatniej nastawy. JARVIS na Raspberry Pi jest jego panelem, harmonogramem, pamięcią i głosem. Pomysł „ESP tylko przełącza przekaźniki na polecenie z Raspberry” odrzucony: zawieszenie Linuksa albo przerwa Wi-Fi przy zaniku płomienia nie może trzymać otwartego oleju. **Firmware palnika bez zmian** — JARVIS używa jego API: `GET /api/state` i `POST /api/heat` (token Bearer, 5–28 °C, dojście w minutach).
- **`jarvis/burner.py`**: konfiguracja (adres tylko w sieci lokalnej, token maskowany, odczyt co N s, próg alarmu braku kontaktu, domyślne dojście, harmonogram tygodniowy do 24 wpisów), odczyt i normalizacja stanu (brak czujnika `-999` → brak wartości), wysyłanie polecenia z czytelnymi błędami (zły token, palnik zajęty, brak odpowiedzi), **monitor w tle**: stan co kilka sekund, historia co minutę (30 dni, do 720 punktów na wykres), zdarzenia (polecenia, harmonogram, awaria, skasowanie awarii, brak i powrót kontaktu), harmonogram wykonywany raz w oknie 3 min (bez nadrabiania po restarcie).
- **API**: `GET/PUT /api/v1/config/burner`, `POST /api/v1/config/burner/test` (właściciel); `GET /api/v1/heating`, `POST /api/v1/heating/heat`, `GET /api/v1/heating/history`, `POST /api/v1/heating/alarms/ack` (nowy zakres `heating:control` — właściciel i rola *operator*). Schemat bazy **19** (`burner_history`, `burner_events`) z kopią przed migracją.
- **Głos**: narzędzie `ogrzewanie` (stan / ustaw / wyłącz) w rozmowie na żywo, przez telefon i w Siri z pełnym asystentem; odpowiedź ze stanem palnika po poleceniu; „po cichu” możliwe; `stan_systemu` mówi o ogrzewaniu; alarm palnika trafia do danych na początek rozmowy („powiedz o nim na początku”).
- **Panel** *Ogrzewanie* (menu „Na co dzień”): temperatura w warsztacie, stan, moc, misa, komora, olej, płomień/nadmuch/STB, zadana co 0,5 °C, dojście, *Grzej do…* / *Wyłącz ogrzewanie* (wyłączone przy braku kontaktu), wykres 24 h (SVG, bez biblioteki), zdarzenia, czerwony pasek alarmu z podpowiedzią kasowania na palniku. *Ustawienia → Ogrzewanie*: adres, token, progi, harmonogram z dniami tygodnia, *Sprawdź połączenie*. Instrukcja: `docs/OGRZEWANIE.md` (także w paczce Raspberry).

Wykonane kontrole: `.venv/bin/python -m pytest -q` **1137 PASS / 77 skip** (nowe `tests/test_heating.py`, 11: konfiguracja maskowana i walidowana — adres publiczny, ze ścieżką albo z loginem odrzucony, token wymagany przed włączeniem i nienadpisywany maską, token nie trafia do audytu; odczyt, zaokrąglenie do 0,5 °C, dojście, wyłączenie, odrzucenie 35/4 °C, 900 min i `"yes"` zamiast `true`; zły token i brak odpowiedzi po polsku; awaria bez duplikatów, zamknięcie alarmu po skasowaniu na palniku, brak kontaktu dopiero po progu, powrót kontaktu; historia co minutę i przycinanie po 30 dniach; harmonogram raz w oknie, bez nadrabiania, dni tygodnia, następny wpis; harmonogram w monitorze; operator steruje, ale nie konfiguruje; Siri z pełnym asystentem: „ustaw 19 w pół godziny” → polecenie do palnika, 40 °C odrzucone; domyślnie wyłączone, klucz właściciela nie działa zdalnie; migracja 18→19 z kopią), `pip check` PASS, `node --check jarvis/app.js` PASS, vitest **210 PASS** (nowe: panel z nastawą i dojściem, awaria z podpowiedzią i ukrywaniem, brak podłączenia i brak kontaktu, ustawienia z tokenem i harmonogramem), typecheck/build PASS. **Prawdziwy serwer** (uvicorn + symulator API palnika na osobnym porcie, monitor w tle co 3 s): odczyt, polecenie 19 °C/45 min, awaria → alarm, zatrzymanie palnika → „brak kontaktu” po progu, powrót kontaktu i skasowanie awarii, historia. **Chrome headless**: panel 1280 px i 390 px, ustawienia — bez błędów na stronie. Poprawka CI z 0.24.0: w workflow Raspberry wypisanie wersji glibc (`ldd --version | head -1` przy `pipefail`) potrafiło skończyć krok kodem 141 (SIGPIPE) mimo działającego JARVIS-a — teraz `sed -n 1p`. Testy znalazły i poprawiły: `"yes"` włączało ogrzewanie (teraz ścisły typ), „Ukryj” oznaczało też zwykłe zdarzenia, głos odpowiadał stanem sprzed polecenia, opis awarii mówił o nastawie.

Ograniczenia: **nie sprawdzone z prawdziwym sterownikiem palnika** (symulator zgodny z jego API z instrukcji palnika). Alarmy tylko w panelu i rozmowie — bez powiadomień push/SMS. Harmonogram działa, gdy działa JARVIS; palnik bez JARVIS-a trzyma ostatnią nastawę. Wpis zakresu w `AGENTS.md` zostawiony właścicielowi.

## 0.24.0 — JARVIS na Raspberry Pi: działa całą dobę, także przy wyłączonym komputerze (2026-11-29)

- **Paczka dla Raspberry Pi** `jarvis-os-0.24.0-rpi-aarch64.tar.gz` (`scripts/build_rpi_package.py`): JARVIS z panelem, własny Python 3.12 (python-build-standalone — Raspberry Pi OS ma 3.11/3.13, a 3.13 nie ma `audioop`), wszystkie 60 bibliotek jako gotowe koła arm64 (nic nie kompiluje się na Raspberry, instalacja nie pobiera bibliotek z internetu) i go2rtc arm64 do kamer. Python i go2rtc sprawdzane SHA-256 publikowanym przez GitHuba. Budowa i test w `.github/workflows/rpi-package.yml` na natywnym runnerze arm64 (ręcznie, przy PR zmieniającym paczkę, przy tagu `v*` — dołączana do wydania).
- **`sudo ./install.sh`** (`scripts/rpi/install.sh`): ffmpeg/sqlite3 z apt tylko gdy brakuje, użytkownik systemowy `jarvis`, program w `/opt/jarvis-os/releases/<wersja>` z dowiązaniami `current`/`previous` (3 ostatnie wersje), dane w `/var/lib/jarvis`, ustawienia `/etc/jarvis/jarvis.env` (640, nowy klucz właściciela wypisany raz), `JARVIS_REMOTE_ACCESS=true`. Ponowne uruchomienie z nową paczką = aktualizacja z kopią bazy; `--rollback` wraca do poprzedniej wersji, `--status` pokazuje wersję, usługę i kopie.
- **Przeniesienie z komputera**: `--import-db jarvis.db --import-env .env` — oba pliki sprawdzane przed jakąkolwiek zmianą (integralność SQLite, tabele JARVIS-a, brak niepustego `-wal`, klucz w `.env`), kopia dotychczasowej bazy, z `.env` przechodzi klucz właściciela i ustawienia integracji (BOM i końce linii z Windows obsłużone), ścieżki Windows nie.
- **systemd**: `jarvis.service` — start przy włączeniu, `Restart=always` (z limitem pętli po złej aktualizacji), tylko 127.0.0.1, użytkownik `jarvis`, zapis wyłącznie do `/var/lib/jarvis`, ograniczenia jądra/urządzeń/przestrzeni nazw (`systemd-analyze security`: 7.8 → 2.9); `jarvis-backup.timer` + `backup.sh` — co noc 03:15 spójna kopia (`.backup`, jeden plik, prawa 600, sprawdzenie integralności), 14 ostatnich.
- **Instrukcja** `docs/RASPBERRY-PI.md` (w paczce jako `START-HERE.md`): karta i Raspberry Pi OS Lite 64-bit, instalacja przez `scp`/`ssh`, przeniesienie danych, Tailscale (Serve dla panelu i Siri, Funnel tylko dla Twilio), pierwsze logowanie (konto z 2FA albo tunel `ssh -L` z kluczem właściciela), nowe adresy dla skrótu Siri, Twilio i AutoLogiki, obsługa i przywracanie kopii.
- Decyzja w `docs/DECISIONS.md`; M8.3 w planie głównym IN_PROGRESS. Wersja 0.24.0 także w instalatorze Windows (bez zmian funkcji na Windows).

Wykonane kontrole: `.venv/bin/python -m pytest -q` **1126 PASS / 77 skip** (nowe `tests/test_rpi_package.py`, 10: wersja i wzorce plików dla arm64, odmowa pobrania bez sumy SHA-256, bezpieczne rozpakowanie (`../` odrzucone), składnia i prawa skryptów, prywatne ustawienia i nasłuch lokalny, brak niepodstawionych `@…@`, `systemd-analyze verify`, kopia nocna jako jeden plik 600 z rotacją, brak bazy = nic), `pip check` PASS, `node --check jarvis/app.js` PASS, vitest **206 PASS**, build panelu PASS; **lokalny scenariusz na zbudowanej paczce** (x86_64, lokalny Python i atrapa go2rtc, bez systemd): instalacja na czysto → serwer jako `jarvis` komendą z `jarvis.service` → `/ready` i `/health` OK, panel 200 (ok. 100 MB pamięci); plik niebędący bazą odrzucony bez zmian; import bazy i `.env` z Windows (BOM, CRLF) — zadanie z „komputera” widoczne, zadanie tylko z Raspberry zastąpione, klucz właściciela z Windows działa, ścieżki Windows pominięte; aktualizacja z kopią bazy; `--rollback`; rotacja kopii; 3 wersje zostają. Znalezione i poprawione w tym teście: zła baza przerywała skrypt bez komunikatu i po skopiowaniu programu, kopia „przed aktualizacją” robiona z już zaimportowanej bazy, kopie z plikami `-wal/-shm` i prawami 644. **GitHub Actions na arm64 (`ubuntu-24.04-arm`, aarch64)**: paczka zbudowana (97 MB, SHA-256 `8598ec50…9893`, go2rtc 1.9.14 linux/arm64 i Python sprawdzone sumami z GitHuba); start na **Debianie bookworm (glibc 2.36) i trixie (glibc 2.41)** — podstawach Raspberry Pi OS — `/ready`, `/health` 0.24.0, go2rtc startuje; **pełna instalacja z systemd** (`scripts/rpi_ci_check.sh`): usługa włączona i aktywna jako `jarvis` na 127.0.0.1, panel 200, restart po `kill -9`, kopia z `jarvis-backup.service` (600, integralność OK), import bazy i `.env` z Windows, zła baza odrzucona, aktualizacja z kopią, powrót do poprzedniej wersji — wszystko PASS. Poprawka po CI: testy paczki na Windows (kodowanie przy odczycie, skrypty bash pomijane na Windows) i `.gitattributes` wymuszające LF w skryptach Raspberry.

Ograniczenia: **nie sprawdzone na fizycznym Raspberry Pi 3B+**, z Tailscale ani z Twoją bazą z komputera. Czuwanie na „Jarvis” nie działa na Raspberry (Whisper za ciężki dla 3B+) — w warsztacie rozmowa z przycisku, poza nim telefon/Siri; komputer jako „ucho” Raspberry to następny krok. AutoLogika dalej przez serwer mobilny na komputerze w sieci warsztatu (gdy jest wyłączony, JARVIS nie widzi zleceń); odczyt prosto z Supabase wymaga od Ciebie dostępu tylko do odczytu. Podgląd kamer na 3B+ może być wolniejszy. Tailscale instalujesz i włączasz sam. Wpis zakresu w `AGENTS.md` zostawiony właścicielowi.

## 0.23.0 — JARVIS w słuchawkach: Siri z pełnym asystentem i dzwonienie do JARVIS-a (2026-11-29)

- **A — Siri / AirPods z pełnym JARVIS-em**: nowa opcja klucza telefonu **pełny asystent** (*Moje konto → Telefon i Siri*, przy dodawaniu albo przełącznikiem przy telefonie; tylko konto właściciela, zakres `assistant:use`, stare klucze mają ją wyłączoną). Pytanie ze skrótu „Jarvis” trafia wtedy do agenta (`jarvis/text_agent.py`): Gemini `gemini-3.8-flash` tym samym kluczem Google co rozmowa na żywo, z wywołaniami tych samych narzędzi — zadania, pamięć, notatki rozmów, zlecenia AutoLogiki (odczyt), nauczone zasady, pytania z internetu (maks. 5 kroków, 25 s), odpowiedź 1–3 zdaniami do przeczytania przez Siri. Wątek z telefonu pamiętany 15 minut i zapisywany jako jedna notatka w *Historii rozmów* (kanał „siri”). „Brama” i „tak” nadal idą ścieżką deterministyczną, nigdy przez model; bez klucza Google — odpowiedzi z internetu jak dotąd. Skrót na iPhonie bez zmian.
- **B — zadzwoń do JARVIS-a (Etap 3)**: *Ustawienia → Telefon* (`jarvis/phone.py`): numer Twilio, Twój numer (do 3), PIN z klawiatury (zalecany), przełączanie innych dzwoniących na Twój numer albo komunikat. Twój telefon → `POST /webhooks/twilio/call` (podpis `X-Twilio-Signature`, konto, `CallSid`) → TwiML `<Connect><Stream>` → `WS /webhooks/twilio/call/stream` z jednorazowym tokenem → dźwięk μ-law 8 kHz ⇄ PCM 16/24 kHz ⇄ Gemini Live: ta sama rozmowa co w panelu (narzędzia, pamięć, zasady, przerywanie — `clear` czyści kolejkę Twilio), „dzięki, to wszystko” rozłącza, notatka w historii (kanał „telefon”). Brama przez telefon tylko z PIN-em; limity minut jak w panelu. Z AirPods: kontakt „Jarvis” i „Hey Siri, call Jarvis” (Siri nie obsługuje jeszcze polskiego — rozmowa z JARVIS-em jest po polsku). Instrukcja: `docs/ZADZWON-DO-JARVISA.md`.
- Schemat bazy **18** (kolumna `assistant` kluczy telefonów) z kopią przed migracją; dokumentacja: `docs/PYTANIA-BEZ-RAK.md`, `docs/DECISIONS.md`, M7.4 w planie głównym.

Wykonane kontrole: `.venv/bin/python -m pytest -q` **1116 PASS / 77 skip** (nowe `tests/test_phone_assistant.py`: narzędzia i wątek przez agenta, przekazanie `thoughtSignature` i `functionResponse.id`, bez bramy i bez pola `behavior` w zapytaniu, stare klucze bez zmian i przełączanie opcji, błędy mówione bez ujawnienia klucza, tylko właściciel, limit kroków, migracja 17→18; `tests/test_phone_calls.py`: konfiguracja maskowana i kompletna przed włączeniem, brak pętli przełączania, podpis i konto Twilio, przełączanie innych z numerem skróconym w dzienniku, niedostępność, PIN z limitem prób, strumień audio w obie strony z konwersją μ-law, przerwanie → `clear`, narzędzia, brama tylko z PIN-em, jednorazowy token związany z połączeniem, rozłączenie po pożegnaniu, zapis rozmowy), `pip check` PASS, `node --check jarvis/app.js` PASS, vitest **206 PASS** (ustawienia telefonu, opcja pełnego asystenta), typecheck/build PASS; **symulacja Twilio na prawdziwym serwerze** (uvicorn, nagłówki tunelu `X-Forwarded-For`): podpisany webhook 200 z `<Connect><Stream>`, API panelu przez tunel 403, strumień — powitanie, 2,4 s dźwięku dzwoniącego, narzędzie, odpowiedź, zapis rozmowy; Chrome: zakładka Telefon bez błędów konsoli.

Ograniczenia: **nie sprawdzone z prawdziwym kontem Twilio, numerem, siecią komórkową, iPhonem/Siri ani kluczem Google** (testy i symulacje według dokumentacji Twilio i Gemini). Konto i numer Twilio (polski komórkowy wg cennika z listopada 2026: 4 USD/mies. + 0,0107 USD/min odbierania; wymaga danych firmy), publiczny adres (Tailscale Funnel albo Cloudflare Tunnel) i ewentualne przekierowanie numeru Play ustawiasz sam. Brak połączeń wychodzących (Etap 5) i trybu klienta (Etap 6). Wpis zakresu w `AGENTS.md` zostawiony właścicielowi.

## 0.22.0 — czuwanie na „Jarvis” i uczenie się w rozmowie (2026-11-29)

- **Czuwanie (decyzja właściciela: wariant A)**: widok Głos → *Włącz czuwanie*. JARVIS słucha mikrofonu **na tym komputerze** i budzi się na „Jarvis” (`jarvis/wake.py`: Silero VAD wycina wypowiedzi, Whisper base int8 z `sherpa-onnx==2.0.3` zapisuje je po polsku, dopasowanie z tolerancją jednej litery łapie „Dżarwis”, „Jarwis”, „Żarwis”, „Hej, Jarvis”). Inne zdania są od razu zapominane — w czuwaniu nic nie idzie do internetu i nic nie kosztuje. Po „Jarvis” krótki dźwięk, a **ta sama wypowiedź** trafia do Gemini („Jarvis, otwórz bramę” jednym tchem). Dalej rozmowa bez powtarzania imienia; po chwili ciszy (domyślnie 40 s), po „dzięki, to wszystko” albo kliknięciu kuli — notatka z rozmowy i powrót do czuwania. W czuwaniu kliknięcie kuli albo wpisanie tekstu też budzi.
- **Ciągłe słuchanie (wariant B)** jako przełącznik w Ustawienia → Głos → *Jak JARVIS słucha*: rozmowa otwarta cały czas, `gemini-3.8-live` sam ocenia, co jest do niego (proactive audio jest w tym modelu stałe), nowa notatka co `max_minutes`. **Dzienny limit minut** (domyślnie 120) chroni przed kosztami we wszystkich trybach; panel pokazuje dzisiejsze zużycie.
- **Odpowiada na każde zdanie, chyba że go nauczysz**: „od teraz…”, „zawsze…” → `naucz_sie` zapisuje zasadę (od następnej rozmowy w instrukcji jako zasada właściciela, nie znosi zasad twardych); `zapomnij_zasade`; „bramę rób po cichu” → `tryb_cichy` (brama, dodawanie/odhaczanie zadań, zapamiętywanie) — od razu w tej samej rozmowie serwer wycisza odpowiedź po udanej czynności, panel gra dźwięk i pokazuje „(po cichu)”. Błąd i prośba o potwierdzenie bramy są zawsze mówione. Ustawienia → Głos → **Czego JARVIS się nauczył**: lista zasad z usuwaniem i dopisywaniem, przełączniki „po cichu”.
- Narzędzia rozmowy oznaczone `behavior: BLOCKING` (w `gemini-3.8-live` domyślne są asynchroniczne) — JARVIS nie mówi „otwieram”, zanim brama odpowie. WebSocket `/api/v1/voice/live`: `mode` conversation/standby/continuous, komunikaty `wake`, `hangup`, `stop`; zdarzenia `standby`, `wake`, `ended.reason`. API `/api/v1/voice/rules`, `/api/v1/voice/silent`. Schemat bazy **17** (`live_rules`, `live_usage`) z kopią przed migracją.
- **Instalator**: modele czuwania w `tools\wake` (~160 MB; Silero VAD i Whisper base — MIT; sherpa-onnx — Apache-2.0), SHA-256 przypięte w skrypcie budowania, launcher ustawia `JARVIS_WAKE_MODELS`, workflow ładuje modele na Windows (`scripts/wake_check.py`).
- Poprawka: `/health` (i stopka panelu) podawał wersję 0.20.0 także w 0.21.0 — teraz wersja pochodzi z jednego miejsca, a test pilnuje zgodności z instalatorem i panelem.

Wykonane kontrole: `.venv/bin/python -m pytest -q` **1101 PASS / 77 skip** (nowe `tests/test_wake_standby.py`: warianty pisowni „Jarvis” i zdania warsztatowe, które nie budzą; przez WebSocket — czuwanie ignoruje inne zdania, budzi się na „Jarvis” i przekazuje wypowiedź do Gemini bez powitania, powrót po ciszy, przebudzenie przyciskiem i tekstem, `hangup`, pożegnanie narzędziem; brak modeli → komunikat; tryb ciągły z odnowieniem i limit dzienny; brama po cichu z wyciszoną odpowiedzią, zasady bez duplikatów, zapominanie, potwierdzenie bramy nigdy nie wyciszone; API zasad; migracja 16→17; zgodność wersji), `pip check` PASS, `node --check jarvis/app.js` PASS, vitest **204 PASS** (czuwanie w panelu z dźwiękami, brak modeli, tryb z ustawień, zasady i „po cichu”, wybór trybu i limitu), typecheck/build PASS; **prawdziwe modele** na 144 syntetycznych frazach polskich (2 głosy Piper × 3 tempa, szum, ramki 100 ms jak z przeglądarki): **56/60 „Jarvis” wykrytych, 0/84 fałszywych alarmów**, ok. 0,4 s na frazę; **Chrome z plikiem dźwiękowym jako mikrofonem i prawdziwymi modelami**: „Jarek, podaj mi klucz” zignorowane, „Jarvis, otwórz bramę” → przebudzenie ok. 1 s po końcu zdania (pomiar przybliżony), brama wykonana po cichu (odpowiedź wyciszona), powrót do czuwania po 10 s, notatka w historii, wyłączenie czuwania — z atrapą Gemini, 0 błędów konsoli.

Ograniczenia: **nie sprawdzone z prawdziwym kluczem Google** (rozmowa, tryb ciągły, `scheduling: SILENT`) ani **Twoim głosem, mikrofonem i hałasem warsztatu** — pomiar słowa „Jarvis” jest na głosach syntetycznych; najsłabiej wypada samo „Jarvis” bez dalszych słów (wtedy powtórz). Czuwanie wymaga otwartego okna JARVIS-a; modele zajmują ok. 300 MB RAM, instalator jest większy o ok. 160 MB. „Jarvis” może powiedzieć każdy w warsztacie — potwierdzenie bramy zostaje w mocy niezależnie od trybu cichego i zasad. Wpis zakresu w `AGENTS.md` zostawiony właścicielowi.

## 0.21.0 — pamięć rozmów i zadania (Etap 2 asystenta telefonicznego) (2026-11-29)

- **Notatka po każdej rozmowie na żywo** (`jarvis/live_memory.py`, tabela `live_calls`): data, długość, działania JARVIS-a z wynikami, transkrypcja (można wyłączyć) i podsumowanie — *Auta*, *Usterki*, *Ustalenia*, *Do zrobienia (propozycje)*. Pisze je Gemini tym samym kluczem Google (`generateContent`, `gemini-3.8-flash`, odpowiedź w schemacie JSON) kilka sekund po rozłączeniu; gdy Google nie odpowie, zostaje notatka automatyczna z przyczyną i przyciskiem *Podsumuj ponownie*. Retencja w dniach (domyślnie 90), usuwanie pojedynczych rozmów.
- **JARVIS pamięta poprzednie rozmowy**: na start dostaje ostatnie notatki rozmów (domyślnie 5), 15 notatek pamięci i otwarte zadania — oznaczone jako dane, nie polecenia. „Sprawdź tego Jeepa, o którym mówiliśmy” → szuka w pamięci, notatkach i zadaniach (polskie końcówki) oraz w AutoLogice; gdy pasuje kilka, dopytuje.
- **Nowe polecenia w rozmowie**: `zapamietaj` (tylko na wyraźną prośbę; pamięć osobista, źródło `owner_voice`, wyłącznik i filtr haseł), `szukaj_w_pamieci`, `znajdz_zlecenie` (otwarte zlecenia AutoLogiki po rejestracji, marce, modelu, kliencie) i `szczegoly_zlecenia` (notatki, diagnostyka, części, płatności — odczyt), `dodaj_zadanie` z terminem, `lista_zadan`, `zakoncz_zadanie` (po numerze albo kilku słowach), `stan_systemu` (brama, AutoLogika z próbą połączenia, kamery, internet, pamięć). Powtórzone polecenie nie tworzy duplikatu zadania ani notatki.
- **Zadania właściciela** (`owner_tasks`): widok Głos → *Zadania* — dodawanie z terminem, odhaczanie, usuwanie; propozycje z notatki rozmowy zamieniane w zadanie jednym kliknięciem.
- **Długie rozmowy**: kompresja kontekstu Gemini Live (bez niej rozmowa głosowa kończy się po 15 min) i wznawianie sesji — po zapowiedzi końca połączenia (`goAway`) JARVIS otwiera nowe z ostatnim uchwytem i rozmowa trwa dalej.
- **Ustawienia → Głos → Rozmowa na żywo → Pamięć rozmów**: zapis notatek, podsumowania, pełna transkrypcja, dni przechowywania, ile ostatnich rozmów pamięta, model podsumowań. API: `/api/v1/voice/calls…`, `/api/v1/tasks…` (właściciel). Schemat bazy **16** z kopią zapasową przed migracją. Opis: `docs/ROZMOWA-NA-ZYWO.md`, decyzje: `docs/DECISIONS.md`.

Wykonane kontrole: `.venv/bin/python -m pytest -q` **1071 PASS / 76 skip** (nowe `tests/test_live_memory.py`: zadania bez duplikatów i rozpoznawanie z mowy, notatka automatyczna, wyszukiwanie z polskimi końcówkami, kontekst i retencja, zapytanie podsumowania z kluczem w nagłówku i schematem JSON oraz błędy bez ujawnienia klucza, **pełna rozmowa przez WebSocket z 12 poleceniami** — zapamiętaj, zadania, zlecenia AutoLogiki na danych w kształcie AutoLogiki bcdc364, pamięć, stan systemu — zapis rozmowy, podsumowanie, kontekst w kolejnej rozmowie; awaria i ponowienie podsumowania; wyłączenie zapisu i transkrypcji; wyłączona pamięć i brak AutoLogiki; API zadań tylko dla właściciela; migracja 15→16 z kopią; **wznowienie po `goAway` z uchwytem na lokalnym serwerze WebSocket** i komunikat bez uchwytu), `pip check` PASS, `node --check jarvis/app.js` PASS, vitest **199 PASS** (nowe: zadania, historia z notatką i transkrypcją, propozycja → zadanie, odświeżanie w trakcie podsumowania, zgłoszenie końca rozmowy, ustawienia pamięci), typecheck/build PASS; **Chrome z fałszywym mikrofonem** (1280 i 390 px): rozmowa → zadanie i zapamiętanie → notatka w *Historii rozmów* → propozycja dodana do *Zadań* → transkrypcja; druga rozmowa dostała notatki i zadania z pierwszej, powtórzone polecenia bez duplikatów — z atrapą dostawcy i atrapą API podsumowań, 0 błędów konsoli.

Ograniczenia: **nie sprawdzone z prawdziwym kluczem Google** (rozmowa, podsumowania, wznawianie po `goAway`). Zlecenia tylko otwarte z serwera mobilnego AutoLogiki (bez wydanych, maks. 100), tylko odczyt. Wyszukiwanie w notatkach słownikowe, nie semantyczne. Brak telefonu (Etap 3), terminarza AutoLogiki (Etap 4), połączeń wychodzących (Etap 5) i trybu klienta (Etap 6).

## 0.20.0 — rozmowa na żywo z JARVIS-em (Etap 1 asystenta telefonicznego) (2026-11-28)

- **Rozmowa głosowa w czasie rzeczywistym** w widoku **Głos** (właściciel): okrągły przycisk → mówisz normalnie, możesz przerwać JARVIS-owi w pół zdania, odpowiedź zaczyna się, zanim cały tekst jest gotowy. Silnik **Gemini Live** (speech-to-speech, `gemini-3.8-live`, głos Charon) przez przekaźnik w JARVIS: `WS /api/v1/voice/live` (`jarvis/live_voice.py`). Przeglądarka wysyła PCM16 16 kHz (worklet + uśrednianie z częstotliwości karty), odtwarza PCM16 24 kHz i natychmiast ucisza się po sygnale `interrupted` (barge-in). Redukcja echa i szumów z przeglądarki.
- **JARVIS wykonuje polecenia w trakcie rozmowy**: brama (stan/uruchom/otwórz/zamknij/stop, z potwierdzeniem „tak”, gdy jest włączone), plan dnia i części z AutoLogiki (odczyt), pytanie z internetu (Groq/Claude z 0.19.0), czas. Wynik narzędzia wraca do modelu; błąd narzędzia jest mówiony wprost, nigdy udawany sukces. Na ekranie: transkrypcja obu stron, działania (Brama ✓), czas do pierwszego dźwięku odpowiedzi; pole do pisania zamiast mówienia.
- **Powitanie z prawdziwych danych** (stan bramy, plan dnia z AutoLogiki pobrany przed rozmową); persona JARVIS-a według specyfikacji (spokojny, konkretny, bez formułek infolinii, nie wymyśla danych). Własne wskazówki właściciela w ustawieniach nie znoszą zasad bezpieczeństwa.
- **Ustawienia → Głos → Rozmowa na żywo**: włącznik, klucz Google AI Studio (maskowany), głos (Charon, Orus, Fenrir, Puck, Kore, Aoede), wskazówki, model, maksymalna długość rozmowy.
- Bezpieczeństwo: tylko właściciel; spoza warsztatu te same zasady co API (konto z 2FA przez tunel, klucz właściciela przez tunel odrzucony); logowanie pierwszą wiadomością, odrzucanie innych stron (Origin); klucz Google wyłącznie na serwerze; maks. 2 rozmowy, limit długości, 25 s na narzędzie, ramki ≤ 64 KB; dziennik bez treści rozmowy.
- Wymienny dostawca (`LiveProvider`) — ten sam silnik obsłuży telefon (Etap 3, Twilio). Nowa zależność `websockets==15.0.1`. Opis: `docs/ROZMOWA-NA-ZYWO.md`; decyzje (Gemini Live, Twilio, numer Play jako JARVIS, Oppo odrzucony jako bramka GSM): `docs/DECISIONS.md`.

Wykonane kontrole: `.venv/bin/python -m pytest -q` **1059 PASS / 76 skip** (nowe `tests/test_live_voice.py`: maskowanie i walidacja klucza, pełna rozmowa przez WebSocket z atrapą dostawcy — audio w obie strony, brama z potwierdzeniem, przerwanie, opóźnienie, dziennik; pisanie i odrzucanie złych ramek; błędy narzędzi zgłaszane zamiast sukcesu; odmowa bez logowania, bez konfiguracji, z obcej strony i kluczem właściciela przez tunel; instrukcja systemowa tylko z prawdziwych danych; **klient Gemini Live na lokalnym serwerze WebSocket** sprawdzający setup, `realtimeInput.audio`, `toolCall`/`toolResponse`, audio 24 kHz, transkrypcje i `interrupted`; błąd konfiguracji bez ujawnienia klucza), `pip check` PASS, `node --check jarvis/app.js` PASS, vitest **194 PASS** (nowe: przebieg rozmowy w panelu, komunikat o braku konfiguracji, ustawienia z ukrytym kluczem, przeliczanie 48→16 kHz i PCM16), typecheck/build PASS; serwer uvicorn: WebSocket działa (odmowa bez konfiguracji i z obcej strony); **Chrome z fałszywym mikrofonem** (1280 i 390 px): powitanie, >1 s dźwięku z mikrofonu dotarło do serwera jako PCM 16 kHz, narzędzie bramy wykonane, pisanie, zakończenie — z atrapą dostawcy, 0 błędów konsoli.

Ograniczenia: **nie sprawdzone z prawdziwym kluczem Google / Gemini Live** (jakość polskiego głosu i rzeczywiste opóźnienie do oceny przez właściciela); bez pamięci między rozmowami, telefonu, terminarza AutoLogiki i trybu klienta (kolejne etapy). Darmowy plan Google ma limity; stałe używanie wymaga płatności w Google AI Studio.

## 0.19.0 — pytania bez rąk: „Hej Siri, Jarvis” i odpowiedzi z internetu (2026-11-28)

- **Darmowy dostawca Groq (domyślny)**: *Dostawca AI* → „Groq — darmowy” (`groq/compound` z wbudowanym wyszukiwaniem i źródłami, albo Compound Mini; klucz `gsk_…` z console.groq.com bez karty, maskowany) albo „Claude — płatny, dokładniejszy”. Oba klucze można zapisać i przełączać; po wyczerpaniu darmowego limitu Groq JARVIS mówi o tym zamiast odpowiedzi (bez opłat). Konfiguracja z kluczem Claude zapisana wcześniej zostaje przy Claude.

- **`POST /api/v1/voice/ask`** — jedno pytanie głosem, jedna odpowiedź do przeczytania (`speech`, `sources`, `kind`). „Brama”, „otwórz/zamknij bramę”, „tak/nie” obsługuje lokalny parser jak dotąd (nigdy model); każde inne pytanie idzie do **Claude API z wyszukiwarką** (`jarvis/web_answer.py`, narzędzie `web_search_20250305`): krótka polska odpowiedź z wartością, jednostką, warunkami i nazwą źródła, linki źródeł w odpowiedzi, przyznanie się do rozbieżnych danych, dopytanie o model/silnik. Pamięć 3 ostatnich pytań z urządzenia przez 15 min („a dla Passata?”). Błędy wracają jako zdanie (HTTP 200), limit 15 pytań/min na urządzenie.
- **Ustawienia → Głos → Odpowiedzi z internetu**: włącznik, klucz Claude API (`sk-ant-…`, maskowany jak inne sekrety), model (Sonnet zalecany / Haiku / Opus), liczba wyszukiwań na pytanie, **pytanie testowe** z linkami do źródeł.
- **Moje konto → Telefon i Siri**: klucze telefonu (`identity_device_keys`, schemat **15** z kopią zapasową przed migracją) — tylko dla kont z 2FA, tworzone z sesji z kodem 2FA, pokazane raz (z adresem i instrukcją skrótu), SHA-256 w bazie, zakres wyłącznie pytania + brama (także dla właściciela), przez tunel tylko `/voice/ask` i `/devices/gate/command`; usuwane ręcznie oraz automatycznie przy resecie/wyłączeniu 2FA.
- Instrukcja krok po kroku ze skrótem iOS (Dyktuj tekst → Pobierz zawartość URL → Wartość słownika → Mów tekst): `docs/PYTANIA-BEZ-RAK.md`; decyzja: `docs/DECISIONS.md`.

Wykonane kontrole: `.venv/bin/python -m pytest -q` **1048 PASS / 76 skip** (nowe `tests/test_voice_ask.py`: Groq domyślny, odpowiedź Groq ze źródłami z `executed_tools`, limit i zły klucz Groq jako mowa, przełączanie dostawców z zachowaniem obu kluczy, stara konfiguracja przy Claude, maskowanie i walidacja klucza, odpowiedź z wyszukiwarki ze źródłami i kontekstem, wypowiadane błędy, kontynuacja `pause_turn`, klucz telefonu przez tunel tylko dla pytań i bramy, brak obejścia uprawnień właściciela, brak tokenu w bazie, odwołanie, wymóg 2FA i unieważnienie przy resecie 2FA, operator, migracja schematu 14→15 z kopią — API Groq i Anthropic zastąpione atrapami), `pip check` PASS, `node --check jarvis/app.js` PASS, vitest **189 PASS** (nowe: wybór dostawcy z Groq domyślnie, ukryte klucze, pytanie testowe, telefon i Siri), typecheck/build PASS; Chrome 390/1280 px: sekcja „Odpowiedzi z internetu”, 0 błędów konsoli.

Ograniczenia: **nie sprawdzone z prawdziwym kluczem Groq/Claude ani na iPhonie z Siri** (atrapy API). Groq (otwarte modele) bywa mniej precyzyjny niż Claude przy danych technicznych. Odpowiedzi to dane z internetu, nie dokumentacja producenta — przy ważnych połączeniach trzeba sprawdzić wartość. Klucz Claude jest płatny za użycie (limit ustawia się w console.anthropic.com); Groq ma dzienne limity darmowego planu. Skrót iOS trzeba złożyć ręcznie (Skróty nie importują niepodpisanych plików). Wpis zakresu w `AGENTS.md` zostawiony właścicielowi.

## 0.18.0 — kamery bez ręcznej konfiguracji: wbudowany go2rtc (2026-11-28)

- **go2rtc i FFmpeg w instalatorze** (`tools\go2rtc.exe` v1.9.14, MIT; `tools\ffmpeg.exe` — build LGPL z BtbN). Pobierane w CI z wydań GitHub i sprawdzane z SHA-256 podanym przez GitHub; wersje i sumy w `tools\THIRD-PARTY.txt` (`scripts/build_windows_installer.py`, workflow *Windows installer*).
- **JARVIS sam uruchamia go2rtc** (`jarvis/go2rtc.py`, `Manager`): proces w tle tylko na `127.0.0.1:1984`, bez serwera RTSP, konfiguracja `dane\go2rtc\go2rtc.yaml` generowana z kamer w panelu (jako JSON — bez możliwości wstrzyknięcia opcji), restart tylko przy zmianie, zatrzymanie przy zamknięciu JARVIS. Zmiana danych chmury Tuya w ustawieniach bramy też odświeża kamery. Launcher podaje ścieżki narzędzi (`JARVIS_GO2RTC_BIN`, `JARVIS_FFMPEG_BIN`).
- **Ustawienia → Kamery, nowy formularz**: *Dodaj kamerę* → rodzaj **Setti / Tuya (Device ID)** albo **Kamera IP / rejestrator (RTSP)**. Przy Setti przycisk **Sprawdź kamerę** pobiera z projektu Tuya (tego samego co brama) nazwę, stan online i UID właściciela (`POST /api/v1/cameras/tuya-info`, tylko właściciel). Adres RTSP z hasłem jest po zapisie ukryty („zapisany ✓”), tak jak sekrety bramy. Nad listą stan: „go2rtc działa” / czego brakuje. Opcja „Wysoka jakość (HD)”; „Więcej opcji”: odświeżanie i **własny go2rtc** (tryb jak przed 0.18.0 — istniejące konfiguracje zostają w nim).
- API: `GET/PUT /api/v1/cameras/config` zwraca `builtin` (`available`, `running`, `ffmpeg`, `problems`, `error`) i zamaskowane RTSP; konfiguracja kamery ma `mode` (`builtin`/`external`) i `source` (`tuya`/`rtsp`/`go2rtc`).
- Instrukcja: `docs/DOSTEP-ZDALNY.md` → „Kamery”; decyzja: `docs/DECISIONS.md`; budowanie: `docs/WINDOWS-INSTALLER.md`.

Wykonane kontrole: `.venv/bin/python -m pytest -q` **1034 PASS / 76 skip** (nowe `tests/test_cameras_builtin.py`: źródła Tuya/RTSP w wygenerowanym pliku, tylko 127.0.0.1, odrzucanie złych adresów, start/brak restartu/restart/stop procesu, brak go2rtc, API bez wycieku haseł, zapis maski, ramka z `src=<id>`, UID z chmury i odświeżenie po zmianie sekretu Tuya — proces go2rtc i chmura zastąpione atrapami; launcher: wykrywanie `tools`), `pip check` PASS, `node --check jarvis/app.js` PASS, vitest **186 PASS** (nowe: dodanie kamery Setti z „Sprawdź kamerę”, ukryty RTSP, komunikat o braku go2rtc), typecheck/build PASS; Chrome 390 px i 1280 px: formularz kamer (Setti z Device ID, RTSP, stan go2rtc), 0 błędów konsoli.

Ograniczenia: **prawdziwy go2rtc nie był uruchamiany w tej sesji** (środowisko nie pozwala uruchamiać pobranych programów) — sprawdzają go dopiero kroki CI na Windows (`-version` i informacyjny test RTSP → JPEG). Kamery Setti z prawdziwym sprzętem niesprawdzone; wymagają aktywnego IoT Core (obraz idzie przez chmurę Tuya). Instalator jest większy o go2rtc i FFmpeg. Gdy JARVIS zostanie zabity bez zamknięcia, go2rtc może zostać w tle do ponownego uruchomienia (instalator zamyka go przy aktualizacji).

## 0.17.0 — jeden przycisk „Brama” i „Jarvis, brama” (2026-11-27)

- **Jeden przycisk „Brama” zamiast Otwórz / Zamknij / Stop** dla sterowników impulsowych (Setti): każde naciśnięcie działa jak pilot — otwiera, zatrzymuje albo zamyka. Powód: u właściciela przyciski Otwórz i Zamknij działały na przemian, a bramę można zatrzymać w połowie, więc osobne przyciski wprowadzały w błąd. Włączenie: *Ustawienia → Brama* → **„Jeden przycisk „Brama” (jak pilot)”** (pole przeniesione na wierzch formularza, z podpowiedzią „?”) i **Sygnał przycisku Brama** (Włącz / Wyłącz) przy sterowniku Setti/Tuya.
- **Komenda głosowa „Jarvis, brama”** (też „rusz bramę”, „uruchom bramę”, „brama proszę”). Przy bramie jednoprzyciskowej „otwórz bramę” i „zamknij bramę” też wysyłają ten sam impuls. Przy bramie z osobnymi przyciskami „Jarvis, brama” wybiera następny ruch (otwarta → zamknij, inaczej → otwórz). Zdania typu „brama jest zepsuta” nie są poleceniem.
- Nowa akcja API `toggle` (`POST /api/v1/devices/gate/command`), stan `impulse` wyświetlany jako „ruszona” (po czasie ruchu wraca do „nieznany”, bo kierunek zna tylko czujnik krańcowy), potwierdzenie „Uruchomić bramę?”. Kafelek bramy na ekranie *Warsztat* i szybki przycisk w *Głos* też mają jeden przycisk „Brama”.

Także w tej wersji (przygotowane wcześniej jako 0.16.1, nie wydane osobno):

- Przy sterownikach *Setti / Tuya lokalnie* i *Setti / Tuya przez chmurę* jest nowe pole **„Jeden przycisk w sterowniku: „Otwórz” wysyła ten sam sygnał co „Zamknij””**. Po zaznaczeniu przycisk Otwórz (i komenda głosowa „otwórz bramę”) wysyła dokładnie ten sam sygnał (ta sama funkcja i wartość) co Zamknij. Powód: u właściciela przy bramie Setti działał tylko przycisk Zamknij (raz otwierał, raz zamykał), a Otwórz nic nie robił. Odznaczenie przywraca Otwórz = Włącz, Zamknij = Wyłącz.
- **Mikrofon w oknie programu**: skrót „JARVIS OS” przed otwarciem okna zapisuje w jego osobnym profilu (`dane\desktop-window`) zgodę na mikrofon tylko dla adresu JARVIS (`http://localhost:<port>`). Wcześniejsze „Blokuj” dla tego adresu zostaje zastąpione „Zezwalaj”; inne strony i zwykła przeglądarka bez zmian (`scripts/windows_launcher.py`, `allow_microphone`). Sprawdzone w Chrome: profil z tym wpisem → `navigator.permissions` = `granted`, czysty profil → `prompt`.
- W *Więcej opcji* można osobno wybrać **sygnał przycisku Otwórz / Zamknij** (Włącz / Wyłącz); inne wartości ustawione wcześniej są zachowane i pokazane jako „Inna wartość”.
- Instrukcja: `docs/BRAMA-I-GLOS.md`. Wartości otwarcia/zamknięcia były już w konfiguracji backendu; test sprawdza, że przy tym ustawieniu oba przyciski wysyłają `false` na DP 1.

Wykonane kontrole (cała wersja 0.17.0): `.venv/bin/python -m pytest -q` **1023 PASS / 76 skip** (nowe w `tests/test_gate_tuya_local.py`: jeden przycisk i impuls przez API, „Jarvis, brama” przez rozmowę głosową, następny ruch przy bramie dwuprzyciskowej, potwierdzenie „Uruchomić bramę?”, frazy komend; zgoda na mikrofon w `tests/test_windows_launcher.py`), `pip check` PASS, `node --check jarvis/app.js` PASS, vitest 184 PASS (nowe: przycisk Brama w widoku i kafelku, ustawienie jednego przycisku), typecheck/build PASS; Chrome 390 px (widok Brama) i 1280 px (Warsztat): jeden przycisk „Brama”, stan po naciśnięciu, 0 błędów konsoli poza oczekiwanymi 503 (AutoLogika nieskonfigurowana) i 429 (drugie naciśnięcie w czasie przerwy między poleceniami).

Ograniczenia: zgoda na mikrofon działa po zamknięciu i ponownym otwarciu okna programu (otwarty profil przeglądarka nadpisuje przy zamknięciu); w Edge na Windows nie sprawdzono w tej sesji. Mikrofon musi być też dozwolony w Windows (Ustawienia → Prywatność → Mikrofon → aplikacje klasyczne). JARVIS nie wie, w którą stronę ruszy brama przy sterowniku jednoprzyciskowym — stan „otwiera się / zamyka się” to tylko ostatni naciśnięty przycisk, dopóki sterownik nie ma czujnika krańcowego (pole „Numer funkcji stanu”).

## 0.16.0 — brama Setti/Tuya w sieci warsztatu, bez chmury (2026-11-27)

- **Nowy sterownik „Setti / Tuya lokalnie, bez chmury (zalecane)”** (`jarvis/gate.py`, `TuyaLocal`, biblioteka `tinytuya==1.21.1`): JARVIS łączy się ze sterownikiem bramy bezpośrednio przez Wi‑Fi warsztatu (TCP 6668, szyfrowanie kluczem lokalnym urządzenia). Brama działa bez internetu i nie przestaje działać, gdy wygaśnie okres próbny IoT Core albo Tuya wstrzyma centrum danych. Wersja protokołu „Automatycznie” próbuje 3.3 → 3.4 → 3.5 → 3.1 i zapamiętuje działającą; numery funkcji (DP) otwarcia/zamknięcia/stopu/czujnika w „Więcej opcji” (domyślnie 1 = `switch_1`).
- **„Znajdź w sieci”** (`POST /api/v1/devices/gate/tuya-local/scan`, tylko właściciel): ok. 8 s nasłuchu komunikatów Tuya w sieci lokalnej, lista adres IP · ID urządzenia · wersja; kliknięcie wpisuje dane, a przy urządzeniu z projektu chmury pojawia się „to Twoja brama”. Skan tylko słucha (nie łączy się z urządzeniami).
- **„Pobierz klucz z chmury Tuya”** (`POST /api/v1/devices/gate/tuya-local/key`, tylko właściciel): jednorazowo odczytuje klucz lokalny przez zapisany wcześniej projekt chmury (Access ID/Secret). Potem chmura nie jest już potrzebna.
- Dozwolone są tylko adresy prywatne (192.168.x.x, 10.x.x.x, 172.16–31.x.x); adresy publiczne, loopback, link-local i nazwy hostów są odrzucane (422). Klucz lokalny jest maskowany jak inne sekrety (decyzja w `docs/DECISIONS.md`).
- **Zapisany sekret nie wygląda już na „ucięty”**: pola Access Secret / klucz lokalny / hasło / token po zapisie są puste z napisem „zapisany ✓ — wpisz nowy tylko, aby zmienić” zamiast 8 kropek.
- **Błędy Tuya po polsku z kolejnym krokiem** zamiast „Nie udało się wykonać żądania”: np. `28841107` → jak przywrócić centrum danych Central Europe, `28841101` → Extend Trial Period, `1004` → zły Access Secret, `914` (lokalnie) → zły klucz lokalny albo wersja protokołu, brak odpowiedzi → sprawdź adres IP.
- Instrukcja krok po kroku: `docs/BRAMA-I-GLOS.md` → „Setti / Tuya w sieci warsztatu — bez chmury”.

Wykonane kontrole: `.venv/bin/python -m pytest -q` **1008 PASS / 76 skip** (nowy `tests/test_gate_tuya_local.py` 14: tylko adresy LAN, auto‑wersja i zapamiętanie protokołu, podpowiedź przy złym kluczu, brama impulsowa, czujnik stanu, maskowanie klucza przez API, polecenie i test przez API, skan odrzuca adresy publiczne i złe ID, pobranie klucza z chmury i 409 bez danych chmury — urządzenie Tuya i chmura zastąpione atrapami); `pip check` PASS; `node --check jarvis/app.js` PASS; vitest **181 PASS** (nowe: przepływ „Znajdź w sieci → Pobierz klucz → Zapisz” bez pokazywania klucza, tłumaczenie błędów Tuya), typecheck/build PASS; Chrome 1280 px i 390 px: formularz, podpowiedź „?” przy kluczu lokalnym, 0 błędów konsoli.

Ograniczenia: **prawdziwy sterownik Setti nie był testowany** (brak sprzętu w sesji) — numery DP i wersja protokołu mogą wymagać korekty przy bramie. Skan LAN wymaga, by komputer z JARVIS był w tej samej sieci co sterownik; zapora Windows może zapytać o zgodę dla Pythona (UDP 6666/6667). Pobranie klucza wymaga jednorazowo aktywnego IoT Core w projekcie Tuya. Klucz lokalny zmienia się po ponownym dodaniu urządzenia w aplikacji.

## 0.15.0 — program desktopowy obok strony (2026-11-26)

- **JARVIS otwiera się jak zwykły program**: po uruchomieniu skrótu „JARVIS OS” panel pokazuje się w osobnym oknie aplikacji — bez paska adresu i kart, z własną ikoną na pasku zadań, od razu na ekranie *Warsztat*. Pod spodem to Microsoft Edge (albo Chrome) w trybie aplikacji z osobnym profilem (`dane\desktop-window`); dzięki temu w oknie działają mikrofon, rozpoznawanie mowy i Windows Hello (wbudowany WebView2 nie obsługuje rozpoznawania mowy). Gdy na komputerze nie ma Edge ani Chrome — otwiera się zwykła przeglądarka.
- **Strona działa równolegle** z tego samego serwera: w przeglądarce na tym komputerze (`http://localhost:17321/control/`, nowy skrót „JARVIS OS w przeglądarce” w menu Start) i na telefonie przez tunel. Zamknięcie okna programu nie wyłącza JARVIS; serwer zatrzymuje dopiero okno „JARVIS OS — serwer”.
- **Ponowne kliknięcie skrótu**, gdy JARVIS już działa, otwiera kolejne okno programu zamiast komunikatu „już uruchomiony”.
- **Autostart (opcja w instalatorze, domyślnie wyłączona)**: „Uruchamiaj JARVIS razem z Windows” — serwer startuje po zalogowaniu do Windows w tle (`--minimized`), więc brama, telefon i Face ID działają bez otwierania programu.
- Okno programu używa adresu `localhost` (nie `127.0.0.1`), więc logowanie Face ID / Windows Hello działa także w programie. Klucza ani haseł nie ma w poleceniu uruchomienia.

Wykonane kontrole: `tests/test_windows_launcher.py` 8 PASS lokalnie (wybór Edge → Chrome → przeglądarka, polecenie bez sekretów z `localhost`, ponowne użycie portu) + test tylko na Windows, który na runnerze CI sprawdza, że Edge/Chrome zostaje znaleziony; `scripts/check_windows_installer.py` przestawiony na okno programu. Interfejs bez zmian.

Ograniczenia: okno programu **nie było otwierane na prawdziwym pulpicie Windows** w tej sesji (CI sprawdza tylko instalację, serwer i znalezienie Edge). Okno programu ma osobny profil przeglądarki — przy pierwszym uruchomieniu trzeba zalogować się raz (najlepiej z „Zapamiętaj klucz na tym komputerze” albo przez Windows Hello).

## 0.14.2 — wszystkie ustawienia w jednym miejscu, podpowiedzi „?” (2026-11-26)

- **Zaawansowane → Ustawienia** ma teraz zakładki: *Brama*, *AutoLogika*, *Kamery*, *Głos*, *Asystent AI*. Konfiguracja zniknęła z widoków codziennych (Brama, Głos, Kamery, AutoLogika) — tam zostały tylko przyciski i podgląd oraz link „Ustawienia → …”. Adresy `#/settings/gate`, `#/settings/autologika`, `#/settings/cameras`, `#/settings/voice`, `#/settings/assistant` otwierają od razu właściwą zakładkę. *Bezpieczeństwo* (konta, tokeny, sesje) przeniesione do grupy *Zaawansowane*, zaraz pod *Ustawienia*.
- **Uproszczone formularze**: na wierzchu tylko to, co trzeba wpisać; reszta w zwijanym „Więcej opcji” / „Zachowanie bramy”. Brama: sterownik *Setti / Tuya* na pierwszym miejscu, prostsze nazwy (np. „Adres otwarcia”, „ID urządzenia”, „Pytaj „czy na pewno?” przed ruchem bramy”); kody Tuya, impuls, przerwa i czas ruchu schowane. Głos: słowo aktywujące, język, czytanie odpowiedzi; silnik i reszta w „Więcej opcji”.
- **Znak „?” przy każdym polu** (`frontend/src/components/HelpTip.tsx`): podpowiedź po najechaniu myszką, po przejściu klawiszem Tab albo po dotknięciu na telefonie; zawsze mieści się na ekranie; Esc ją zamyka. Podpowiedzi mówią, skąd wziąć wartość (np. Access ID z iot.tuya.com, PIN z AutoLogiki, nazwa strumienia z go2rtc).

Wykonane kontrole: **179 testów UI PASS** (nowe: zakładki i link do zakładki, podpowiedź „?” z rolą tooltip, brak konfiguracji w widoku Brama; testy formularzy przeniesione do nowych komponentów), typecheck/build PASS. Chrome 1280 px i 390 px: zakładki, Setti/Tuya → najechanie / dotknięcie „?” przy Access ID pokazuje podpowiedź w granicach ekranu, zakładka Kamery, 0 błędów konsoli. Backend bez zmian poza numerem wersji.

## 0.14.1 — porządki w interfejsie i kamery Setti (2026-11-26)

- **Menu w trzech grupach** zamiast 21 pozycji jedna pod drugą: *Na co dzień* (Warsztat, Brama, Kamery, Głos, AutoLogika, Rozmowa), *Konto* (Moje konto, Bezpieczeństwo) i zwinięte *Zaawansowane* (Pulpit, System, Ustawienia, Pamięć, Dom, Urządzenia, Automatyzacje, Powiadomienia, Telefonia, Pluginy, Zmiany, Historia działań). Grupa zaawansowana rozwija się sama, gdy otwarty jest jej widok. Usunięto zdublowaną pozycję „Logi” (ta sama historia co „Historia działań”; adres `#/logs` nadal działa).
- **Właściciel po zalogowaniu trafia na ekran „Warsztat”** (jak operator); pozostałe role — na Pulpit. Aplikacja z ekranu głównego telefonu (PWA) też otwiera Warsztat; skrót „Warsztat” w menu ikony.
- **Kamery Setti (Tuya)**: instrukcja w `docs/DOSTEP-ZDALNY.md` — go2rtc ≥ 1.9.13 ma źródło `tuya` (Tuya Smart API lub Tuya Cloud API z tym samym projektem co sterownik bramy); JARVIS bez zmian w kodzie pobiera klatki przez go2rtc.

Wykonane kontrole: **176 testów UI PASS** (nowy test grup menu; pomocnik logowania kluczem przechodzi teraz z Warsztatu na Pulpit), typecheck/build PASS; Chrome 1280 px i 390 px (menu mobilne): grupy, zwinięte Zaawansowane, przejście do Pulpitu, 0 błędów konsoli. Backend bez zmian poza numerem wersji (990 pytest PASS w 0.14.0).

Ograniczenia: kamery Setti przez go2rtc/Tuya **nie testowane** (brak sprzętu i konta); podgląd klatek z kamer Tuya wymaga ffmpeg obok go2rtc (dekodowanie WebRTC → JPEG).

## 0.14.0 — logowanie Face ID / Touch ID (passkeys) i ekran „Warsztat” (2026-11-26)

Na iPhonie sesja znika po zamknięciu aplikacji, więc logowanie hasłem i kodem 2FA za każdym razem było uciążliwe. Teraz:

- **„Zaloguj przez Face ID / klucz dostępu”** na ekranie logowania (na telefonie na samej górze). Klucz dostępu (passkey, WebAuthn) z weryfikacją użytkownika (Face ID, Touch ID, Windows Hello, PIN urządzenia) otwiera sesję liczoną jako dwuskładnikowa — działa też przez tunel spoza warsztatu.
- **Moje konto → Face ID / Touch ID / Windows Hello**: *Dodaj to urządzenie*, lista urządzeń (domena, ostatnie użycie), usuwanie. Konto z 2FA może dodać klucz tylko w sesji otwartej kodem 2FA. Właścicielski *Resetuj 2FA* usuwa też klucze (zgubiony telefon).
- Backend `jarvis/passkeys.py` (biblioteka `webauthn` 3.0.1 + zależności przypięte w `requirements.lock`): wyzwania jednorazowe 2 min w pamięci, wymagane UV, licznik podpisów, klucz przypisany do domeny (rp_id) — klucz z domeny tunelu nie zadziała pod innym adresem. Dozwolone adresy: `https://<domena tunelu>`, `http://localhost:<port>`, lista `JARVIS_PASSKEY_ORIGINS`. Przeglądarki nie pozwalają na klucze pod adresem IP (`127.0.0.1`) — lokalnie użyj `http://localhost:17321`. Logowanie kluczem objęte limitem prób jak hasło.
- Schemat SQLite **14**: tabela `identity_passkeys` (kopia `backups/before-schema14-*`).
- **Ekran „Warsztat”** (pierwsza pozycja menu; operator trafia tu od razu po zalogowaniu): duży przycisk *Dotknij i mów* (jednorazowe rozpoznanie mowy, odpowiedź czytana na głos), pole do wpisania polecenia, skróty *Co dziś? / Części / Stan bramy*, przyciski *Tak/Nie* przy potwierdzeniu bramy, kafel bramy, do 4 kamer i karta „Dziś w warsztacie”. Polecenia idą przez `/api/v1/voice/command` (tylko parser, bez modelu AI).

Wykonane kontrole: **990 pytest PASS / 75 skip** (nowe `tests/test_passkeys.py` 10 z programowym uwierzytelniaczem ES256: rejestracja, logowanie, ponowne użycie wyzwania, obcy klucz, inna domena, wymagane UV, wyłączone konto, reguły 2FA, pełna ścieżka telefonu przez tunel), pip check PASS, **175 testów UI PASS** (logowanie passkey, dodawanie urządzenia, ekran Warsztat), typecheck/build PASS. Chrome 1280 px i 390 px: ekran Warsztat z harnessem AutoLogiki — „Co dziś?”, kafel bramy, karta dnia, 0 błędów konsoli. **Chrome z wirtualnym uwierzytelniaczem WebAuthn (CDP)** na prawdziwym serwerze, 390 px: logowanie hasłem → Moje konto → *Dodaj to urządzenie* → wylogowanie → *Zaloguj przez Face ID* → pulpit; licznik podpisów 2, 0 błędów konsoli.

Ograniczenia: **prawdziwy iPhone/Face ID i Windows Hello NOT_RUN** (test tylko z wirtualnym uwierzytelniaczem Chrome). Klucz trzeba dodać osobno dla każdego adresu (domena tunelu, localhost). Wyzwania w pamięci jednego procesu — restart serwera w trakcie logowania wymaga ponowienia.

## 0.13.0 — AutoLogika OS na żywo: raport dnia i części (2026-11-26)

Właściciel używa desktopowej AutoLogiki OS. Ponowny audyt repozytorium Autologika-OS (bcdc364, 21.11.2026, 201 commitów po poprzednim audycie): serwer mobilny nadal udostępnia te same trasy GET `/api/orders` i `/api/order/{id}` (PIN w `X-Autologika-Pin`, port 8787), schemat bazy 18; statusy części pochodzą z `electron/job-part-workflow.cjs` (DO_ZAMOWIENIA / ZAMOWIONE / W_DRODZE …), a zlecenie z brakującymi częściami ma `wait_state=CZESCI`.

- **Połączenie ustawiane w panelu** (widok AutoLogika → *Połączenie z AutoLogiką*): adres i PIN serwera mobilnego, PIN maskowany i zachowywany przy ponownym zapisie, przycisk *Zapisz i sprawdź połączenie*. Zmienne `.env` działają jak dotąd jako zapas.
- **„Dziś w warsztacie”** (`GET /api/v1/autologika/today`, karta w widoku AutoLogika — odczyt na żądanie): termin dziś, gotowe do odbioru, czeka na klienta, po terminie, części do zamówienia i w drodze. Maksymalnie 1 + 15 zapytań GET; JARVIS nic nie zapisuje.
- **Głos / czat**: „Jarvis, co dziś?”, „jakie są zlecenia?”, „co jest gotowe?” → raport dnia; „co trzeba zamówić?” → części na żywo (gdy AutoLogika nie odpowiada — kopia). Operator nie ma dostępu do danych warsztatu.
- **Kontrakt**: `scripts/autologika_contract_harness.cjs` uruchamia prawdziwe migracje `db.cjs` (schemat 18) i prawdziwe zapytanie `orderSelect` z repozytorium AutoLogiki na danych syntetycznych; zrzuty odpowiedzi w `tests/fixtures/autologika_bcdc364/`.

Wykonane kontrole: **980 pytest PASS / 75 skip** (nowe `tests/test_autologika_live.py` 20), pip check PASS, `node --check jarvis/app.js` PASS, **172 testy UI PASS** (TodayCard 3), typecheck/build PASS. JARVIS uruchomiony przeciw harnessowi AutoLogiki przez HTTP: zapis połączenia, test (4 otwarte zlecenia), raport dnia, głos „co dziś” i „co trzeba zamówić” PASS; Chrome 390 px: karta „Dziś w warsztacie” z danymi, 0 błędów konsoli.

Ograniczenia: **prawdziwa instalacja AutoLogiki u właściciela NOT_RUN**. Serwer mobilny AutoLogiki musi być włączony (Ustawienia → serwer mobilny); lista z API pomija wydane i ma limit 100 zleceń; terminarz (wizyty) nie jest dostępny przez HTTP AutoLogiki. Serwer mobilny AutoLogiki słucha na wszystkich interfejsach (0.0.0.0) bez HTTPS i z 6‑cyfrowym PIN-em — w sieci warsztatu zalecane ograniczenie zapory Windows do 127.0.0.1/tabletu. Brak raportu porannego o stałej godzinie (M6.2 IN_PROGRESS).

## 0.12.0 — dostęp z telefonu: 2FA, rola operatora, kamery, PWA (2026-11-26)

Właściciel chciał używać JARVIS „jak strony”: zalogować się z telefonu spoza warsztatu i mieć komendy głosowe (brama), części do zamówienia i podgląd kamer. Zamiast osobnej strony rozbudowano Control Center:

- **2FA (TOTP)** — widok **Moje konto**: kod QR dla Google/Microsoft Authenticator, Aegis, iPhone; 8 jednorazowych kodów zapasowych (tylko SHA‑256 w bazie); ochrona przed ponownym użyciem kodu; pole „Kod 2FA” przy logowaniu; właściciel może zresetować 2FA konta w **Bezpieczeństwo** (`jarvis/totp.py`, `jarvis/identity.py`, `jarvis/security_api.py`).
- **Rola `operator`** — pracownik: brama (bez konfiguracji), komendy głosowe przez `/api/v1/voice/command` (tylko parser, bez AI i pamięci), kamery. Widoki Brama/Głos/Kamery/Moje konto.
- **Dostęp zdalny przez tunel** (`jarvis/remote_access.py`, `docs/DOSTEP-ZDALNY.md`): domyślnie każde żądanie z tunelu (nagłówki Cloudflare/proxy) dostaje 403; po `JARVIS_REMOTE_ACCESS=true` zdalnie działają tylko sesje kont otwarte z kodem 2FA — klucz właściciela i tokeny usługowe wyłącznie lokalnie. Limit logowań liczony per `CF-Connecting-IP`. Instrukcja Cloudflare Tunnel i Tailscale.
- **Kamery** (`jarvis/cameras.py`, widok **Kamery**): podgląd klatek JPEG przez lokalny go2rtc (hasła kamer tylko w go2rtc.yaml), allowlista sieci, limit 4 MiB / 8 s, konfiguracja w panelu; CSP `img-src 'self' blob: data:`.
- **Części głosem**: „Jarvis, co trzeba zamówić?” / „jakie części są w drodze?” — braki poniżej stanu minimalnego i niedostarczone zamówienia z kopii AutoLogiki (czat właściciela i `/voice/command`).
- **PWA**: manifest, ikony, skróty Brama/Głos/Kamery — „Dodaj do ekranu początkowego” (bez service workera, bez trybu offline).
- Schemat SQLite **13**: przebudowa `identity_users` (nowa rola w CHECK) z zachowaniem kont i sesji, tabela `identity_mfa`, kolumna `identity_sessions.mfa`; kopia `backups/before-schema13-*`.

Wykonane kontrole: **960 pytest PASS / 75 skip** (Python 3.12; nowe `tests/test_remote_access.py` 26, `tests/test_cameras.py` 12, `tests/test_control_ui.py` +2; test serwera z nagłówkami Forwarded zaktualizowany: 403 zamiast 200, limit 429 bez zmian), pip check PASS, `node --check jarvis/app.js` PASS, **169 testów UI PASS** (nowe: AccountPanel 3, CamerasPanel 3, App 2), typecheck/build PASS. Chrome headless (Linux) na prawdziwym serwerze z `JARVIS_REMOTE_ACCESS=true` i symulowanym nagłówkiem tunelu, 390 px: klucz właściciela odrzucony z komunikatem o 2FA, logowanie operatora bez kodu → prośba o kod, z kodem → pulpit; menu operatora tylko Pulpit/System/Głos/Brama/Kamery/Moje konto; „Otwórz” w symulatorze zapisane z aktorem `session:`; widok bez konfiguracji sterownika; manifest i ikony 200; kod QR 2FA i edytor kamer renderowane; 0 błędów konsoli.

Ograniczenia: **tunel Cloudflare/Tailscale, telefon, prawdziwe kamery/go2rtc, prawdziwa brama i Windows NOT_RUN**. Części pochodzą z kopii, nie na żywo; nieznany status zamówienia liczy się jako „w drodze”. Podgląd kamer to klatki (domyślnie 1/s), nie płynne wideo. Sekret TOTP leży w lokalnej bazie SQLite — chroń plik bazy i kopie. Sesje otwarte przed włączeniem 2FA nie działają zdalnie. M8.1 IN_PROGRESS (integracja z Android AutoLogika nadal po audycie).

## 0.11.0 — brama warsztatu i komendy głosowe (2026-11-13)

Właściciel zlecił realne sterowanie bramą Wi‑Fi z aplikacji i głosem. Dodano moduł `jarvis/gate.py` ze sterownikami **symulator / HTTP (Shelly, Tasmota, ESP) / Tuya‑Smart Life (chmura) / Home Assistant**, konfigurowanymi z widoku **Brama** (sekrety maskowane, rewizja, test połączenia bez ruchu bramy). Polecenia: tylko właściciel, cooldown, opcjonalne potwierdzenie jednorazowym tokenem (12 s), dziennik `gate_events` i audyt. Parser intencji PL (`jarvis/intents.py`) rozpoznaje „Jarvis, otwórz/zamknij bramę”, „brama stop”, „stan bramy”, „tak/nie” w rozmowie i głosie — model językowy nigdy nie wykonuje urządzeń. Nowy widok **Głos**: rozpoznawanie mowy Chrome/Edge ze słowem aktywującym (bez dodatkowych serwerów) lub Wyoming „przytrzymaj i mów”; odpowiedzi czytane na głos; ustawienia głosu z aplikacji (`/api/v1/config/voice`). Pulpit ma kafelek bramy; logowanie kluczem może zostać zapamiętane na zaufanym komputerze; launcher używa stałego portu 17321 i ma skrót do sterowania głosem. Instalator: nowy workflow `windows-installer.yml` (Windows runner, runtime python-build-standalone, Inno Setup, smoke launchera, artefakt/Release), skrypt budowy bez zaszytej nazwy wersji. Plan rozwoju: [docs/PLAN-ROZWOJU.md](docs/PLAN-ROZWOJU.md); instrukcja: [docs/BRAMA-I-GLOS.md](docs/BRAMA-I-GLOS.md).

Wykonane kontrole: **920 pytest PASS / 75 skip** (115.36 s; 26 nowych `tests/test_gate.py`), pip check PASS, **161 testów UI PASS** (GatePanel 5, VoicePanel 6), typecheck/build PASS, Chrome headless: logowanie z zapamiętanym kluczem, Brama/Głos/Pulpit/390 px PASS, launcher `--smoke-test` PASS (Linux). Schemat SQLite pozostaje 12 (nowe tabele `device_config`, `gate_events` przez IF NOT EXISTS).

Ograniczenia: **prawdziwy sterownik bramy, konto Tuya, instalacja HA, mikrofon i Windows NOT_RUN** — M5.4 VERIFIED (symulator), M5.5 DONE do czasu testu właściciela przy bramie (Etap 0 planu). Tuya Cloud i rozpoznawanie mowy przeglądarki wymagają internetu; sterownik HTTP/HA musi być w `JARVIS_NETWORK_ALLOWLIST`. Workflow instalatora nie był jeszcze uruchomiony na GitHub.

## M5.1 — odczyt Home Assistant (2026-11-06)

Dodano jednorazowy WebSocket auth/get_states obok REST i jawny wybór transportu w panelu Dom. Połączenia mają pinned DNS/IP, zakaz przekierowań, deadline, limit odpowiedzi i czterech sesji. Core zwraca wyłącznie dozwolone encje i bezpieczny podzbiór pól; ponownie sprawdza uprawnienia po odczycie WS. Nie dodano sterowania ani subskrypcji.

13 testów WebSocket/API PASS na rzeczywistym lokalnym serwerze z syntetycznymi odpowiedziami;10 testów panelu PASS, TypeScript/build/pip/JS PASS. Chrome/Core:85 żądań API,9 widoków390px, jawny wybór WS, role/CSP i zero outbound PASS. Pełna regresja: 893 pytest PASS /75skip/2warnings w256.52s; po dodaniu testu odwołania tokenu osobno13test_home_ws PASS,25test_master_plan PASS. Raport: docs/evals/m51-home.json.

**M5.1 BLOCKED dla realnej integracji**: konto HA i uprawnienia jego tokenu nie zostały zweryfikowane. Lokalna allowlista nie ogranicza tokenu upstream. Sprzęt NOT_RUN.23/45 VERIFIED bez zmian. Następny niezależny etap: laboratoryjna część M5.2 MQTT/status/reconnect. Instalator HUD3 nadal zawiera wcześniejszy M3. Instrukcja: [HOME-ASSISTANT.md](docs/HOME-ASSISTANT.md).

## M4.4 — laboratorium zapisów (2026-11-06)

Panel AutoLogika właściciela zawiera jawne laboratorium DEMO: notatka, zadanie, wycena w groszach i status syntetycznego DEMO-1. Podgląd before/after nie zmienia stanu. Osobne potwierdzenie wysyła digest dokładnej propozycji; CAS odrzuca nieaktualny stan, UUID eliminuje powtórny zapis, konta są odseparowane, odwołana sesja traci dostęp. Żadna ścieżka nie wywołuje adaptera AutoLogiki ani nie modyfikuje snapshotu.

Stan i dziennik metadanych są tylko w RAM pojedynczego procesu: restart lub30min bezczynności usuwa konto laboratoryjne (lazy cleanup), propozycje15min, max32konta/64propozycje na konto/512KiB podglądów na konto/32wpisy w kolekcji. To demonstracja polityki zapisów, nie trwały audyt ani produkcyjna integracja. Po błędzie sieci UI wymaga ponownego odczytu stanu, nie ponawia automatycznie decyzji.

M4.4 **BLOCKED dla realnych zapisów**: brak potwierdzonego bezpiecznego kontraktu wszystkich operacji (zwłaszcza zadań i wycen), izolacji klientów i autoryzacji produkcyjnych zmian. Nie deklarujemy ukończenia M4.4 ani RLS AutoLogiki. Backend źródeł został rozwinięty; instalator HUD3 nadal pochodzi z M3.

Wykonane kontrole:881pytest PASS/75skip282.69s;14nowych testów laboratorium,10testów panelu PASS; TypeScript/build/pip/JS PASS. Rzeczywisty Chrome/Core:4operacje z osobnym potwierdzeniem,390px,84żądań API,role/CSP/prywatność; zero outbound, źródło i snapshot bez zmian. Początkowy błąd etykiety select naprawiony przed finalnym testem.

Weryfikacja M4.3 (2026-11-06): **867 pytest PASS /75skip**,240.74s; **10 testów panelu PASS**, typecheck/build/pip/JS PASS; rzeczywisty Chrome72API/9widoków390px/7domen warsztatowych PASS.23/45 VERIFIED; następne M4.4. Eksperyment OpenClaw zachowany na osobnym branchu.


## M4.3 — kontrola jakości z kopii (2026-11-06)

Dodano domenę qc dla audytowanej tabeli order_qc: kod/nazwa kontroli, stan0/1, notatka i daty. JOIN do nieusuniętych zleceń oraz paginacja wykluczają osierocone/usunięte rekordy. Brak tabeli lub wymaganych kolumn daje503 bez blokowania raportów. API i React udostępniają siedem domen workshop_reader; finanse, raporty i powiadomienia pozostają owner-only. To historia kopii, nie wykonanie kontroli ani potwierdzenie bezpieczeństwa pojazdu.

Nie dodano niepotwierdzonych tras AutoLogiki. Istniejące raporty finansowe są podzbiorem danych, wkład nie jest zyskiem księgowym, a powiadomienia są wyliczane z kopii. Produkcja, Supabase, synchronizacja i fizyczna kontrola pojazdu NOT_RUN. Instalator HUD3 pozostaje poprzednią wersją M3.
M4.2 VERIFIED 2026-11-06:39 testów adapter/snapshot PASS, pipcheck/typecheck/build PASS. Rzeczywisty Chrome/Core: sześć domen workshop_reader z diagnostyką, nine modules/390px, role/CSP i brak zewnętrznej sieci PASS; źródło i kopia bez zmian. Poprawiono przestarzałą asercję liczby domen8→9. Produkcja NOT_RUN.


## M4.2 — diagnostyka i odczyty warsztatu (2026-10-29)

Kopia schema18 udostępnia dodatkową domenę diagnostics: objawy, DTC, pomiary, hipotezę, wnioski, zalecenia i czas. Odczyt przez GET /api/v1/autologika/snapshot/diagnostics ma paginację, pomija usunięte zlecenia i nie modyfikuje źródła. Brak tabeli/kolumn daje503; pozostałe domeny pozostają dostępne. Panel AutoLogika udostępnia diagnostykę właścicielowi i workshop_reader; finanse/raporty/powiadomienia nadal owner-only. Terminarz, pojazdy, klienci i części pozostają odczytami offline, nie wymyślonymi trasami live.

Testy backendu adapter/snapshot:39 PASS na syntetycznych danych. Produkcja i rzeczywista synchronizacja NOT_RUN.
M4.1 pełna regresja: **861 PASS /75skip**,240.21s; pipcheckPASS.


## M4.1 — adapter AutoLogika (2026-10-29)

Właściciel autoryzował M4 i dalsze etapy. Adapter używa wyłącznie potwierdzonych GET /api/orders i /api/order/{id}; dodano limit odpowiedzi 2 MiB, całkowity deadline12s, kontrolę envelope i powiązania rekordów z order_id. GET /api/v1/autologika/capabilities wymaga workshop:read i pokazuje ograniczenia bez odpytywania usługi lub ujawniania konfiguracji. Audyt lokalnych źródeł: docs/audits/M4-AUTOLOGIKA-SOURCE.md. Brak awaryjnego przełączania live na DEMO.

Testy kontraktów i snapshot:36 PASS; pip check PASS. Produkcyjna AutoLogika/Supabase i realne urządzenia NOT_RUN. Schemat bazy i instalator HUD3 bez zmian; ten commit rozwija źródła backendu.

# JARVIS OS · 0.15.0

## Instalator Windows — obecna wersja M3

[Pobierz instalator i SHA-256](https://github.com/endiszyd-rgb/JARVIS-OS/releases/tag/v0.10.4-windows.1). Samowystarczalny `JARVIS-OS-0.10.4-Setup-x64.exe`: Windows 10/11 x64, instalacja dla bieżącego użytkownika, Python3.12/zależności i zbudowany panel React w paczce. Nie wymaga osobnego Dockera, Node ani Pythona. Skrót **JARVIS OS** uruchamia lokalny serwer i otwiera `/control/` w przeglądarce. W oknie startowym kliknij **Kopiuj klucz dostępu**, następnie w panelu wybierz **Klucz właściciela** i wklej klucz.

Dane i unikalny klucz są poza katalogiem programu; restart/aktualizacja/deinstalacja zachowują dane. Program nie startuje automatycznie z Windows. Zamknięcie okna startowego zatrzymuje serwer. [Instrukcja instalacji, konfiguracji, usuwania i budowania](docs/WINDOWS-INSTALLER.md). Instalator nie jest podpisany cyfrowo; do pobrania dołączona jest suma SHA-256.

To dystrybucja ukończonego M3 na nowe polecenie właściciela, bez rozpoczęcia integracji M4 ani deklaracji ukończenia M8. Pamięć SQLite i model DEMO działają lokalnie; PostgreSQL/pgvector i rzeczywiste modele są osobną konfiguracją, nie częścią instalatora. Operator i urządzenia nie są aktywowane.

Weryfikacja końcowej paczki: PASS instalacja/reinstalacja, rzeczywisty zainstalowany runtime/API/JS/CSS, restart i zachowanie bazy/klucza, Tk lifecycle (także natychmiastowe zamknięcie) oraz deinstalacja bez usuwania danych. Pełna regresja: **847 PASS / 75 skip (258.56 s)**; pip check i nowy build UI PASS. Testy konfiguracji:4 PASS. Szczegółowy dowód zainstalowanej paczki: [windows-installer-0104.json](docs/evals/windows-installer-0104.json). Sprawdzenie wizualne przez narzędzie Windows niedostępne (błąd inicjalizacji); test Tk weryfikuje cykl okna, przekazanie adresu przeglądarce i zatrzymanie.

**Plan nadrzędny:** [JARVIS_MASTER_PLAN.txt](JARVIS_MASTER_PLAN.txt) i identyczny [dziennik MD](JARVIS_MASTER_PLAN.md) zawierają 45 zadań M0–M8 oraz bieżący postęp. Plan pobrano z GitHub (źródło a8b5ee8); historyczna kolejka R01–R07 pozostaje materiałem pomocniczym. Po każdym zadaniu oba pliki, README i kod trafiają do tego samego commitu.

Bieżąca sesja planu:

| Zadanie | Zmiana | Weryfikacja |
|---|---|---|
| M0.1 | [Audyt stanu MVP i braków](docs/audits/M0-1-CURRENT-STATE.md), import planu | PASS276pytest, pip check, JS; bez testu produkcji |
| M0.2 | [Aktualny audyt AutoLogika](docs/audits/M0-2-AUTOLOGIKA.md) | PASS17hashy źródeł; upstream/Supabase NOT_RUN |
| M0.3 | [Potwierdzone kontrakty i braki](docs/contracts/AUTOLOGIKA.md) | PASS22testy readonly/snapshot; produkcja/RLS NOT_RUN |
| M0.4 | [ADR010 i osobny monorepo](docs/adr/0010-master-plan-architecture.md), bezpieczeństwo/koszty | PASS Git/root/45ID; runtime bez zmian |
| M0.5 | [Graf zależności](JARVIS_MASTER_DEPENDENCIES.json), walidator/CI, [strategia testów](docs/TEST-STRATEGY.md), [Windows checklist](docs/WINDOWS-CHECKLIST.md) | PASS301pytest (25walidatora), pip check, graf/TXT/MD; Windows i buildDocker NOT_RUN |
| M1.1 | Wspólne `/api/v1` i `/api`, publiczne `/ready`, walidacja konfiguracji Core i maskowany klucz | PASS353pytest, pip check, JS i oba Chromium syntetyczne; modele/sprzęt/Windows/Docker NOT_RUN |
| M1.2 | Docker HEALTHCHECK→ready, timeoutenv, BuildKitCAsecret, izolowany [Compose smoke](scripts/check_docker.py), [Windows/WSL2](docs/DOCKER-WINDOWS.md), jobCI | PASS rzeczywisty Linuxbuild/Compose/auth/restart/413/non-root/healthy/cleanup; Windows/WSL2 i GitHubCI NOT_RUN |
| M1.3 | Lokalne konta/role, sesje z odwołaniem, limity API/login, jawny CORS i audyt aktora; [instrukcja dostępu](docs/SECURITY-ACCESS.md) | PASS453pytest, pip check, JS, Chromium głos/transport i nowy Dockerbuild/Compose; Windows i produkcja NOT_RUN |
| M1.4 | Opcjonalny PostgreSQL: migracje/checksum, RLS, ograniczony runtime i API rekordów; [instrukcja](docs/POSTGRES.md) | PASS573pytest/24skip bez PG; osobno25 realnych testów PG/0skip, nowy Dockerbuild/Compose; Supabase i Windows NOT_RUN |
| M1.5 | Wspólny [rejestr i polityki narzędzi](docs/TOOLS.md), schematy DEMO/OpenAPI/MCP, bounded invoke i katalog bez sieci | PASS657pytest/24skip, realny localhost SDK MCP/OpenAPI i nowy Docker/Compose; produkcja i CI NOT_RUN |
| M2.1 | [React/TypeScript Control Center](docs/CONTROL-CENTER.md): pulpit, System, logowanie i układ mobilny pod `/control/` | PASS662pytest/24skip,10komponentów,typecheck/build,Chromium390px i nowyDocker/Compose; Windows i urządzenia NOT_RUN |
| M2.2 | Rozmowy/sesje i wybór modelu, ustawienia z osobnym zatwierdzeniem, ostatnie100 zdarzeń w React | PASS662pytest/24skip,40testówUI/typecheck/build, rzeczywistyChromiumDEMO390px i nowyDocker/Compose; modele i sprzęt NOT_RUN |
| M2.3 | Plugin Manager: status, manifesty, konfiguracja, zatwierdzone odczyty, enable/disable i jawny test transportu | PASS662pytest/24skip,60UI/typecheck/build, Chromium z prawdziwym lokalnym HTTP i Docker/Compose; usługi właściciela NOT_RUN |
| M2.4 | Dziewięć widoków modułów, role odczytu domu/warsztatu, pamięć/telefonia/bezpieczeństwo i lokalne przypomnienia | PASS662pytest/24skip,128UI/typecheck/build, Chromium9widoków390px i Docker/Compose; sprzęt/usługi właściciela NOT_RUN |
| M2.5 | Zmiany i zgody: podgląd, osobna decyzja, rollback; testy dostępności i klawiatury | PASS139UI/typecheck/build,662pytest/24skip,Chromium16widoków/390px i Docker; pełnyWCAG/czytnik/Safari NOT_RUN |
| M3.1 | Wspólni dostawcy Ollama/OpenAI, konfiguracja i kontrola kosztu przed I/O; integracja z czatem/GUI | PASS710pytest/24skip,141UI/build, rzeczywisty lokalny HTTP/Chromium/Docker; prawdziwe konto i inferencja NOT_RUN |
| M3.2 | Oddzielna pętla odczytów Ollama/OpenAI→ToolGateway: wybór narzędzi, schematy, limity, aktualna autoryzacja i koszt całego przebiegu | PASS767pytest/24skip, rzeczywisty TCP Core/oba protokoły/OpenAPI/MCP SDK, typecheck/build i Docker; inferencja NOT_RUN |
| M3.3 | Pamięć PG/pgvector i prywatne sesje AI: zakresy, TTL, rewizje/lease, jawny kontekst notatek | PASS810pytest/61skip,62realnePG/API/0skip, pełny TCP Core/embedding/LLM i nowyDocker; realna inferencja/GUI NOT_RUN |
| M3.4 | Profile przypięte do sesji AI, historia rewizji i panel pamięci PostgreSQL z CAS/RLS | PASS817pytest/75skip,149UI/build,76realnePG/API/Chromium,nowyDocker; inferencja NOT_RUN |
| M3.5 | [Wieloetapowe zadania AI](docs/AI-TASKS.md), status/cancel/idempotency i wspólny budżet | PASS843pytest/75skip,4genuine2-stepkombinacje,76PG/browser i nowyDocker/build; realna inferencja NOT_RUN |


**Przejęcie przez Codexa:** zacznij od [00_START_HERE.md](00_START_HERE.md), a gotowe zlecenie znajdziesz w [PROMPT_CODEX.md](PROMPT_CODEX.md). Maszynowy stan: [PROJECT_STATUS.json](PROJECT_STATUS.json). To istniejący projekt do rozwijania, nie szablon do napisania od nowa.


Osobisty, modułowy asystent dla Andreasa, zintegrowany z AutoLogika OS. Lokalny projekt Python/FastAPI + SQLite + Control Center. Rozwija starter 0.1 oraz wersje 0.2–0.3. **To nadal MVP** — wbudowane adaptery DEMO są oddzielone od rzeczywistych odczytów.

Aktualny stan: **20/45 VERIFIED; całe M3 ukończone. Zatrzymano pracę przed M4 zgodnie z poleceniem właściciela.** Szczegóły i ograniczenia w masterTXT/MD.

## Synchronizacja GitHub — 28.10.2026

Zaimportowano zweryfikowany snapshot 0.10.4 z manifestem źródła `5aba06cf52334454d65522a8fd4161c1a0cd1403` (379 plików). Import rozwija istniejącą historię `origin/main` od `a8b5ee8`; nie nadpisuje zdalnej historii. Dostarczony ZIP nie zawiera `.git`, a bundle nie jest dostępny: źródłowy hash dokumentuje pochodzenie, ale sam commit i jego lokalni przodkowie nie zostali odzyskani. Oryginalna paczka pozostaje bez zmian.

**Publikacja źródeł potwierdzona; B5 zamknięta.** Zwykły push do `origin/main` opublikował `8cf20683525bdaeb20192e604d2cf881ce4afb1f`; `git ls-remote` potwierdził identyczny zdalny HEAD. Bieżąca aktualizacja dokumentacji zapisuje ten dowód i zamyka blokadę. Świeże kontrole: 149 UI PASS, typecheck/build, protokoły zadań, pip check, JS i walidator planu PASS. Poprawiono trzy testy nieprzenośne na Windows; końcowa regresja backendu: **843 PASS / 75 skip / 0 FAIL (220.45 s)**. [Pełny raport przejęcia](docs/audits/GITHUB-SYNC-2026-10-28.md); wyniki etapów z 27.10 są historyczne. M4 i późniejsze etapy nie zostały rozpoczęte.

## Aktualny etap 0.10.4 — koniec M3

Właścicielskie API `/api/v1/chat/tasks` wykonuje1–4jawne etapy na dotychczasowej pętli odczytów. Ma status postępu, anulowanie, idempotencję per konto, limity czasu/RAM i wspólny budżet całego zadania. Każde wywołanie ponownie sprawdza uprawnienia i konfigurację, również przed ostatnim dispatch. Poprzednie wyniki są niezaufanymi danymi. Bez kodu, zapisów, sterowania i prywatnej pamięci w kontekście zadań. [Kontrakt i przykład](docs/AI-TASKS.md).

Zadania działają w pamięci jednego procesu. Wyniki wygasają900s po zakończeniu; RAM jest czyszczony przy kolejnym użyciu rejestru lub zamknięciu procesu. Nie ma trwałej kolejki ani automatycznego wznowienia po restarcie. Anulowanie nie cofa już wykonanych odczytów lub kosztu wysłanego żądania. Wyniki nieudanych/anulowanych przebiegów są czyszczone; audyt zawiera metadane. Funkcja jest opt-in i dostępna przez API, bez nowego panelu zadań.

Pamięć → „Pamięć i profile PostgreSQL” nadal obsługuje CRUD/history/CAS, potwierdzenie usunięcia oraz profil i0–5notatek do osobnej rozmowy. Profil/revision i zakres są stałe, zmiana źródła wymaga nowej sesji. Cloud wymaga zgody per tura. [Profile i GUI](docs/POSTGRES-PROFILES.md), [kontekst](docs/POSTGRES-CONTEXT.md). PGfeature4 wymaga jawnej migracji; SQLite12 i PGfoundation1 bez zmian.

**843pytest PASS/75skip (128.17s),76realnePG/API/Chromium PASS/0skip**, pipcheck/JSsyntax i nowy typecheck/build oraz Docker/Compose PASS.149UI=M3.4 bezpowtórki. [Dowód zadań](docs/evals/ai-tasks-m35.json):26POST modeli,6odczytówOpenAPI,6MCP; cztery kombinacje po dwa etapy i cancel przed odczytem. [PG/browser](docs/evals/postgres-m35.json), [Docker](docs/evals/docker-m35.json). Modele odpowiadają syntetycznie; realna inferencja/konto cloud, Windows/telefony/sprzęt/GitHubCI NOT_RUN. Publikację potwierdzono 28.10.2026; B5 zamknięta.

## Historia: checkpoint M3.4 przed ukończeniem

Dodano optional featuremigration3 oraz owner API profili instrukcji i historii notatek/profili. Zachowane wersje są odseparowane przez bieżące RLS; runtime nie może ich bezpośrednio zmieniać, a usunięcie rodzica usuwa również ich treści. Metadane audytu pozostają. [Zakres i ograniczenia](docs/POSTGRES-PROFILES.md).

**817pytest PASS/68skip** (103.40s), pipcheck i **69testów rzeczywistego PostgreSQL/API PASS/0skip**; [dowód](docs/evals/postgres-profiles-m34-foundation.json). Sprawdzono m.in. historię i CAS, private/workshop/read-only, atomowy rollback, usuwanie wersji oraz działanie triggerów ograniczonego migratora. Nowe profile są przechowywane, lecz nie są jeszcze przypinane do sesji AI ani dostępne w nowym GUI. **W tym historycznym checkpoincie M3.4 by?o IN_PROGRESS,18/45VERIFIED; obecnie M3.4 jest uko?czone, jak opisano powy?ej**. Docker/typecheck/build=M3.3, UI141/Chromium=M3.1 bez powtórki w tym checkpoincie; realna inferencja/Windows/produkcja NOT_RUN.

## Poprzedni etap 0.8.4 — transport telefonii i interfejs laboratorium

Nowa zakładka **Transport · laboratorium** rozdziela kanał klienta, prywatny briefing i decyzję właściciela oraz kolejkę komend symulacji. Można utworzyć rozmowę, przejść przez pierwszą prośbę/naleganie, dostarczyć briefing, przyjąć lub odrzucić kontakt, zasymulować most, rozłączyć i usunąć zakończony test. Poprawiono szerokość listy rozmów na małym ekranie i aktualizację jej statusu.

Backend zapisuje zdarzenia i komendy atomowo z recepcją. Ma rewizje, idempotencję, limity czasu/tur/prób i symulowanego kosztu. Akceptacja dotyczy bieżącej próby, wymaga dostarczonego briefingu i ponownie sprawdza godziny/DND/urlop; dostępność jest sprawdzana jeszcze raz przed mostem. Odmowa, timeout i awaria kończą próbę bez ponawiania. Token klienta daje dostęp tylko do jednej rozmowy, jest przechowywany jako skrót i nie zastępuje klucza właściciela. Migracja **10→11** tworzy kopię i zachowuje recepcję, pamięć oraz historie text/voice.

Komendy dostarcza się **ręcznie** przyciskiem „Dostarcz komendy · symulacja”. Terminy są rozliczane przy odczycie lub zdarzeniu, bez procesu działającego w tle. Klient przyjmuje tekst; laboratorium rozpoznaje tylko trzy pełne, jawne frazy testowe. Nie podłączono operatora, PSTN/SIP, telefonicznego audio ani realnej analizy AI do tego transportu. [Kontrakt, instrukcja i ograniczenia](docs/TRANSPORT-TELEFONII.md).

Sprawdzenia: **276 testów Python 3.12**, pip check, składnia 7 plików JS, 6 kontrolowanych sprawdzeń panelu transportu oraz regresja dotychczasowych testów JS. **Rzeczywisty Chromium** z tymczasową bazą i syntetycznymi danymi przeszedł pełną ścieżkę transportu, izolację żądań klienta, nawigację/wylogowanie i układ przy szerokości 390 px. Ponownie sprawdzono głos w Chromium z syntetycznym mikrofonem/usługami. To testy laboratorium, bez inferencji modeli, sprzętu i połączeń operatora; Windows, Docker i GitHub CI nie były uruchamiane.

R03 zachowuje ręczną rozmowę półdupleksową: AudioWorklet/PCM → Wyoming STT → domyślny przegląd transkrypcji → osobny czat voice → TTS. Głos nie wykonuje parsera ustawień ani zapisu pamięci. [Instrukcja](docs/ROZMOWA-GLOSOWA.md). Realne modele/sprzęt, hałas, wake-word, pełny dupleks i prywatne wyjście pozostają do sprawdzenia lub realizacji.

Historycznie wskazywano R05; obecnie obowiązuje **STOP po M3**, bez rozpoczęcia M4+. Wszystkie 11 obszarów pozostają w zakresie. Każdy commit zawiera aktualizację README z jego zmianami, wykonanymi sprawdzeniami i ograniczeniami. Zmiany lokalne, bez push na GitHub.

## Szybki start na Windows

Zainstaluj Python 3.12, rozpakuj projekt do osobnego katalogu i w PowerShell uruchom:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\start.ps1
```

Skrypt tworzy `.venv`, generuje klucz właściciela w `.env`, instaluje przypięte zależności, uruchamia testy i Core. Otwórz http://127.0.0.1:8000 i wklej JARVIS_API_KEY. Klucz jest tylko w pamięci karty. Nie zastępuj plików AutoLogiki tym projektem.

Linux / ręcznie:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"
# Wstaw wygenerowany klucz do JARVIS_API_KEY w .env.
python -m pytest -q
python -m uvicorn jarvis.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

`requirements.lock` przypina także zależności pośrednie; requirements.txt używa go jako constraints. Lock nie jest audytem bezpieczeństwa ani plikiem z hashami pakietów. Wersje sprawdzono razem w izolowanym środowisku Python 3.12.

## Co działa

| Moduł | Stan |
|---|---|
| Core i Control Center | Trwała baza, panel z 15 widokami (mobilnie sprawdzono ścieżkę transportu), health i audyt |
| MCP | Streamable HTTP: sesja, discovery i wywołania sprawdzonych odczytów przez oficjalny SDK; bez OAuth/stdio |
| OpenAPI | Obsługiwany podzbiór: GET, operationId, skalarne parametry, lokalny schemat bez $ref |
| Uprawnienia | Klucz właściciela i ograniczone tokeny z datą ważności, cofnięciem i przechowywaniem skrótu |
| Home Assistant | Rzeczywisty czytnik stanów jawnie wskazanych encji; bez sterowania |
| WhatsApp | Weryfikowany webhook Twilio, inbox, deduplikacja, szkice; bez wysyłki i Calling |
| AutoLogika | Audyt 681f7f5, istniejące GET zleceń i osobny czytnik 8 domen z przygotowanej kopii schematu 18; bez zapisów |
| Rozmowa i pamięć | DEMO/Ollama, katalog modeli, trwałe sesje i historia, kontekst sesji, eksport/usuwanie i ręczna retencja; jawne podsumowanie warsztatu |
| Zmiany rozmową | „zapamiętaj …”, „ustaw imię Jan”, „przypominaj co 60 minut: Sprawdź części”; propozycje, akceptacja i rollback |
| Telefonia | Grafik/DND/urlop, recepcja i oddzielny transport laboratoryjny z prywatnym briefingiem; bez operatora |
| Automatyzacje | Lokalny tick, worker, opcjonalny n8n i nieaktywny workflow do importu |
| Operacje | Kopie SQLite z SHA-256; kopia przed migracją do schematu 0.4, Docker i testy CI do uruchomienia |

Nie zaimplementowano komend do bramy/świateł ani wysyłania wiadomości WhatsApp. Od modelu nie zależą uprawnienia i zgody. Narzędzia MCP na liście właściciela muszą być wcześniej sprawdzone — sama adnotacja serwera `readOnlyHint` nie daje uprawnień i nie dowodzi braku skutków ubocznych.

## Test integracji bez kont i urządzeń

W drugim terminalu uruchom syntetyczne laboratorium:

```bash
python -m uvicorn examples.lab_server:app --host 127.0.0.1 --port 8765
```

W panelu Integracje zarejestruj plugin z protocol `mcp` albo `openapi`, otwórz Konfiguracja i użyj odpowiedniego pliku `examples/lab.*.config.json`. Zapis wyłącza plugin: przejrzyj konfigurację, włącz go, wybierz Odkryj narzędzia i wywołaj `read_temperature` z argumentami `{}`. To prawdziwy transport do lokalnego serwera, ale dane z niego są syntetyczne. Test automatyczny robi to samo z osobnym procesem serwera na losowym porcie.

## Rozmowy i kopia warsztatu

W Rozmowie utwórz osobną sesję, wybierz model z katalogu właściciela i wracaj do historii po restarcie. Historia nieudanych zapytań jest oznaczona; nie trafia do kontekstu modelu. Można zmienić tytuł, eksportować i usunąć sesję. Katalog definiuje OLLAMA_ALLOWED_MODELS — nie instaluje modeli. Modele z końcówką :cloud wymagają dodatkowego jawnego włączenia.

Bez dostępu do warsztatu przetestuj osiem domen na syntetycznej kopii:

```bash
python -m examples.workshop_fixture
python scripts/import_autologika.py --source data/lab/autologika-fixture.db
```

Ustaw AUTOLOGIKA_SNAPSHOT_ENABLED=true w .env i zrestartuj Core. Zakładka AutoLogika · kopia pokazuje dane offline. Dla finansów laboratorium wybierz miesiąc 2026-10. Przy zaznaczeniu checkboxa w rozmowie model otrzyma agregaty finansowe/statusowe i datę kopii, bez list klientów. Pełna instrukcja, ograniczenia i import rzeczywistej bazy w środę: docs/ROZMOWY-I-WARSZTAT-v0.4.md.

## Docker

Po ustawieniu klucza właściciela w `.env`:

```bash
docker compose config
docker compose up --build -d
```

Panel pozostaje na 127.0.0.1:8000. Dane są w `jarvis-data`. Nie używaj `down -v`, jeśli mają pozostać. Do workera utwórz w panelu token `scheduler:tick`, wpisz w `.env` jako JARVIS_SCHEDULER_TOKEN, następnie `docker compose --profile automation up --build -d`. Klucz właściciela nie jest przekazywany workerowi.

Dla n8n ustaw osobny N8N_ENCRYPTION_KEY i sprawdzony aktualny N8N_IMAGE, uruchom profil n8n. Zaimportuj `examples/n8n-tick.workflow.json`, przypisz w węźle HTTP poświadczenie Header Auth: `X-Jarvis-Key` z tokenem `scheduler:tick`. Workflow jest nieaktywny i wymaga sprawdzenia w zainstalowanej wersji n8n. n8n jest source-available; sprawdź licencję dla przyszłego hostowania komercyjnego.

W kontenerze `127.0.0.1` oznacza kontener. Dla usług Windows użyj `host.docker.internal` i dodaj jego **konkretny adres lub odpowiedni wąski zakres** do JARVIS_NETWORK_ALLOWLIST. Sekrety pluginów JARVIS_PLUGIN_SECRET_* wymagają jawnego przekazania w Compose override — nie są automatycznie eksportowane z pliku `.env` do kontenera.

## Dokumentacja

- `docs/RAPORT.md` — aktualny stan, testy, wymagane konta i plan na środę 28.10.
- `docs/ROZMOWY-I-WARSZTAT-v0.4.md` — historia, modele, retencja, kopia SQLite i zakres 8 domen.
- `docs/MODULY-v0.3.md` — konfiguracja MCP/OpenAPI, sieci, HA, tokenów i WhatsApp.
- `docs/AUDYT_AUTOLOGIKA.md` i `docs/autologika-evidence.json` — rzeczywisty kontrakt AutoLogiki, commit i dowody.
- `docs/ARCHITEKTURA.md` — plan wszystkich 11 obszarów i decyzje.
- `docs/API.md` — kontrakt aktualnego Core.
- `docs/OPERACJE.md` — backup/restore, aktualizacje, Windows i telefon.
- `CHANGELOG.md` — zmiany wersji, `docs/history/` — raport poprzedniej wersji.

Nie zmodyfikowano repozytorium produkcyjnego AutoLogiki. Nie podłączono rzeczywistej instalacji warsztatu, domu ani konta Twilio. Pełne zapisy AutoLogiki, fizyczne sterowanie i połączenia WhatsApp wymagają kolejnych etapów. Kopia SQLite nie daje synchronizacji na żywo ani pełnego parytetu z ekranami desktopu.

## Historia: nowe w 0.5

Panel „Głos lokalny”: jawny upload WAV i synteza przez zewnętrzne usługi Wyoming. Tekst wymaga sprawdzenia; nie wykonuje poleceń. Panel pamięci: FTS5 i opcjonalne hybrydowe wyszukiwanie przez lokalne embeddingi Ollama. Zapis pamięci nadal ręczny; wyszukiwarka nie zmienia automatycznie kontekstu rozmów.

Konfiguracja: [Głos i pamięć](docs/GLOS-I-PAMIEC-v0.5.md). Przegląd kodu/licencji projektów: [Przegląd repozytoriów](docs/OPEN-SOURCE.md). Bieżący stan i środowy plan: [raport](docs/RAPORT.md). Wymagany Python 3.12; Wyoming 1.10.2 korzysta z audioop, usuniętego w Pythonie 3.13.

## Historia: nowe w 0.6

Zakładka Telefonia: ustawienia godzin przekazywania do właściciela, numery, urlopy, DND i podgląd przyczyn decyzji. **Bez wykonywania rozmów** — konfiguracja nie aktywuje przekierowania Play. Instrukcja: [Telefonia](docs/TELEFONIA-v0.6.md). 112 testów pytest, schemat Core 6.

## Historia: nowe w 0.7

Recepcja · laboratorium: tekstowa rozmowa, pierwsza prośba i naleganie, oczekiwanie na właściciela, symulacja przyjęcia/odmowy/nieodebrania i trwałe zgłoszenia. **Bez operatora i analizy AI** — jawne reguły testowe, bez zapisu do AutoLogiki. [Instrukcja](docs/RECEPCJA-v0.7.md). 127 testów, schemat Core 7.

## Historia: nowe w 0.8 i Codex Cloud

Opcjonalna analiza recepcji przez Ollama z JSON Schema, cytatami i uzupełnianiem danych. **Integracja zaimplementowana, jakość rzeczywistego modelu niesprawdzona.** [Instrukcja](docs/ANALIZA-RECEPCJI-v0.8.md). 147 testów; schemat7.

Przeniesienie do osobnego repozytorium i kontynuacja: [CODEX-HANDOFF](docs/CODEX-HANDOFF.md), AGENTS.md i `python3.12 scripts/cloud_setup.py`. Pakiet nie został automatycznie wysłany na GitHub ani uruchomiony w Cloud.

## Paczka przekazania

ZIP ma pliki repo bezpośrednio w głównym katalogu. HANDOFF-MANIFEST.json zawiera commit źródłowy i SHA256 dostarczonych plików. Przed pierwszą zmianą: `python3 scripts/verify_handoff.py`. Po rozpoczęciu kodowania suma zmienionego pliku naturalnie się różni; manifest nie jest podpisem ani stałym testem CI. Historia .git, sekrety, bazy i modele nie są pakowane.

Ponowne utworzenie paczki z czystego, zapisanego repo: `python3 scripts/package_handoff.py --output ../JARVIS-OS.zip`. Nie pakuj ręcznie całego katalogu roboczego z danymi.

## Historia: nowe w 0.8.2

R02: [ograniczona automatyczna pamięć](docs/PAMIEC-AUTOMATYCZNA.md) rozpoznaje całe deklaracje z zamkniętego katalogu, zachowuje źródła, deduplikuje i chroni ręczne korekty. Domyślnie tryb manual. W Rozmowie jest checkbox „Tego nie zapamiętuj”. Nie ma swobodnej ekstrakcji z modelu.

R03: [sesje i laboratorium mikrofonu](docs/SESJE-AUDIO.md) — ręczna aktywacja, anulowanie, limity czasu, zwalnianie zasobów i API stanów. Ciągłe STT/czat/TTS, wykrywanie mowy i wake-word pozostają do podłączenia.

Core schema9 z kopią przed migracją; 213 testów Python, kontrolowane testy JS i walidacja 30 przypadków recepcji. Realne AI, przeglądarka, mikrofon i urządzenia nie były sprawdzone. Zmiany lokalne, bez push na GitHub.

## JARVIS HUD — 2026-10-29

Nowy cyjanowy interfejs: pulpit z animowanym rdzeniem prowadzącym do Systemu, telemetria z API, skrót rozmowy dla właściciela, motyw logowania i paneli. Animacje wyłączają się przy prefers-reduced-motion. Role i dotychczasowe funkcje zachowane; M4 nie rozpoczęto.

Wykonano: 149 testów UI PASS, TypeScript/build PASS, node --check jarvis/app.js PASS. Rzeczywisty Chrome + izolowany Core: logowanie, role, wylogowanie/unieważnienie, brak sekretów w storage/URL, CSP, klawiatura, radar i reduced-motion PASS; 390px bez overflow. Obejrzano zrzuty desktop/mobile. Backend bez zmian, pełnej regresji backendu nie powtarzano.

Instalator HUD: wydanie v0.10.4-windows.2, wersja pakietu 0.10.4.2 (Core nadal 0.10.4). Niepodpisany; modele i integracje nie są aktywowane.

Kontrola paczki HUD: kompilacja Inno Setup PASS; dołączony Python/Core/API/assets na izolowanych danych PASS (docs/evals/windows-hud-smoke.json); 4 testy launchera PASS. Instalacja/reinstalacja/deinstalacja nowego EXE NOT_RUN: wykryto istniejącą instalację użytkownika. Poprzednie testy instalacji nie są wynikiem nowej paczki. SHA256: e0d996551441e5b397dd147bc6f4353c75152affdff07271e5e86b9d737f4686.

## HUD 3 — spójny panel rozmów (2026-10-29)

Poprawiono cyjanowe zaznaczenie aktywnej trasy (aria-current), wybranej rozmowy, wiadomości i pól formularza. Zachowano kolory ostrzeżeń i błędów. Rozszerzono scripts/check_control_browser.cjs o rzeczywiste utworzenie sesji DEMO, wysłanie wiadomości i odczyt odpowiedzi oraz układ czatu przy 390px.

Wykonano: TypeScript/build PASS; node --check jarvis/app.js i check_control_browser.cjs PASS; Chrome z tymczasowym Core PASS (25 żądań API, auth/role/CSP/klawiatura/radar/reduced-motion/rozmowa/390px). Obejrzano docs/evals/control-hud-chat.png i control-hud-chat-mobile.png. Zmiana CSS nie zmienia backendu; 149 testów UI z poprzedniej dostawy nie powtarzano. M4 nie rozpoczęto.

Pakiet Windows 0.10.4.3 (Core 0.10.4): v0.10.4-windows.3. Instalacja na istniejącej kopii użytkownika NOT_RUN; dane i rejestracja pozostają nietknięte.

Wynik paczki HUD3: Inno Setup build PASS; Python 3.12.16/API/UI z paczki na izolowanych danych PASS (docs/evals/windows-hud3-smoke.json). Instalacja nowego EXE NOT_RUN — istniejąca instalacja użytkownika. SHA256: fe268664ad0ba001289e2d40abd286ea12cfa765cfbe6683c24971bb07d28442.
