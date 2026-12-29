"""CL-306: a Raspberry Pi that nobody watches: damaged database, clock, watchdog, supply."""
import asyncio
from datetime import datetime
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

from jarvis import db_check, host
from jarvis.main import create_app

KEY = 'host-owner-key-32-characters-xxxxx'
HEAD = {'X-Jarvis-Key': KEY}
SCRIPT = Path(db_check.__file__)


def make(path, text='dane'):
    c = sqlite3.connect(path)
    c.executescript('CREATE TABLE device_config(id TEXT); CREATE TABLE audit(id INTEGER); CREATE TABLE notes(text TEXT)')
    c.executemany('INSERT INTO notes VALUES(?)', [(text + 'x' * 500,)] * 200)
    c.commit()
    c.close()


def note(path):
    c = sqlite3.connect(path)
    try:
        return c.execute('SELECT text FROM notes LIMIT 1').fetchone()[0][:4]
    finally:
        c.close()


def spoil(path, start=4096, size=40000):
    with open(path, 'r+b') as f:
        f.seek(start)
        f.write(os.urandom(size))


@pytest.fixture
def place(tmp_path):
    folder = tmp_path / 'backups'
    folder.mkdir()
    make(tmp_path / 'jarvis.db', 'live')
    for number, (name, text) in enumerate((('nightly-1.sqlite3', 'old1'), ('nightly-2.sqlite3', 'new2'))):
        make(folder / name, text)
        os.utime(folder / name, (1000 + number, 1000 + number))
    return tmp_path / 'jarvis.db', folder


def test_a_good_or_missing_database_is_not_touched(place):
    database, folder = place
    before = database.read_bytes()
    assert db_check.repair(database, folder) == 'good' and database.read_bytes() == before
    database.unlink()
    assert db_check.repair(database, folder) == 'missing' and not database.exists()


@pytest.mark.parametrize('start', [0, 4096])   # not a database at all, or damaged pages
def test_a_damaged_database_is_replaced_with_the_newest_good_copy(place, start):
    database, folder = place
    spoil(database, start)
    broken = database.read_bytes()
    Path(str(database) + '-wal').write_bytes(b'stare')
    assert db_check.repair(database, folder, datetime(2026, 12, 29, 3, 0)) == 'restored'
    assert note(database) == 'new2' and (folder / 'nightly-2.sqlite3').exists()
    assert (folder / 'uszkodzona-20261229-030000.sqlite3').read_bytes() == broken
    if os.name != 'nt':
        assert database.stat().st_mode & 0o777 == 0o600
    assert db_check.repair(database, folder) == 'good'


def test_a_damaged_copy_is_skipped_and_without_any_nothing_changes(place):
    database, folder = place
    spoil(database)
    spoil(folder / 'nightly-2.sqlite3')
    assert db_check.repair(database, folder) == 'restored' and note(database) == 'old1'
    spoil(database)
    spoil(folder / 'nightly-1.sqlite3')
    broken = database.read_bytes()
    assert db_check.repair(database, folder) == 'no-copy' and database.read_bytes() == broken


def test_the_file_just_kept_survives_a_clock_that_went_back(place):
    database, folder = place
    for day in (5, 6, 7):
        (folder / f'uszkodzona-203001{day:02}-000000.sqlite3').write_bytes(b'x')
    for number in (1, 2):
        spoil(database)
        broken = database.read_bytes()
        assert db_check.repair(database, folder, datetime(2026, 1, 1)) == 'restored'
        assert broken in [p.read_bytes() for p in folder.glob('uszkodzona-20260101-*.sqlite3')]
        assert len(list(folder.glob('uszkodzona-*.sqlite3'))) == 3


@pytest.mark.parametrize('name', ['before-import-3.sqlite3', 'imported-3.sqlite3', 'before-update-3.sqlite3', 'before-schema19-x.sqlite3'])
def test_every_kind_of_copy_counts_and_the_newest_wins(place, name):
    database, folder = place
    make(folder / name, 'last')
    os.utime(folder / name, (2000, 2000))
    spoil(database)
    assert db_check.repair(database, folder) == 'restored' and note(database) == 'last'


