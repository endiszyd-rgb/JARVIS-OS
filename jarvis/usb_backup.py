"""CL-306: a copy of the database outside the memory card, on a USB stick the owner chose in the panel.

Run by systemd as root, standard library only, because the JARVIS service itself may not touch disks:
    python -I usb_backup.py run <data folder> <settings file> <state folder>    after each nightly copy and when a stick is plugged in
    python -I usb_backup.py restore <empty folder>                              install.sh on a new card
    python -I usb_backup.py dump <database>                                     internal, as the jarvis user

A stick nobody approved is only listed, never opened: otherwise anyone could plug one in and leave with all the data.
"""
from contextlib import closing, contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

APPROVED = 'usb-approved'          # written by JARVIS in its data folder after the owner's click
STATUS = 'status.json'             # written here, read by JARVIS
FOLDER = 'JARVIS-kopie'
SETTINGS = 'jarvis.env'
KEEP = 14
SPARE = 16 * 1024 ** 2
FILESYSTEMS = ('vfat', 'exfat', 'ext4')
ID = re.compile(r'[A-Za-z0-9-]{4,64}')
COPY = re.compile(r'jarvis-(\d{6})-[\d-]+\.sqlite3')
SYSTEM_MOUNTS = re.compile(r'(?!/media/|/run/media/|/mnt/).*')


class Trouble(Exception):
    """A reason the owner can read."""


def _tree(disk):
    yield disk
    for child in disk.get('children') or ():
        yield from _tree(child)


def devices(listing=None):
    """USB partitions that can hold copies: [{id, name, size, path, part, fstype}]. The disk the system runs from is never here."""
    if listing is None:
        done = subprocess.run(['lsblk', '-J', '-b', '-o', 'NAME,PATH,UUID,FSTYPE,SIZE,TRAN,VENDOR,MODEL,MOUNTPOINT,RO'], capture_output=True, text=True, timeout=30)
        listing = json.loads(done.stdout) if done.returncode == 0 else {}
    extra = os.environ.get('JARVIS_USB_EXTRA_DEVICE')  # the CI check has no USB port
    found = []
    for disk in listing.get('blockdevices', ()):
        parts = list(_tree(disk))
        if disk.get('tran') != 'usb' and not (extra and disk.get('path') == extra):
            continue
        if any(part.get('mountpoint') and SYSTEM_MOUNTS.fullmatch(part['mountpoint']) for part in parts):
            continue
        name = ' '.join(' '.join(str(disk.get(key) or '') for key in ('vendor', 'model')).split())[:60] or 'Pendrive'
        for part in parts:
            if part.get('fstype') in FILESYSTEMS and ID.fullmatch(part.get('uuid') or '') and part.get('ro') in (False, 0, '0'):
                found.append({'id': part['uuid'], 'name': name, 'size': int(part['size']), 'path': part['path'], 'part': part['name'], 'fstype': part['fstype']})
    return found


@contextmanager
def mounted(device, *, write):
    options = ['rw' if write else 'ro', 'nosuid', 'nodev', 'noexec'] + (['umask=077'] if device['fstype'] in ('vfat', 'exfat') else [])
    where = tempfile.mkdtemp(prefix='usb-', dir='/run/jarvis-usb' if os.path.isdir('/run/jarvis-usb') else None)
    try:
        done = subprocess.run(['mount', '-t', device['fstype'], '-o', ','.join(options), device['path'], where], capture_output=True, text=True, timeout=120)
        if done.returncode:
            raise Trouble('Nie da się otworzyć pendrive’a. Może być uszkodzony.')
        try:
            yield Path(where)
        finally:
            done = subprocess.run(['umount', where], capture_output=True, text=True, timeout=600)  # writes everything out
        if done.returncode:
            raise Trouble('Pendrive nie dokończył zapisu.')
    finally:
        os.rmdir(where)


def _regular(path):
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except OSError:
        return False


def copies(folder):
    """Oldest first. Numbered, because neither the clock of a Raspberry nor file times on a stick can be trusted."""
    return sorted((p for p in folder.iterdir() if COPY.fullmatch(p.name) and _regular(p)), key=lambda p: p.name) if folder.is_dir() and not folder.is_symlink() else []


def digest(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _put(source, target):
    """Whole file or nothing under its name."""
    part = target.with_name(target.name + '.part')
    part.unlink(missing_ok=True)
    with open(source, 'rb') as src, open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600), 'wb') as dst:
        shutil.copyfileobj(src, dst, 1024 * 1024)
        dst.flush()
        os.fsync(dst.fileno())
    os.replace(part, target)


def store(root, source, settings, now=None):
    """Put the copy on the stick; returns its name."""
    folder = root / FOLDER
    if folder.is_symlink():
        raise Trouble('Folder kopii na pendrivie jest nieprawidłowy.')
    folder.mkdir(mode=0o700, exist_ok=True)
    for left in folder.glob('*.part'):  # pulled out while writing
        left.unlink()
    existing = copies(folder)
    if not (existing and digest(existing[-1]) == digest(source)):
        number = int(COPY.fullmatch(existing[-1].name).group(1)) + 1 if existing else 1
        missing = source.stat().st_size + SPARE - shutil.disk_usage(folder).free
        if missing > 0:
            check = _db_check()
            good = [copy for copy in existing if check.good_copy(copy)]
            spare = [copy for copy in existing if copy not in good] + good[:-2]  # two good copies stay whatever happens
            if sum(copy.stat().st_size for copy in spare) < missing:
                raise Trouble('Na pendrivie brakuje miejsca na kopię.')  # nothing is deleted for nothing
            for copy in spare:
                if missing > 0:
                    missing -= copy.stat().st_size
                    copy.unlink()
        target = folder / f"jarvis-{number:06d}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(now))}.sqlite3"
        _put(source, target)
        existing.append(target)
    _put(settings, folder / SETTINGS)
    return existing[-1].name


