#!/usr/bin/env bash
# Spójna kopia bazy JARVIS-a (sqlite .backup działa przy pracującym JARVIS-ie) + usuwanie najstarszych.
# Użycie: backup.sh <baza> <folder kopii> <ile kopii zostawić>
set -euo pipefail
db=$1; folder=$2; keep=${3:-14}
[ -f "$db" ] || { echo "Brak bazy $db — nic do skopiowania"; exit 0; }
mkdir -p "$folder"
target="$folder/nightly-$(date +%Y%m%d-%H%M%S).sqlite3"
umask 077
sqlite3 "$db" ".backup '$target'"
# a copy is one self-contained file (no -wal/-shm next to it)
sqlite3 "$target" 'PRAGMA journal_mode=DELETE;' >/dev/null
[ "$(sqlite3 "$target" 'PRAGMA integrity_check;' | head -1)" = ok ] || { echo "Kopia $target uszkodzona"; rm -f "$target"; exit 1; }
ls -1t "$folder"/nightly-*.sqlite3 2>/dev/null | tail -n +$((keep + 1)) | while read -r old; do rm -f "$old" "$old-wal" "$old-shm"; done
echo "Kopia: $target"
