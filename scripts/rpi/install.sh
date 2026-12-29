#!/usr/bin/env bash
# JARVIS OS — instalacja i aktualizacja na Raspberry Pi (64-bit Raspberry Pi OS / Debian arm64).
#
#   sudo ./install.sh                         instalacja albo aktualizacja z tej paczki
#   sudo ./install.sh --import-db jarvis.db --import-env .env
#                                             to samo + przeniesienie bazy i ustawień z komputera (Windows)
#   sudo ./install.sh --rollback              powrót do poprzedniej wersji
#   sudo ./install.sh --status                stan usługi, wersja, kopie zapasowe
#
# Paczka zawiera: app/ (JARVIS), python/ (CPython 3.12), wheels/ (biblioteki arm64), tools/go2rtc.
# Dane: /var/lib/jarvis (baza, kopie), ustawienia: /etc/jarvis/jarvis.env, program: /opt/jarvis-os.
# JARVIS słucha tylko na 127.0.0.1 — z innych urządzeń wchodzisz przez Tailscale (patrz docs/RASPBERRY-PI.md).
set -euo pipefail

PREFIX=${JARVIS_PREFIX:-/opt/jarvis-os}
DATA=${JARVIS_DATA:-/var/lib/jarvis}
ETC=${JARVIS_ETC:-/etc/jarvis}
SERVICE_USER=jarvis
PORT=${JARVIS_PORT:-17321}
PKG=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
SYSTEMD=1
IMPORT_DB=""
IMPORT_ENV=""
ACTION=install

say() { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mBłąd:\033[0m %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --import-db) IMPORT_DB=${2:-}; [ -n "$IMPORT_DB" ] || die "Podaj plik bazy: --import-db jarvis.db"; shift 2 ;;
    --import-env) IMPORT_ENV=${2:-}; [ -n "$IMPORT_ENV" ] || die "Podaj plik: --import-env .env"; shift 2 ;;
    --rollback) ACTION=rollback; shift ;;
    --status) ACTION=status; shift ;;
    --no-systemd) SYSTEMD=0; shift ;;   # testy w kontenerze bez systemd
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) die "Nieznana opcja: $1" ;;
  esac
done

[ "$(id -u)" -eq 0 ] || die "Uruchom przez sudo: sudo $0 $*"

# Every copy must count as newer than the ones before it, also when the clock went back after a power cut: nightly rotation
# and the repair before start (jarvis/db_check.py) go by this time. The same rule is in install.sh, backup.sh and db_check.stamp.
stamp_newest() {
  local newest
  newest=$(find "$(dirname "$1")" -maxdepth 1 -name '*.sqlite3' ! -name 'uszkodzona-*' ! -samefile "$1" -printf '%T@\n' | cut -d. -f1 | sort -n | tail -1)
  if [ -n "$newest" ] && [ "$(stat -c %Y "$1")" -le "$newest" ]; then touch -d "@$((newest + 1))" "$1"; fi
}

backup_db() {   # backup_db <prefix> — consistent single-file copy of the live DB, readable only by jarvis
  local target="$DATA/backups/$1-$(date +%Y%m%d-%H%M%S).sqlite3"
  (umask 077; sqlite3 "$DATA/jarvis.db" ".backup '$target'" && sqlite3 "$target" 'PRAGMA journal_mode=DELETE;' >/dev/null) || die "Nie udało się zrobić kopii bazy"
  chown "$SERVICE_USER":"$SERVICE_USER" "$target"
  stamp_newest "$target"
  echo "$target"
}

wait_ready() {
  for _ in $(seq 1 90); do
    if curl -fsS "http://127.0.0.1:$PORT/ready" >/dev/null 2>&1; then return 0; fi
    sleep 1
  done
  return 1
}

restart() {
  if [ "$SYSTEMD" -eq 1 ]; then
    systemctl daemon-reload
    systemctl enable --now jarvis-backup.timer >/dev/null
    systemctl enable jarvis.service >/dev/null
    if [ -f /etc/systemd/system/jarvis-usb.path ]; then
      systemctl enable --now jarvis-usb.path >/dev/null
      systemctl start --no-block jarvis-usb.service   # list the connected USB sticks for the panel
    fi
    systemctl restart jarvis.service
  fi
}

