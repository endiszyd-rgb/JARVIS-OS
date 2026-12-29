# Ogrzewanie warsztatu — palnik w JARVIS-ie (0.25.0)

Palnik pirolityczny ma własny sterownik (ESP32). JARVIS na Raspberry Pi jest jego panelem: zadaje temperaturę, prowadzi harmonogram, zapisuje historię, zgłasza awarie i słucha poleceń głosowych.

## Kto za co odpowiada

| Sterownik palnika (ESP32) | JARVIS (Raspberry Pi) |
|---|---|
| sekwencja rozruchu, czujnik płomienia, odcięcie pompy i zaworu | panel ogrzewania na tablecie, telefonie i komputerze |
| limity temperatur misy i komory, sprzętowa pętla STB i presostatu | historia i wykres (30 dni), zdarzenia |
| regulacja pompy i dmuchawy, dojście do temperatury warsztatu | harmonogram tygodniowy |
| kasowanie awarii (tylko na jego panelu, po ostygnięciu misy) | polecenia głosowe, Siri, rozmowa telefoniczna |
| praca według ostatniej nastawy, gdy JARVIS nie odpowiada | alarm awarii i braku kontaktu (panel, rozmowa) |

Dlaczego nie „ESP tylko przełącza przekaźniki”: Raspberry i Wi-Fi mogą się zawiesić albo zgubić połączenie na kilka sekund. Zanik płomienia przy pracującej pompie musi odciąć olej natychmiast i na miejscu — tak działają fabryczne automaty palnikowe.

**Firmware palnika nie wymaga zmian** — JARVIS używa istniejącego API („API dla JARVIS-a” w instrukcji palnika):

- `GET /api/state` — stan, temperatury, moc, awaria (bez tokenu),
- `POST /api/heat {"target", "ramp", "on"}` z `Authorization: Bearer <token>` — temperatura warsztatu 5–28 °C, dojście w minutach, włącz/wyłącz.

Przez API nie da się skasować awarii, zmienić ustawień palnika, Wi-Fi ani uruchomić testu pompy — ani z JARVIS-a, ani z niczego innego.

## Podłączenie (raz)

1. Na panelu palnika (`http://palnik.local`): **Ustawienia → JARVIS i dostęp → Wygeneruj → Zapisz ustawienia**. Skopiuj token.
2. W JARVIS-ie: **Ustawienia → Ogrzewanie**: adres palnika (`http://palnik.local` albo adres IP z routera, np. `http://192.168.1.50`), token, zaznacz *Palnik podłączony do JARVIS-a*, **Zapisz**, **Sprawdź połączenie**.
3. Raspberry z JARVIS-em i palnik muszą być w tej samej sieci warsztatu. Jeśli `palnik.local` nie działa z Raspberry, wpisz adres IP (najlepiej stały — rezerwacja DHCP w routerze).

Adres palnika musi być w sieci lokalnej (adres prywatny albo nazwa `.local`) — JARVIS nie pozwoli wpisać adresu z internetu.

## Na co dzień

- **Panel** (*Ogrzewanie* w menu): temperatura w warsztacie, stan palnika, moc, misa, komora, olej, płomień/nadmuch/STB; zadana temperatura co 0,5 °C, czas dojścia, *Grzej do…*, *Wyłącz ogrzewanie*; wykres 24 h; zdarzenia. Odświeża się co 10 s.
- **Głos**: „Jarvis, ustaw warsztat na 19 stopni”, „…w godzinę”, „wyłącz grzanie”, „ile jest stopni w warsztacie?” — w rozmowie na żywo, przez telefon (Twilio) i przez Siri z opcją pełnego asystenta. Można nauczyć JARVIS-a robić to po cichu („ogrzewanie rób po cichu”).
- **Harmonogram** (*Ustawienia → Ogrzewanie*): np. Pn–Pt 6:30 grzej do 18 °C, Pt 17:00 wyłącz. Wykonuje go JARVIS; włączenie spóźnione o więcej niż 3 minuty (np. po restarcie Raspberry) nie jest nadrabiane, a wyłączenie jest ponawiane do skutku.
- **Grzanie na czas**: w panelu *Jak długo*, głosem „grzej do 20 przez dwie godziny”. Potem wraca poprzednia temperatura albo ogrzewanie się wyłącza. Harmonogram w tym czasie czeka.
- **Wolne**: w panelu *Wolne, grzej znów od…*, głosem „nie grzej do poniedziałku”. Harmonogram nie włączy ogrzewania do tego dnia, ale wyłączy je jak zwykle.
- **Alarmy**: awaria palnika i brak kontaktu dłuższy niż ustawiony (domyślnie 2 min) — czerwony pasek w panelu, wpis w zdarzeniach, JARVIS mówi o nim na początku rozmowy. Alarm znika sam po skasowaniu awarii na palniku albo po powrocie kontaktu; przycisk *Ukryj* chowa go wcześniej.
- **Pracownicy** (rola *operator*): widzą panel ogrzewania i mogą zadawać temperaturę; ustawień palnika w JARVIS-ie nie zmieniają.

## Ograniczenia (0.25.0)

- Nie sprawdzone z prawdziwym sterownikiem palnika — testy z symulatorem API zgodnym z firmware (stan, token, 202, limity).
- Alarmy są w panelu, w rozmowie i, po włączeniu w *Powiadomienia → Alarmy na telefon*, na telefonie (niesprawdzone na prawdziwym telefonie). SMS nie ma.
- Harmonogram działa tylko, gdy działa JARVIS (Raspberry). Palnik bez JARVIS-a trzyma ostatnią nastawę.
- HomeKit/Siri wbudowane w palnik działają dalej niezależnie od JARVIS-a.
