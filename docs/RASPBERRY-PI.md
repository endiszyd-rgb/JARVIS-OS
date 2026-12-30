# JARVIS OS na Raspberry Pi — działa całą dobę (0.24.0)

JARVIS na Raspberry Pi 3B+ (lub nowszym) pracuje bez przerwy i pobiera kilka watów: telefon przez Twilio, Siri/AirPods, brama, zadania, pamięć, notatki z rozmów i kamery działają także przy wyłączonym komputerze. „Mózg” rozmowy pracuje w chmurze Google, więc słaby procesor Raspberry nie przeszkadza w rozmowie.

Komputer w warsztacie przestaje być serwerem — otwierasz na nim panel JARVIS-a z Raspberry (przeglądarka).

## Co jest potrzebne

- Raspberry Pi 3B+ / 4 / 5 z **64-bitowym** Raspberry Pi OS Lite (Raspberry Pi Imager → Raspberry Pi OS (other) → Lite 64-bit). W ustawieniach Imagera: nazwa `jarvis`, użytkownik i hasło, włączone SSH, Wi-Fi albo lepiej kabel.
- Dobra karta (A1/A2, 32 GB+) albo dysk USB — baza zapisuje dane cały czas. Oryginalny zasilacz (3B+: 2,5 A).
- Paczka `jarvis-os-<wersja>-rpi-aarch64.tar.gz` (zawiera Pythona 3.12, wszystkie biblioteki i go2rtc — instalacja nie kompiluje niczego i nie pobiera bibliotek z internetu).

## 1. Instalacja

Na komputerze z Windows (PowerShell, w folderze z paczką):

```powershell
scp .\jarvis-os-0.24.0-rpi-aarch64.tar.gz endi@jarvis.local:
ssh endi@jarvis.local
```

Na Raspberry:

```bash
tar xzf jarvis-os-0.24.0-rpi-aarch64.tar.gz
cd jarvis-os-0.24.0-rpi-aarch64
sudo ./install.sh
```

Skrypt instaluje ffmpeg i sqlite3 (apt), zakłada użytkownika systemowego `jarvis`, kopiuje program do `/opt/jarvis-os`, ustawienia do `/etc/jarvis/jarvis.env` (z nowym kluczem właściciela — wypisze go raz), dane do `/var/lib/jarvis`, i włącza usługę `jarvis` (start przy włączeniu Raspberry, restart po awarii) oraz nocną kopię bazy (03:15, 14 ostatnich).

## 2. Przeniesienie danych z komputera

Zadania, pamięć, notatki rozmów, nauczone zasady, konta z 2FA, klucze telefonów (Siri), ustawienia bramy, kamer, Gemini i Twilio są w jednym pliku bazy.

1. Na komputerze **zamknij JARVIS-a** (ikona przy zegarze / Menedżer zadań — także uruchomionego z autostartu). Baza nie może być w użyciu.
2. PowerShell — baza i plik ustawień (klucz właściciela, ewentualne `AUTOLOGIKA_*`):

   ```powershell
   scp "$env:LOCALAPPDATA\JARVIS OS\data\jarvis.db" "$env:LOCALAPPDATA\JARVIS OS\data\.env" endi@jarvis.local:
   ```
3. Na Raspberry, w folderze paczki:

   ```bash
   sudo ./install.sh --import-db ~/jarvis.db --import-env ~/.env && rm ~/jarvis.db ~/.env
   ```

   Skrypt najpierw sprawdza oba pliki (zła baza nic nie zmienia), zapisuje kopię dotychczasowej bazy Raspberry i podmienia ją; JARVIS sam dostosuje bazę do swojej wersji (z kopią przed migracją). Z `.env` przechodzi klucz właściciela i ustawienia integracji — ścieżki Windows (baza, go2rtc, ffmpeg, modele) zostają raspberrowe, poprzednie ustawienia w `/etc/jarvis/jarvis.env.before-import`.
4. Na komputerze wyłącz autostart JARVIS-a (Ustawienia Windows → Aplikacje → Uruchamianie, albo odinstaluj) — dwa JARVIS-y z dwiema bazami to dwie różne pamięci.

## 3. Dostęp: Tailscale

JARVIS na Raspberry słucha tylko na `127.0.0.1`. Do panelu, Siri i Twilio prowadzi Tailscale:

```bash
curl -fsSL https://tailscale.com/install.sh | sh     # instalator Tailscale
sudo tailscale up                                     # zaloguj się tym samym kontem co na iPhonie
sudo tailscale serve --bg 17321                       # panel: https://jarvis.<twoja-sieć>.ts.net (tylko Twoje urządzenia)
sudo tailscale funnel --bg 17321                      # tylko jeśli używasz telefonu przez Twilio (publiczny adres dla Twilio)
```

Polityka dostępu zdalnego jest włączona (`JARVIS_REMOTE_ACCESS=true`): przez Tailscale działa panel z logowaniem kontem **z 2FA**; przez publiczny Funnel przechodzą wyłącznie podpisane webhooki (`/webhooks/…`) — reszta dostaje 403. Klucz właściciela działa tylko lokalnie na Raspberry.

## 4. Pierwsze logowanie

- **Masz konto z 2FA na komputerze** (i przeniosłeś bazę): otwórz `https://jarvis.<twoja-sieć>.ts.net/control/` i zaloguj się jak zwykle.
- **Nie masz konta** (na komputerze używałeś klucza właściciela): na komputerze uruchom tunel SSH i otwórz panel lokalnie:

  ```powershell
  ssh -L 17321:127.0.0.1:17321 endi@jarvis.local
  ```

  potem w przeglądarce `http://127.0.0.1:17321/control/`, wklej klucz właściciela (z instalatora albo `sudo cat /etc/jarvis/jarvis.env`), w **Bezpieczeństwo** utwórz konto właściciela, zaloguj się nim i w **Moje konto** włącz 2FA.