if [ "$ACTION" = status ]; then
  echo "Wersja: $(cat "$PREFIX/current/VERSION" 2>/dev/null || echo brak)"
  echo "Poprzednia: $(cat "$PREFIX/previous/VERSION" 2>/dev/null || echo brak)"
  [ "$SYSTEMD" -eq 1 ] && systemctl --no-pager --lines=5 status jarvis.service || true
  curl -fsS "http://127.0.0.1:$PORT/health" && echo
  echo "Ostatnie kopie bazy:"; ls -1t "$DATA/backups" 2>/dev/null | head -5 || true
  exit 0
fi

if [ "$ACTION" = rollback ]; then
  [ -L "$PREFIX/previous" ] || die "Brak poprzedniej wersji do przywrócenia."
  current=$(readlink -f "$PREFIX/current"); previous=$(readlink -f "$PREFIX/previous")
  say "Przywracam $(cat "$previous/VERSION") (zamiast $(cat "$current/VERSION"))"
  ln -sfn "$previous" "$PREFIX/current.new" && mv -Tf "$PREFIX/current.new" "$PREFIX/current"
  ln -sfn "$current" "$PREFIX/previous.new" && mv -Tf "$PREFIX/previous.new" "$PREFIX/previous"
  say "Uwaga: baza mogła zostać już zaktualizowana przez nowszą wersję — kopia sprzed aktualizacji jest w $DATA/backups."
  restart
  wait_ready && say "JARVIS działa." || die "JARVIS nie wstał — zobacz: journalctl -u jarvis -n 50"
  exit 0
fi

# ---------------------------------------------------------------------------------------- install / update
[ -f "$PKG/VERSION" ] && [ -d "$PKG/app/jarvis" ] && [ -x "$PKG/python/bin/python3" ] || die "Uruchom skrypt z rozpakowanej paczki JARVIS (app/, python/, wheels/)."
VERSION=$(cat "$PKG/VERSION")
ARCH=$(uname -m)
PKG_ARCH=$(cat "$PKG/ARCH")
[ "$ARCH" = "$PKG_ARCH" ] || die "Ta paczka jest dla $PKG_ARCH, a ten system to $ARCH. Na Raspberry Pi potrzebny jest 64-bitowy Raspberry Pi OS (aarch64)."
say "JARVIS OS $VERSION → $PREFIX (dane: $DATA)"

if ! { command -v ffmpeg && command -v sqlite3 && command -v curl; } >/dev/null 2>&1 && command -v apt-get >/dev/null 2>&1; then
  say "Pakiety systemowe (ffmpeg, sqlite3, curl)"
  DEBIAN_FRONTEND=noninteractive apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends ffmpeg sqlite3 curl ca-certificates >/dev/null
fi
for tool in curl sqlite3 ffmpeg; do command -v $tool >/dev/null || die "Brak programu $tool"; done

# A new memory card and the USB stick with copies in the port: bring everything back without asking for any file.
if [ ! -f "$DATA/jarvis.db" ] && [ -z "$IMPORT_DB$IMPORT_ENV" ] && command -v lsblk >/dev/null; then
  USB_COPY=$(mktemp -d); trap 'rm -rf "$USB_COPY"' EXIT
  if found=$("$PKG/python/bin/python3" -I -B "$PKG/app/jarvis/usb_backup.py" restore "$USB_COPY"); then
    say "Na pendrivie jest kopia JARVIS-a ($found) — odtwarzam z niej bazę i ustawienia"
    IMPORT_DB="$USB_COPY/jarvis.db"
    [ ! -f "$USB_COPY/jarvis.env" ] || IMPORT_ENV="$USB_COPY/jarvis.env"
  elif [ $? -ne 3 ]; then
    die "${found:-Nie udało się sprawdzić pamięci USB.} Aby zacząć od pustej bazy, wyjmij pendrive i uruchom instalator jeszcze raz."
  fi
fi

if [ -n "$IMPORT_ENV" ]; then
  [ -f "$IMPORT_ENV" ] || die "Nie ma pliku $IMPORT_ENV"
  sed '1s/^\xEF\xBB\xBF//' "$IMPORT_ENV" | tr -d '\r' | grep -E '^JARVIS_API_KEY=.{24,}' >/dev/null || die "W $IMPORT_ENV nie ma klucza JARVIS_API_KEY — to nie jest plik .env JARVIS-a"
fi