@pytest.mark.skipif(os.name == 'nt', reason='folders are flushed on Linux')
def test_the_damaged_file_is_on_the_card_before_anything_is_replaced(place, monkeypatch):
    database, folder = place
    spoil(database)
    Path(str(database) + '-wal').write_bytes(b'stare')
    steps, fsync, unlink, replace = [], os.fsync, Path.unlink, os.replace
    monkeypatch.setattr(db_check.os, 'fsync', lambda fd: (steps.append(Path(os.readlink(f'/proc/self/fd/{fd}')).name), fsync(fd))[1])
    monkeypatch.setattr(Path, 'unlink', lambda self, **k: (steps.append('usun ' + self.name), unlink(self, **k))[1])
    monkeypatch.setattr(db_check.os, 'replace', lambda a, b: (steps.append('podmien'), replace(a, b))[1])
    assert db_check.repair(database, folder, datetime(2026, 12, 29, 3, 0)) == 'restored'
    kept = 'uszkodzona-20261229-030000.sqlite3'
    first = min(i for i, step in enumerate(steps) if step.startswith('usun') or step == 'podmien')
    assert kept in steps[:first] and steps.index(kept) < steps.index('backups') < first
    assert steps.index('jarvis.db.new') < first and steps[steps.index('podmien') + 1] == database.parent.name


def test_a_new_copy_is_the_newest_whatever_the_clock_says(place):
    database, folder = place
    for number, name in enumerate(('before-schema19-a.sqlite3', 'imported-9.sqlite3', 'nightly-9.sqlite3')):
        make(folder / name, f'new{number}')
        os.utime(folder / name, (500, 500))   # the clock went back
        db_check.stamp(folder / name)
        assert note(db_check.newest_good(folder)) == f'new{number}'
    (folder / 'uszkodzona-1.sqlite3').write_bytes(b'x')   # newer, but not a copy
    make(folder / 'nightly-10.sqlite3', 'last')
    before = (folder / 'nightly-10.sqlite3').stat().st_mtime
    db_check.stamp(folder / 'nightly-10.sqlite3')
    assert (folder / 'nightly-10.sqlite3').stat().st_mtime == before   # a right clock is left alone


def test_a_busy_database_is_not_called_damaged(place, monkeypatch):
    database, folder = place

    def busy(*args, **kw):
        raise sqlite3.OperationalError('database is locked')
    monkeypatch.setattr(db_check.sqlite3, 'connect', busy)
    assert db_check.repair(database, folder) == 'unknown'