def dump(database, out):
    """A consistent copy of a database in use, checked, as one stream."""
    work = database.with_name('.usb-copy.sqlite3')
    work.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(database.absolute().as_uri() + '?mode=rw', uri=True, timeout=30)) as src, closing(sqlite3.connect(work)) as dst:
            src.backup(dst)
            dst.execute('PRAGMA journal_mode=DELETE')
            if dst.execute('PRAGMA quick_check(1)').fetchone()[0] != 'ok':
                return 1
        with open(work, 'rb') as f:
            shutil.copyfileobj(f, out, 1024 * 1024)
        return 0
    finally:
        for suffix in ('', '-journal', '-wal', '-shm'):
            Path(str(work) + suffix).unlink(missing_ok=True)


def fresh_copy(data, target, user='jarvis'):
    # not as root: files in the data folder belong to the service and must not steer a root process
    who = {'user': user, 'group': user, 'extra_groups': []} if user else {}
    with open(target, 'wb') as out:
        done = subprocess.run([sys.executable, '-I', '-B', os.path.abspath(__file__), 'dump', str(data / 'jarvis.db')], stdout=out, stderr=subprocess.DEVNULL, timeout=1800, **who)
    if done.returncode or not _db_check().good_copy(target):
        raise Trouble('Nie udało się odczytać bazy JARVIS-a.')


def approved(data):
    try:
        with open(os.open(data / APPROVED, os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0)), encoding='ascii') as f:
            text = f.read(100).strip()
        return text if ID.fullmatch(text) else None
    except (OSError, ValueError):
        return None


def _write_status(state, value):
    fresh = state / (STATUS + '.new')
    fresh.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')
    os.chmod(fresh, 0o644)
    os.replace(fresh, state / STATUS)


def run(data, settings, state, *, user='jarvis'):
    try:
        before = json.loads((state / STATUS).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        before = {}
    for _ in range(3):  # a click or another stick during the copy would otherwise wait until night
        wanted, present = approved(data), devices()
        mine = [d for d in present if d['id'] == wanted]
        status = {'time': time.time(), 'approved': wanted, 'error': None,
                  'devices': [{key: d[key] for key in ('id', 'name', 'size', 'part')} for d in present],
                  'last': before.get('last') if before.get('approved') == wanted else None}
        if len(mine) > 1:
            status['error'] = 'Podłączone są dwa pendrive’y o tym samym numerze. Zostaw jeden.'
        elif mine:
            try:
                with tempfile.TemporaryDirectory(dir=state) as work:
                    source = Path(work) / 'copy.sqlite3'
                    fresh_copy(data, source, user)
                    with mounted(mine[0], write=True) as root:
                        name = store(root, source, settings)
                    with mounted(mine[0], write=False) as root:  # read again from the stick itself, not from memory
                        if digest(root / FOLDER / name) != digest(source):
                            raise Trouble('Kopia na pendrivie różni się od bazy. Wymień pendrive.')
                        shown = len(copies(root / FOLDER))
                    with mounted(mine[0], write=True) as root:  # only now, when the new one is known to be good
                        for old in copies(root / FOLDER)[:-KEEP]:
                            old.unlink()
                    status['last'] = {'time': time.time(), 'name': name, 'copies': min(shown, KEEP)}
            except Trouble as exc:
                status['error'] = str(exc)
            except (OSError, subprocess.SubprocessError):
                status['error'] = 'Zapis na pendrive nie udał się.'
        before = status
        _write_status(state, status)
        if approved(data) == wanted and [d['path'] for d in devices()] == [d['path'] for d in present]:
            break
    return status


def _db_check():
    spec = importlib.util.spec_from_file_location('jarvis_db_check', Path(__file__).with_name('db_check.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def restore(target):
    """Newest good copy from the only connected stick that has any. Returns what was found or None."""
    check, found = _db_check(), []
    for device in devices():
        try:
            with mounted(device, write=False) as root:
                available = copies(root / FOLDER)[::-1]
                if not available:
                    continue
                place = target / str(len(found))
                place.mkdir(mode=0o700)
                for copy in available:
                    shutil.copyfile(copy, place / 'jarvis.db')
                    if check.good_copy(place / 'jarvis.db'):
                        break
                else:
                    raise Trouble('Na pendrivie są kopie JARVIS-a, ale żadna nie jest dobra.')
                if _regular(root / FOLDER / SETTINGS):
                    shutil.copyfile(root / FOLDER / SETTINGS, place / SETTINGS)
                found.append((device, copy.name, place))
        except (OSError, subprocess.SubprocessError) as exc:
            raise Trouble('Nie da się odczytać pendrive’a z kopiami JARVIS-a.') from exc
    if len(found) > 1:
        raise Trouble('Kopie JARVIS-a są na dwóch pendrive’ach. Zostaw podłączony ten właściwy i uruchom instalator jeszcze raz.')
    if not found:
        return None
    device, name, place = found[0]
    for path in place.iterdir():
        os.replace(path, target / path.name)
    place.rmdir()
    (target / APPROVED).write_text(device['id'], encoding='ascii')  # copies go on to the same stick
    return name


def main(args):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    if args[0] == 'dump':
        return dump(Path(args[1]), sys.stdout.buffer)
    os.umask(0o077)
    if args[0] == 'run':
        status = run(*map(Path, args[1:4]))
        print(status['error'] or (f"Kopia na pendrivie: {status['last']['name']}" if status['last'] else 'Brak wybranego pendrive’a.'))
        return 0
    try:
        name = restore(Path(args[1]))
    except Trouble as exc:
        print(exc)
        return 1
    if name:
        print(name)
    return 0 if name else 3


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