if [ -n "$IMPORT_DB" ]; then
  [ -f "$IMPORT_DB" ] || die "Nie ma pliku $IMPORT_DB"
  [ ! -f "$IMPORT_DB-wal" ] || [ ! -s "$IMPORT_DB-wal" ] || die "Obok $IMPORT_DB leży niepusty plik -wal — zamknij JARVIS-a na komputerze i skopiuj bazę jeszcze raz"
  check=$(sqlite3 "file:$IMPORT_DB?mode=ro" 'PRAGMA integrity_check;' 2>&1 | head -1 || true)
  [ "$check" = ok ] || die "Plik $IMPORT_DB nie jest poprawną bazą SQLite ($check)"
  tables=$(sqlite3 "file:$IMPORT_DB?mode=ro" "SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN ('device_config','audit')" 2>/dev/null || echo 0)
  [ "$tables" = 2 ] || die "Plik $IMPORT_DB nie wygląda na bazę JARVIS-a"
  say "Baza do przeniesienia sprawdzona: $IMPORT_DB (wersja schematu $(sqlite3 "file:$IMPORT_DB?mode=ro" 'PRAGMA user_version;'))"
fi

id "$SERVICE_USER" >/dev/null 2>&1 || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin "$SERVICE_USER"
install -d -m 750 -o "$SERVICE_USER" -g "$SERVICE_USER" "$DATA" "$DATA/backups"
install -d -m 755 "$PREFIX/releases"
install -d -m 750 -g "$SERVICE_USER" "$ETC"

release="$PREFIX/releases/$VERSION-$(date +%Y%m%d%H%M%S)"
say "Kopiuję program do $release"
mkdir -p "$release"
cp -a "$PKG/app" "$PKG/python" "$PKG/VERSION" "$release/"
[ -d "$PKG/tools" ] && cp -a "$PKG/tools" "$release/"
say "Środowisko Pythona i biblioteki (bez internetu, z paczki)"
"$release/python/bin/python3" -m venv "$release/venv"
"$release/venv/bin/pip" install --quiet --no-index --find-links "$PKG/wheels" -r "$release/app/requirements.lock"
"$release/venv/bin/python" -c "import fastapi, uvicorn, pydantic, httpx, websockets, twilio, tinytuya" || die "Biblioteki nie zainstalowały się poprawnie"
chown -R root:root "$release"

if [ ! -f "$ETC/jarvis.env" ]; then
  say "Nowe ustawienia $ETC/jarvis.env (klucz właściciela wygenerowany)"
  key=$("$release/venv/bin/python" -c 'import secrets; print(secrets.token_urlsafe(32))')
  umask 027
  cat > "$ETC/jarvis.env" <<EOF
# JARVIS OS na Raspberry Pi — zmiany wymagają: sudo systemctl restart jarvis
JARVIS_API_KEY=$key
JARVIS_DB=$DATA/jarvis.db
JARVIS_PORT=$PORT
# Panel i API przez Tailscale (konta z 2FA); klucz właściciela działa tylko lokalnie (ssh -L)
JARVIS_REMOTE_ACCESS=true
JARVIS_GO2RTC_BIN=$PREFIX/current/tools/go2rtc
JARVIS_FFMPEG_BIN=$(command -v ffmpeg)
EOF
  chown root:"$SERVICE_USER" "$ETC/jarvis.env"; chmod 640 "$ETC/jarvis.env"
  FIRST_KEY=$key
fi

if [ -n "$IMPORT_ENV" ]; then
  # Windows .env: keep the owner key and integration settings, never the Windows paths (DB, tools, models, remote policy)
  keep=$(mktemp)
  grep -E '^(JARVIS_DB|JARVIS_PORT|JARVIS_REMOTE_ACCESS|JARVIS_GO2RTC_BIN|JARVIS_FFMPEG_BIN|JARVIS_WAKE_MODELS)=' "$ETC/jarvis.env" > "$keep"
  { echo "# JARVIS OS na Raspberry Pi — zmiany wymagają: sudo systemctl restart jarvis"
    echo "# przeniesione ($(basename "$IMPORT_ENV"), $(date +%F))"
    tr -d '\r' < "$IMPORT_ENV" | sed '1s/^\xEF\xBB\xBF//' | grep -E '^[A-Z][A-Z0-9_]*=' | grep -Ev '^(JARVIS_DB|JARVIS_PORT|JARVIS_REMOTE_ACCESS|JARVIS_GO2RTC_BIN|JARVIS_FFMPEG_BIN|JARVIS_WAKE_MODELS|JARVIS_LOCAL_HOSTS)='
    echo "# zarządzane przez install.sh"
    cat "$keep"; } > "$ETC/jarvis.env.new"
  rm -f "$keep"
  [ -f "$ETC/jarvis.env" ] && cp -p "$ETC/jarvis.env" "$ETC/jarvis.env.before-import"
  chown root:"$SERVICE_USER" "$ETC/jarvis.env.new"; chmod 640 "$ETC/jarvis.env.new"; mv -f "$ETC/jarvis.env.new" "$ETC/jarvis.env"
  unset FIRST_KEY
  say "Ustawienia przeniesione (klucz właściciela bez zmian; poprzednie: $ETC/jarvis.env.before-import)"