@pytest.mark.parametrize('step', ['copy2', 'copyfile', 'replace'])
def test_a_power_cut_during_the_repair_loses_nothing(place, monkeypatch, step):
    database, folder = place
    spoil(database)
    module = os if step == 'replace' else shutil
    with monkeypatch.context() as m:
        m.setattr(module, step, lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            db_check.repair(database, folder)
    assert database.exists()
    assert db_check.repair(database, folder) == 'restored' and note(database) == 'new2'


def test_it_runs_as_a_plain_file_without_our_libraries(place):
    database, folder = place
    spoil(database)
    result = subprocess.run([sys.executable, '-I', '-S', str(SCRIPT), str(database), str(folder)], capture_output=True, text=True, encoding='utf-8', env={**os.environ, 'PYTHONIOENCODING': 'ascii'})
    assert result.returncode == 0, result.stderr
    assert 'przywrócono' in result.stdout and note(database) == 'new2'


def test_the_owner_is_told_once_that_the_database_was_replaced(tmp_path):
    database = tmp_path / 'jarvis.db'
    with TestClient(create_app(database, KEY)):
        pass
    (tmp_path / 'backups').mkdir(exist_ok=True)
    c = sqlite3.connect(database)
    c.execute('PRAGMA journal_mode=DELETE')
    c.close()
    shutil.copy(database, tmp_path / 'backups/nightly-1.sqlite3')
    spoil(database)
    assert db_check.repair(database, tmp_path / 'backups') == 'restored'
    for _ in range(2):
        with TestClient(create_app(database, KEY), base_url='http://127.0.0.1:17321') as client:
            rows = [r for r in client.get('/api/v1/notifications', headers=HEAD).json() if 'uszkodzona' in r['message']]
            assert len(rows) == 1 and 'uszkodzona-' in rows[0]['message']


# ------------------------------------------------------------------ the computer

def tree(root, **files):
    for path, text in files.items():
        file = root / path.replace('__', '/')
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
    return root


def test_the_clock_is_not_trusted_before_the_network_time(tmp_path):
    assert host.clock_trusted(tmp_path) is True   # a computer where systemd does not keep the time
    (tmp_path / 'run/systemd/timesync').mkdir(parents=True)
    assert host.clock_trusted(tmp_path) is False
    (tmp_path / 'run/systemd/timesync/synchronized').touch()
    assert host.clock_trusted(tmp_path) is True


@pytest.mark.skipif(os.name == 'nt', reason='the Raspberry folder has a colon in its name')
@pytest.mark.parametrize('bits, expected', [('0', (False, False)), ('50005', (True, True)), ('50000', (False, True)), ('80008', (False, False)), ('x', None)])
def test_supply_problems_are_read_from_the_raspberry(tmp_path, bits, expected):
    folder = tmp_path / 'sys/devices/platform/soc/soc:firmware'
    folder.mkdir(parents=True)
    (folder / 'get_throttled').write_text(bits + '\n')
    assert host._supply(tmp_path) == expected


def test_the_report_names_what_needs_the_owner(tmp_path):
    root = tree(tmp_path / 'root', sys__class__thermal__thermal_zone0__temp='81200\n', sys__class__hwmon__hwmon1__name='rpi_volt', sys__class__hwmon__hwmon1__in0_lcrit_alarm='1')
    (root / 'run/systemd/timesync').mkdir(parents=True)
    data = tmp_path / 'data'
    (data / 'backups').mkdir(parents=True)
    (data / 'backups/nightly-1.sqlite3').touch()
    late = (data / 'backups/nightly-1.sqlite3').stat().st_mtime + 10 * 86400
    found = host.report(data, root, late)
    assert found['celsius'] == 81.2 and [p.split()[0] for p in found['problems'] if 'dysku' not in p] == ['Procesor', 'Zasilacz', 'Zegar']
    (root / 'run/systemd/timesync/synchronized').touch()
    assert any('kopia bazy' in p for p in host.report(data, root, late)['problems'])
    empty = host.report(data, tmp_path / 'nic', late - 10 * 86400)
    assert empty['celsius'] is None and empty['low_voltage_now'] is None and empty['clock_trusted'] is True


def test_the_report_is_for_the_owner(tmp_path):
    with TestClient(create_app(tmp_path / 'h.db', KEY), base_url='http://127.0.0.1:17321') as client:
        assert client.get('/api/v1/system/host').status_code == 401
        assert client.get('/api/v1/system/host', headers=HEAD).json()['disk_free'] > 0


@pytest.mark.skipif(not hasattr(socket, 'AF_UNIX') or os.name == 'nt', reason='systemd runs on Linux')
def test_the_watchdog_reports_while_the_program_answers(tmp_path, monkeypatch):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as server:
        server.bind(str(tmp_path / 's'))
        server.settimeout(2)
        monkeypatch.setenv('NOTIFY_SOCKET', str(tmp_path / 's'))
        real = asyncio.sleep
        monkeypatch.setattr(host.asyncio, 'sleep', lambda seconds: real(0.01))

        async def scenario():
            task = asyncio.create_task(host.watchdog())
            await real(0.05)
            task.cancel()
        asyncio.run(scenario())
        assert server.recv(200) == b'WATCHDOG_USEC=180000000\nWATCHDOG=1' and server.recv(200) == b'WATCHDOG=1'


def test_without_systemd_the_watchdog_ends_at_once(monkeypatch):
    monkeypatch.delenv('NOTIFY_SOCKET', raising=False)
    asyncio.run(asyncio.wait_for(host.watchdog(), 1))
