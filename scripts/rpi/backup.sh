#!/usr/bin/env bash
# Spójna kopia bazy JARVIS-a (sqlite .backup działa przy pracującym JARVIS-ie) + usuwanie najstarszych.
# Użycie: backup.sh <baza> <folder kopii> <ile kopii zostawić>
set -euo pipefail
# Every copy must count as newer than the ones before it, also when the clock went back after a power cut: nightly rotation
# and the repair before start (jarvis/db_check.py) go by this time. The same rule is in install.sh, backup.sh and db_check.stamp.
stamp_newest() {
  local newest
  newest=$(find "$(dirname "$1")" -maxdepth 1 -name '*.sqlite3' ! -name 'uszkodzona-*' ! -samefile "$1" -printf '%T@\n' | cut -d. -f1 | sort -n | tail -1)
  if [ -n "$newest" ] && [ "$(stat -c %Y "$1")" -le "$newest" ]; then touch -d "@$((newest + 1))" "$1"; fi
}
db=$1; folder=$2; keep=${3:-14}
[ -f "$db" ] || { echo "Brak bazy $db — nic do skopiowania"; exit 0; }
mkdir -p "$folder"
target="$folder/nightly-$(date +%Y%m%d-%H%M%S).sqlite3"
umask 077
sqlite3 "$db" ".backup '$target'"
# a copy is one self-contained file (no -wal/-shm next to it)
sqlite3 "$target" 'PRAGMA journal_mode=DELETE;' >/dev/null
[ "$(sqlite3 "$target" 'PRAGMA integrity_check;' | head -1)" = ok ] || { echo "Kopia $target uszkodzona"; rm -f "$target"; exit 1; }
stamp_newest "$target"
ls -1t "$folder"/nightly-*.sqlite3 2>/dev/null | tail -n +$((keep + 1)) | while read -r old; do rm -f "$old" "$old-wal" "$old-shm"; done
echo "Kopia: $target"
