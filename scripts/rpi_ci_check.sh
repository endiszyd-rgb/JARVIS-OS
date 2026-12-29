#!/usr/bin/env bash
# CI check of the Raspberry Pi package on a machine with systemd (GitHub ubuntu-24.04-arm runner):
# install → service up → crash restart → nightly backup → DB import → update → rollback.
# Usage: sudo scripts/rpi_ci_check.sh <unpacked package folder> <report.json>
set -euo pipefail
PKG=$1; REPORT=$2
PORT=17321
ready() { for _ in $(seq 1 90); do curl -fsS "http://127.0.0.1:$PORT/ready" >/dev/null 2>&1 && return 0; sleep 1; done; journalctl -u jarvis -n 80 --no-pager; return 1; }
step() { printf '\n\033[1;35m### %s\033[0m\n' "$*"; }

step "1. Pierwsza instalacja"
"$PKG/install.sh"
systemctl is-enabled jarvis.service jarvis-backup.timer
systemctl is-active jarvis.service
ready
health=$(curl -fsS "http://127.0.0.1:$PORT/health")
echo "$health"
[ "$(stat -c '%U %a' /etc/jarvis/jarvis.env)" = "root 640" ]
key=$(sed -n 's/^JARVIS_API_KEY=//p' /etc/jarvis/jarvis.env)
[ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$PORT/control/)" = 200 ]
curl -fsS -H "X-Jarvis-Key: $key" -H 'content-type: application/json' -X POST "http://127.0.0.1:$PORT/api/v1/tasks" \
  -d '{"text":"CI: zadanie sprzed aktualizacji"}' >/dev/null
# the service runs as the unprivileged jarvis user and listens on localhost only
[ "$(ps -o user= -p "$(systemctl show -p MainPID --value jarvis)")" = jarvis ]
ss -ltnp | grep ":$PORT " | grep -q '127.0.0.1'
/opt/jarvis-os/current/tools/go2rtc -version

step "2. Restart po awarii (kill -9)"
pid=$(systemctl show -p MainPID --value jarvis)
kill -9 "$pid"; sleep 12
ready
[ "$(systemctl show -p MainPID --value jarvis)" != "$pid" ]

step "3. Nocna kopia bazy"
systemctl start jarvis-backup.service
ls -la /var/lib/jarvis/backups
ls /var/lib/jarvis/backups/nightly-*.sqlite3 >/dev/null
[ "$(sqlite3 "$(ls -1t /var/lib/jarvis/backups/nightly-*.sqlite3 | head -1)" 'PRAGMA integrity_check;')" = ok ]

step "3a. Zawieszony program"
mkdir -p /run/systemd/system/jarvis.service.d
printf '[Service]\nEnvironment=JARVIS_WATCHDOG_SECONDS=30\n' > /run/systemd/system/jarvis.service.d/ci.conf
systemctl daemon-reload; systemctl restart jarvis; ready
pid=$(systemctl show -p MainPID --value jarvis)
sleep 45
[ "$(systemctl show -p MainPID --value jarvis)" = "$pid" ]   # it reports that it answers
kill -STOP "$pid"; sleep 80   # 30 s without an answer, 20 s to stop, 10 s pause, start
[ "$(systemctl show -p MainPID --value jarvis)" != "$pid" ]
ready
rm -r /run/systemd/system/jarvis.service.d; systemctl daemon-reload; systemctl restart jarvis; ready

step "3b. Baza uszkodzona po zaniku prądu"
systemctl stop jarvis
rm -f /var/lib/jarvis/jarvis.db-wal /var/lib/jarvis/jarvis.db-shm
dd if=/dev/urandom of=/var/lib/jarvis/jarvis.db bs=1024 seek=4 count=40 conv=notrunc status=none
systemctl start jarvis; ready
[ "$(sqlite3 /var/lib/jarvis/jarvis.db 'PRAGMA integrity_check;' | head -1)" = ok ]
curl -fsS -H "X-Jarvis-Key: $key" "http://127.0.0.1:$PORT/api/v1/tasks" | grep -q 'CI: zadanie sprzed aktualizacji'
curl -fsS -H "X-Jarvis-Key: $key" "http://127.0.0.1:$PORT/api/v1/notifications" | grep -q 'uszkodzona'
ls /var/lib/jarvis/backups/uszkodzona-*.sqlite3 >/dev/null