Na komputerze w warsztacie: Chrome → adres panelu → menu → *Zainstaluj aplikację* — JARVIS otwiera się w swoim oknie jak dotąd.

## 5. Nowe adresy dla Siri i Twilio

- **Siri** (skrót „Jarvis”): w akcji *Pobierz zawartość URL* zmień adres na `https://jarvis.<twoja-sieć>.ts.net/api/v1/voice/ask` (klucz telefonu zostaje ten sam, jeśli przeniosłeś bazę).
- **Twilio**: Ustawienia → Telefon → *Adres publiczny* = adres Funnel z kroku 3 → Zapisz → skopiuj *Adres dla Twilio* do Twilio Console (Phone Numbers → numer → Voice → A call comes in).
- **AutoLogika**: Ustawienia → AutoLogika → adres serwera mobilnego musi wskazywać komputer z AutoLogiką w sieci warsztatu (np. `http://192.168.1.20:8787` zamiast `127.0.0.1`). Gdy ten komputer jest wyłączony, JARVIS nie widzi zleceń i terminów — odczyt prosto z Supabase to następny krok.
- **Brama** (Tuya lokalnie) i **kamery** działają z Raspberry tak samo, jeśli są w tej samej sieci.
- **Ogrzewanie** (0.25.0): palnik podłączasz w *Ustawienia → Ogrzewanie* — adres sterownika w sieci warsztatu i token z jego panelu. Opis: `docs/OGRZEWANIE.md`.

## Obsługa

| Co | Jak |
|---|---|
| Stan, wersja, kopie | `sudo ./install.sh --status` |
| Dziennik na żywo | `journalctl -u jarvis -f` |
| Restart | `sudo systemctl restart jarvis` |
| Aktualizacja | skopiuj nową paczkę, rozpakuj, `sudo ./install.sh` (kopia bazy przed aktualizacją, poprzednia wersja zostaje) |
| Powrót do poprzedniej wersji | `sudo ./install.sh --rollback` (z folderu dowolnej paczki) |
| Kopie bazy | `/var/lib/jarvis/backups` — nocne (14), przed aktualizacją, przed importem, przed migracją |
| Przywrócenie kopii | `sudo systemctl stop jarvis && sudo cp <kopia> /var/lib/jarvis/jarvis.db && sudo chown jarvis: /var/lib/jarvis/jarvis.db && sudo systemctl start jarvis` |

## Gdy coś pójdzie nie tak

| Sytuacja | Co robi JARVIS |
|---|---|
| Zanik prądu | Wstaje sam. Harmonogram ogrzewania czeka na zegar z sieci. |
| Uszkodzona baza | Przywraca najnowszą dobrą kopię i wysyła powiadomienie. Uszkodzony plik: `/var/lib/jarvis/backups/uszkodzona-…` |
| Program się zawiesił | systemd uruchamia go ponownie po 3 minutach |
| Stan Raspberry | Panel → System → Komputer JARVIS-a |

## Kopia na pendrivie

Nocne kopie są na tej samej karcie co baza, więc awaria karty zniszczy wszystko naraz. Dlatego podłącz do Raspberry pendrive i zostaw go tam na stałe.

1. Podłącz dowolny pendrive (FAT32, exFAT albo ext4). Plików, które już na nim są, JARVIS nie rusza.
2. Panel → System → Komputer JARVIS-a → **Zapisuj kopie na: …**

Dalej JARVIS robi to sam: co noc i po każdym podłączeniu tego pendrive'a. Kopie są w folderze `JARVIS-kopie`, zostaje 14 ostatnich.

**Po awarii karty:** wgraj system na nową kartę, włóż ten sam pendrive i uruchom `sudo ./install.sh`. Instalator sam odtworzy bazę, ustawienia i klucz właściciela. Tailscale trzeba włączyć od nowa (punkt 3).

Kopia nie jest szyfrowana i zawiera klucze JARVIS-a. Trzymaj ten pendrive tak jak klucze do warsztatu. Wyjątek: klucze połączenia z AutoLogiką do przyjmowania aut są zaszyfrowane, więc po odtworzeniu karty połącz oba programy od nowa.

## Ograniczenia (0.24.0)

- **Czuwanie na „Jarvis”** nie działa na Raspberry Pi 3B+ (rozpoznawanie mowy zajmuje ok. 300 MB pamięci i jest za wolne na tym procesorze) — w warsztacie rozmowa z przycisku albo przez telefon/Siri. Komputer jako „ucho” Raspberry (czuwanie na PC, rozmowa i pamięć na Raspberry) to następny krok.
- Podgląd kamer na 3B+ może być wolniejszy (ffmpeg robi klatki JPEG na procesorze Raspberry).
- AutoLogika jest dostępna tylko, gdy działa jej serwer mobilny na komputerze.
- Instalacja sprawdzana automatycznie na arm64 (GitHub Actions: Ubuntu z systemd oraz Debian bookworm i trixie — podstawy Raspberry Pi OS); **nie na fizycznym Raspberry Pi** — pierwszy test jest u Ciebie. Na 3B+ (1 GB RAM) zostaje sporo zapasu: sam JARVIS zajmował w teście ok. 100 MB pamięci (pomiar na PC x86, na ARM podobnie, ale nie mierzone); pierwszy start po instalacji trwa dłużej.