fi

if [ -n "$IMPORT_DB" ]; then
  [ "$SYSTEMD" -eq 1 ] && systemctl stop jarvis.service 2>/dev/null || true
  if [ -f "$DATA/jarvis.db" ]; then
    say "Dotychczasowa baza zapisana jako $(backup_db before-import)"
  fi
  rm -f "$DATA/jarvis.db-wal" "$DATA/jarvis.db-shm"
  install -m 600 -o "$SERVICE_USER" -g "$SERVICE_USER" "$IMPORT_DB" "$DATA/jarvis.db"
  # a copy of the new data right away: without it a damaged file before the first night would bring back the old ones
  imported="$DATA/backups/imported-$(date +%Y%m%d-%H%M%S).sqlite3"
  install -m 600 -o "$SERVICE_USER" -g "$SERVICE_USER" "$IMPORT_DB" "$imported"
  stamp_newest "$imported"
  if [ -f "${USB_COPY:-}/usb-approved" ]; then install -m 600 -o "$SERVICE_USER" -g "$SERVICE_USER" "$USB_COPY/usb-approved" "$DATA/usb-approved"; fi
  say "Baza przeniesiona (JARVIS dostosuje ją do swojej wersji przy starcie, z kopią zapasową)."
fi

if [ -z "$IMPORT_DB" ] && [ -f "$DATA/jarvis.db" ] && [ -L "$PREFIX/current" ]; then
  say "Kopia bazy przed aktualizacją: $(backup_db before-update)"
fi

if [ -L "$PREFIX/current" ]; then ln -sfn "$(readlink -f "$PREFIX/current")" "$PREFIX/previous.new" && mv -Tf "$PREFIX/previous.new" "$PREFIX/previous"; fi
ln -sfn "$release" "$PREFIX/current.new" && mv -Tf "$PREFIX/current.new" "$PREFIX/current"

if [ "$SYSTEMD" -eq 1 ]; then
  say "Usługi systemd (start przy włączeniu, restart po awarii, kopia bazy co noc)"
  for unit in jarvis.service jarvis-backup.service jarvis-backup.timer jarvis-usb.service jarvis-usb.path; do
    sed -e "s#@PREFIX@#$PREFIX#g" -e "s#@DATA@#$DATA#g" -e "s#@ETC@#$ETC#g" -e "s#@PORT@#$PORT#g" \
      "$release/app/scripts/rpi/$unit" > "/etc/systemd/system/$unit"
  done
  install -m 755 "$release/app/scripts/rpi/backup.sh" "$PREFIX/backup.sh"
  install -m 644 "$release/app/scripts/rpi/99-jarvis-usb.rules" /etc/udev/rules.d/99-jarvis-usb.rules
  udevadm control --reload 2>/dev/null || true
  restart
  if wait_ready; then say "JARVIS działa: $(curl -fsS "http://127.0.0.1:$PORT/health")"
  else die "JARVIS nie wstał — zobacz: journalctl -u jarvis -n 50   (powrót: sudo $0 --rollback)"; fi
fi

# keep the current, the previous and one more release
ls -1dt "$PREFIX"/releases/* 2>/dev/null | tail -n +4 | while read -r old; do
  [ "$(readlink -f "$PREFIX/current")" = "$old" ] || [ "$(readlink -f "$PREFIX/previous" 2>/dev/null)" = "$old" ] || rm -rf "$old"
done

echo
if [ "$SYSTEMD" -eq 1 ]; then say "Gotowe. JARVIS OS $VERSION uruchamia się sam po włączeniu Raspberry Pi."; else say "Zainstalowano JARVIS OS $VERSION (bez systemd — uruchom ręcznie)."; fi
if [ -n "${FIRST_KEY:-}" ]; then
  echo "   Klucz właściciela (do pierwszej konfiguracji przez SSH, zapisz go): $FIRST_KEY"
fi
echo "   Dalej: docs/RASPBERRY-PI.md — Tailscale, pierwsze logowanie, adres dla Siri i Twilio."