step "4. Przeniesienie bazy i .env z komputera"
sqlite3 /var/lib/jarvis/jarvis.db ".backup '/tmp/windows.db'"
sqlite3 /tmp/windows.db "UPDATE owner_tasks SET text='CI: zadanie z komputera'"
printf '\xEF\xBB\xBFJARVIS_API_KEY=WindowsOwnerKey_0123456789abcdefXYZ\r\nJARVIS_DB=C:\\JARVIS\\jarvis.db\r\nAUTOLOGIKA_URL=http://192.168.1.20:8787\r\n' > /tmp/windows.env
"$PKG/install.sh" --import-db /tmp/windows.db --import-env /tmp/windows.env
ready
tasks=$(curl -fsS -H "X-Jarvis-Key: WindowsOwnerKey_0123456789abcdefXYZ" "http://127.0.0.1:$PORT/api/v1/tasks")
echo "$tasks" | grep -q 'CI: zadanie z komputera'
grep -q '^AUTOLOGIKA_URL=http://192.168.1.20:8787$' /etc/jarvis/jarvis.env
grep -q '^JARVIS_DB=/var/lib/jarvis/jarvis.db$' /etc/jarvis/jarvis.env
ls /var/lib/jarvis/backups/before-import-*.sqlite3 /var/lib/jarvis/backups/imported-*.sqlite3 >/dev/null
if "$PKG/install.sh" --import-db /etc/hostname 2>/dev/null; then echo "zły plik bazy został przyjęty"; exit 1; fi

step "5. Aktualizacja i powrót do poprzedniej wersji"
before=$(readlink -f /opt/jarvis-os/current)
sleep 1; "$PKG/install.sh"
ready
[ "$(readlink -f /opt/jarvis-os/previous)" = "$before" ]
ls /var/lib/jarvis/backups/before-update-*.sqlite3 >/dev/null
"$PKG/install.sh" --rollback
ready
[ "$(readlink -f /opt/jarvis-os/current)" = "$before" ]
"$PKG/install.sh" --status

step "6. Kopia poza kartą i nowa karta"
export JARVIS_USB_EXTRA_DEVICE
truncate -s 64M /tmp/stick.img; mkfs.vfat -n KLIENT /tmp/stick.img >/dev/null
JARVIS_USB_EXTRA_DEVICE=$(losetup -f --show /tmp/stick.img); udevadm settle
mkdir -p /run/systemd/system/jarvis-usb.service.d
printf '[Service]\nEnvironment=JARVIS_USB_EXTRA_DEVICE=%s\n' "$JARVIS_USB_EXTRA_DEVICE" > /run/systemd/system/jarvis-usb.service.d/ci.conf
systemctl daemon-reload
key=$(sed -n 's/^JARVIS_API_KEY=//p' /etc/jarvis/jarvis.env)
systemctl start jarvis-usb.service
usb() { curl -fsS -H "X-Jarvis-Key: $key" "http://127.0.0.1:$PORT/api/v1/system/host" | python3 -c 'import json,sys; print(json.load(sys.stdin)["offcard"]['"$1"'])'; }
mcopy_list() { mkdir -p /tmp/look; mount -o ro "$JARVIS_USB_EXTRA_DEVICE" /tmp/look; ls -A /tmp/look /tmp/look/JARVIS-kopie 2>/dev/null || true; umount /tmp/look; }
[ -z "$(mcopy_list | grep jarvis- || true)" ]   # connected but not chosen: nothing is written
id=$(usb '"devices"][0]["id"')
curl -fsS -H "X-Jarvis-Key: $key" -H 'content-type: application/json' -X PUT "http://127.0.0.1:$PORT/api/v1/system/offcard" -d "{\"id\":\"$id\"}" >/dev/null
for _ in $(seq 1 60); do [ "$(usb '"last_copy"')" != None ] && break; sleep 1; done   # the click alone starts the copy
[ "$(usb '"last_copy"')" != None ] || { journalctl -u jarvis-usb --no-pager -n 50; cat /var/lib/jarvis-usb/status.json; exit 1; }
curl -fsS -H "X-Jarvis-Key: $key" -H 'content-type: application/json' -X POST "http://127.0.0.1:$PORT/api/v1/tasks" -d '{"text":"CI: zadanie na pendrivie"}' >/dev/null
systemctl start jarvis-backup.service   # the nightly copy brings the stick up to date by itself
for _ in $(seq 1 60); do [ "$(mcopy_list | grep -c 'jarvis-0.*sqlite3$')" -ge 2 ] && break; sleep 1; done
mcopy_list; [ "$(mcopy_list | grep -c 'jarvis-0.*sqlite3$')" -ge 2 ]
systemctl stop jarvis jarvis-usb.path jarvis-backup.timer
rm -rf /var/lib/jarvis /var/lib/jarvis-usb /etc/jarvis /opt/jarvis-os   # the card died
"$PKG/install.sh"
ready
curl -fsS -H "X-Jarvis-Key: $key" "http://127.0.0.1:$PORT/api/v1/tasks" | grep -q 'CI: zadanie na pendrivie'   # the same key and data
[ "$(usb '"chosen"')" = "$id" ]

step "Raport"
python3 - "$REPORT" "$health" <<'EOF'
import json, platform, sys
json.dump({'ok': True, 'machine': platform.machine(), 'health': json.loads(sys.argv[2]),
           'checks': ['install', 'systemd enabled+active', 'runs as jarvis on 127.0.0.1', 'panel 200', 'go2rtc starts',
                      'restart after kill -9', 'nightly backup', 'watchdog restarts a hung program', 'damaged database restored', 'db+env import', 'bad db rejected', 'update', 'rollback', 'copy on a chosen USB stick', 'new card restored from the stick']},
          open(sys.argv[1], 'w'), indent=1)
EOF
cat "$REPORT"
