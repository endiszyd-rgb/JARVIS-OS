"""CL-306: before JARVIS starts on a Raspberry Pi, replace a database damaged by a power cut with the newest good copy.

Run by systemd as a plain file, standard library only: ``python -I db_check.py <database> <backups folder>``.
It acts only on real damage reported by SQLite. A busy, unreadable or missing file is left alone, the damaged file is
always kept, and an interruption at any point leaves either the old file or the complete new one.
"""
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys

CORRUPT, NOT_A_DATABASE = 11, 26
COPIES = ('nightly-*.sqlite3', 'before-update-*.sqlite3', 'before-schema*.sqlite3', 'before-import-*.sqlite3', 'imported-*.sqlite3')
KEEP_DAMAGED = 3
NOTE = 'restored.json'


def damaged(path, *, read_only=False):
    """True: damaged. False: good. None: cannot tell (busy, no rights, disk error) and nothing may be replaced."""
    try:
        target = path.absolute().as_uri() + '?mode=' + ('ro' if read_only else 'rw')
        with closing(sqlite3.connect(target, uri=True, timeout=10)) as c:  # opening it also finishes an interrupted write (WAL)
            return c.execute('PRAGMA quick_check(1)').fetchone()[0] != 'ok'
    except sqlite3.Error as exc:
        return True if (getattr(exc, 'sqlite_errorcode', None) or 0) & 0xff in (CORRUPT, NOT_A_DATABASE) else None
    except OSError:
        return None


def _flush(path):
    with open(path, 'rb+') as f:
        os.fsync(f.fileno())


def _flush_folder(path):
    if os.name == 'nt':
        return  # Windows has no such operation
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def stamp(copy: Path):
    """Make a new copy the newest one, also when the clock went back. The same rule as stamp_newest in scripts/rpi."""
    others = [int(p.stat().st_mtime) for p in copy.parent.glob('*.sqlite3') if p != copy and not p.name.startswith('uszkodzona-')]
    if others and int(copy.stat().st_mtime) <= max(others):
        os.utime(copy, (max(others) + 1,) * 2)


def good_copy(copy: Path):
    """Undamaged and really a JARVIS database: an empty file is a correct, but empty, database for SQLite."""
    if not copy.stat().st_size or damaged(copy, read_only=True) is not False:
        return False
    with closing(sqlite3.connect(copy.absolute().as_uri() + '?mode=ro', uri=True)) as c:
        return c.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN ('device_config','audit')").fetchone()[0] == 2


def newest_good(folder):
    copies = sorted((p for pattern in COPIES for p in folder.glob(pattern)), key=lambda p: p.stat().st_mtime, reverse=True)
    return next((copy for copy in copies if good_copy(copy)), None)


def repair(database: Path, folder: Path, now=None):
    """What was done, as one word for the log: missing, good, unknown, no-copy or restored."""
    if not database.is_file():
        return 'missing'
    state = damaged(database)
    if state is not True:
        return 'good' if state is False else 'unknown'
    copy = newest_good(folder)
    if copy is None:
        return 'no-copy'
    stamp = (now or datetime.now()).strftime('%Y%m%d-%H%M%S')
    side = [Path(str(database) + suffix) for suffix in ('-wal', '-shm')]
    kept = folder / f'uszkodzona-{stamp}.sqlite3'
    number = 1
    while kept.exists():  # the clock may have gone back to a moment already used
        number += 1
        kept = folder / f'uszkodzona-{stamp}-{number}.sqlite3'
    shutil.copy2(database, kept)
    if side[0].is_file():
        shutil.copy2(side[0], Path(str(kept) + '-wal'))
        _flush(Path(str(kept) + '-wal'))
    _flush(kept)
    _flush_folder(folder)  # the damaged file may be the only place with today's data: it is safe on the card before anything changes
    fresh = Path(str(database) + '.new')
    shutil.copyfile(copy, fresh)
    os.chmod(fresh, 0o600)
    _flush(fresh)
    note = database.with_name(NOTE)
    note.write_text(json.dumps({'copy': copy.name, 'copy_time': copy.stat().st_mtime, 'damaged': kept.name}), encoding='utf-8')
    _flush(note)
    for path in side:  # they belong to the damaged file and would damage the copy
        path.unlink(missing_ok=True)
    os.replace(fresh, database)
    _flush_folder(database.parent)
    # never the one just kept: before the network time comes its name may look older than the others
    others = sorted((p for p in folder.glob('uszkodzona-*.sqlite3') if p != kept), reverse=True)
    for old in others[KEEP_DAMAGED - 1:]:
        old.unlink(missing_ok=True)
        Path(str(old) + '-wal').unlink(missing_ok=True)
    return 'restored'


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')  # a console without Polish letters must not end the start
    result = repair(Path(sys.argv[1]), Path(sys.argv[2]))
    print({'restored': 'Baza była uszkodzona: przywrócono ostatnią dobrą kopię, uszkodzony plik jest w folderze kopii.',
           'no-copy': 'Baza jest uszkodzona i nie ma dobrej kopii: nic nie zmieniono.',
           'unknown': 'Nie udało się sprawdzić bazy: nic nie zmieniono.'}.get(result, 'Baza sprawdzona.'))
