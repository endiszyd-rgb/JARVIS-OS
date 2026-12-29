"""CL-306: copies on a USB stick chosen by the owner. The real mount runs in scripts/rpi_ci_check.sh; here a folder is the stick."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

from jarvis import db_check, host, usb_backup
from jarvis.main import create_app
from tests.test_host import HEAD, KEY, make, note, spoil

STICK = {'id': '1234-ABCD', 'name': 'SanDisk Ultra', 'size': 32 * 1024 ** 3, 'path': '/dev/sda1', 'part': 'sda1', 'fstype': 'vfat'}


@pytest.fixture
def pi(tmp_path, monkeypatch):
    class Pi:
        data, state, stick, settings = tmp_path / 'data', tmp_path / 'root/var/lib/jarvis-usb', tmp_path / 'stick', tmp_path / 'jarvis.env'
        root, present, opened = tmp_path / 'root', [STICK], []
        def run(self): return usb_backup.run(self.data, self.settings, self.state, user=None)
        def choose(self): (self.data / usb_backup.APPROVED).write_text(STICK['id'])
        def kept(self): return [p.name for p in usb_backup.copies(self.stick / usb_backup.FOLDER)]
    pi = Pi()
    for folder in (pi.data, pi.state, pi.stick, pi.root / 'sys/class/block/sda1'):
        folder.mkdir(parents=True)
    make(pi.data / 'jarvis.db', 'live')
    pi.settings.write_text('JARVIS_API_KEY=x\n')
    @contextmanager
    def mounted(device, *, write):
        pi.opened.append((device['id'], write))
        yield pi.stick
    monkeypatch.setattr(usb_backup, 'mounted', mounted)
    monkeypatch.setattr(usb_backup, 'devices', lambda listing=None: list(pi.present))
    return pi


def change(pi, text):
    with sqlite3.connect(pi.data / 'jarvis.db') as c:
        c.execute('UPDATE notes SET text=?', (text,))
    c.close()


def disk(**more):
    return {'name': 'sda', 'path': '/dev/sda', 'uuid': None, 'fstype': None, 'size': 9, 'tran': 'usb', 'vendor': 'SanDisk ', 'model': 'Ultra', 'mountpoint': None, 'ro': False,
            'children': [{'name': 'sda1', 'path': '/dev/sda1', 'uuid': '1234-ABCD', 'fstype': 'vfat', 'size': 8, 'tran': None, 'mountpoint': None, 'ro': False}], **more}


def test_only_usb_disks_the_system_does_not_run_from():
    found = usb_backup.devices({'blockdevices': [disk()]})
    assert [(d['id'], d['name'], d['path']) for d in found] == [('1234-ABCD', 'SanDisk Ultra', '/dev/sda1')]
    assert usb_backup.devices({'blockdevices': [disk(tran='mmc')]}) == []
    booted = disk()
    booted['children'].append({'name': 'sda2', 'path': '/dev/sda2', 'uuid': 'aaaa-bbbb', 'fstype': 'ext4', 'size': 8, 'mountpoint': '/', 'ro': False})
    assert usb_backup.devices({'blockdevices': [booted]}) == []
    for change in ({'ro': True}, {'fstype': 'ntfs'}, {'uuid': None}, {'uuid': '../../x'}):
        bad = disk()
        bad['children'][0].update(change)
        assert usb_backup.devices({'blockdevices': [bad]}) == [], change


def test_a_stick_nobody_chose_is_never_opened(pi):
    status = pi.run()
    assert pi.opened == [] and status['last'] is None and [d['id'] for d in status['devices']] == [STICK['id']]


def test_the_chosen_stick_gets_new_copies_and_the_settings(pi):
    pi.choose()
    (pi.stick / 'zdjecia.txt').write_text('moje')
    assert pi.run()['error'] is None and len(pi.kept()) == 1
    assert pi.run()['last'] and len(pi.kept()) == 1   # nothing new, nothing written twice
    for number in range(usb_backup.KEEP + 3):
        change(pi, f'n{number:03d}')
        pi.run()
    kept = pi.kept()
    assert len(kept) == usb_backup.KEEP and note(pi.stick / usb_backup.FOLDER / kept[-1]) == f'n{usb_backup.KEEP + 2:03d}'
    assert (pi.stick / usb_backup.FOLDER / 'jarvis.env').read_text() == 'JARVIS_API_KEY=x\n' and (pi.stick / 'zdjecia.txt').read_text() == 'moje'
    assert sorted(p.name for p in pi.data.iterdir()) == ['jarvis.db', usb_backup.APPROVED]


def test_a_damaged_database_never_reaches_the_stick(pi):
    pi.choose()
    pi.run()
    before = pi.kept()
    spoil(pi.data / 'jarvis.db')
    status = pi.run()
    assert 'Nie udało się odczytać bazy' in status['error'] and pi.kept() == before and status['last']


def full(monkeypatch, missing):
    """The stick lacks ``missing`` bytes for one more copy (of 128 kB or so)."""
    usage = usb_backup.shutil.disk_usage
    size = lambda p: next(Path(p).glob('*.sqlite3')).stat().st_size
    monkeypatch.setattr(usb_backup.shutil, 'disk_usage', lambda p: usage(p)._replace(free=size(p) + usb_backup.SPARE - missing))


def test_a_full_stick_makes_room_but_keeps_the_last_two_copies(pi, monkeypatch):
    pi.choose()
    for number in range(4):
        change(pi, f'n{number}')
        pi.run()
    before = pi.kept()
    full(monkeypatch, 1)
    change(pi, 'more')
    assert pi.run()['error'] is None and pi.kept()[:3] == before[1:] and len(pi.kept()) == 4   # one old copy was enough
    before = pi.kept()
    full(monkeypatch, 10 ** 9)
    change(pi, 'next')
    assert 'brakuje miejsca' in pi.run()['error'] and pi.kept() == before   # and nothing is deleted when it would not help


def test_room_is_made_from_damaged_copies_first(pi, monkeypatch):
    pi.choose()
    for number in range(3):
        change(pi, f'n{number}')
        pi.run()
    names = pi.kept()
    for name in names[1:]:
        spoil(pi.stick / usb_backup.FOLDER / name)
    full(monkeypatch, 1)
    change(pi, 'more')
    assert pi.run()['error'] is None and names[0] in pi.kept() and names[1] not in pi.kept()
    assert int(pi.kept()[-1][7:13]) == 4   # numbers never go back


def test_a_stick_that_changes_data_is_reported_and_keeps_older_copies(pi, monkeypatch):
    pi.choose()
    pi.run()
    put = usb_backup._put
    def bad(source, target):
        put(source, target)
        if target.suffix == '.sqlite3':
            spoil(target, 100, 50)
    monkeypatch.setattr(usb_backup, '_put', bad)
    change(pi, 'next')
    status = pi.run()
    assert 'Wymień pendrive' in status['error']
    assert len(pi.kept()) == 2   # nothing removed on the strength of a bad copy


def test_a_click_during_the_copy_is_not_lost(pi, monkeypatch):
    calls = iter([None, STICK['id']])
    monkeypatch.setattr(usb_backup, 'approved', lambda data: next(calls, STICK['id']))
    assert pi.run()['last'] and len(pi.kept()) == 1


def test_a_new_card_gets_the_newest_good_copy_back(pi, tmp_path):
    pi.choose()
    for text in ('one1', 'two2', 'bad3'):
        change(pi, text)
        pi.run()
    spoil(pi.stick / usb_backup.FOLDER / pi.kept()[-1])
    target = tmp_path / 'new'
    target.mkdir()
    assert usb_backup.restore(target) == pi.kept()[-2]
    assert note(target / 'jarvis.db') == 'two2' and sorted(p.name for p in target.iterdir()) == ['jarvis.db', 'jarvis.env', usb_backup.APPROVED]
    assert db_check.damaged(target / 'jarvis.db') is False


def test_an_empty_file_or_another_database_is_not_a_copy(pi, tmp_path):
    pi.choose()
    for text in ('one1', 'two2', 'three'):
        change(pi, text)
        pi.run()
    names = pi.kept()
    folder = pi.stick / usb_backup.FOLDER
    (folder / names[-1]).write_bytes(b'')
    (folder / names[-2]).unlink()
    c = sqlite3.connect(folder / names[-2])
    c.execute('CREATE TABLE other(x)')
    c.commit()
    c.close()
    target = tmp_path / 'new'
    target.mkdir()
    assert usb_backup.restore(target) == names[0] and note(target / 'jarvis.db') == 'one1'
    (pi.data / 'jarvis.db').write_bytes(b'')   # and an emptied database does not go to the stick
    assert 'Nie udało się odczytać bazy' in pi.run()['error'] and pi.kept() == names


def test_nothing_to_restore_two_sticks_and_only_bad_copies(pi, tmp_path):
    target = tmp_path / 'new'
    target.mkdir()
    assert usb_backup.restore(target) is None
    pi.choose()
    pi.run()
    pi.present = [STICK, {**STICK, 'id': '9999-0000', 'path': '/dev/sdb1'}]
    with pytest.raises(usb_backup.Trouble, match='dwóch'):
        usb_backup.restore(target)
    for path in target.iterdir():
        usb_backup.shutil.rmtree(path)
    pi.present = [STICK]
    spoil(pi.stick / usb_backup.FOLDER / pi.kept()[0])
    with pytest.raises(usb_backup.Trouble, match='żadna'):
        usb_backup.restore(target)


@pytest.mark.skipif(os.name == 'nt', reason='links need rights on Windows')
def test_links_on_the_stick_are_not_followed(pi, tmp_path):
    pi.choose()
    (tmp_path / 'etc').mkdir()
    (pi.stick / usb_backup.FOLDER).symlink_to(tmp_path / 'etc')
    assert 'nieprawidłowy' in pi.run()['error'] and list((tmp_path / 'etc').iterdir()) == []


def test_state_for_the_panel_and_the_owners_choice(pi):
    assert host.offcard(pi.data, pi.root) is None   # the service never ran: not a Raspberry
    pi.run()
    assert not host.choose_offcard(pi.data, '0000-0000', pi.root)
    assert host.choose_offcard(pi.data, STICK['id'], pi.root) and host.offcard(pi.data, pi.root)['working']
    pi.run()
    state = host.offcard(pi.data, pi.root)
    assert state['connected'] and not state['working'] and state['last_copy'] and state['error'] is None
    assert not any('poza kartą' in p for p in host.report(pi.data, pi.root)['problems'])
    (pi.root / 'sys/class/block/sda1').rmdir()   # pulled out
    late = host.report(pi.data, pi.root, now=state['last_copy'] + 4 * 24 * 3600)['problems']
    assert any('Podłącz pendrive z kopiami' in p for p in late)
    assert host.choose_offcard(pi.data, None, pi.root) and host.offcard(pi.data, pi.root)['chosen'] is None


def test_the_endpoint_needs_the_owner_and_a_connected_stick(tmp_path):
    with TestClient(create_app(tmp_path / 'j.db', KEY)) as client:
        assert client.put('/api/v1/system/offcard', json={'id': None}).status_code == 401
        assert client.put('/api/v1/system/offcard', json={'id': '1234-ABCD'}, headers=HEAD).status_code == 409
        assert client.put('/api/v1/system/offcard', json={'id': '../x'}, headers=HEAD).status_code == 422
        assert client.put('/api/v1/system/offcard', json={'id': None}, headers=HEAD).json()['offcard'] is None


def test_it_runs_as_a_plain_file_without_the_program(tmp_path):
    make(tmp_path / 'j.db', 'abcd')
    done = subprocess.run([sys.executable, '-I', usb_backup.__file__, 'dump', str(tmp_path / 'j.db')], capture_output=True, check=True)
    (tmp_path / 'out.db').write_bytes(done.stdout)
    assert note(tmp_path / 'out.db') == 'abcd'
