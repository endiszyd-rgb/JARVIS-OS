"""CL-306: the computer JARVIS runs on, mostly a Raspberry Pi: clock after a power cut, watchdog, disk, heat, supply.

A Raspberry Pi has no clock of its own. After a power cut it starts with the time of the last shutdown until the
network gives the right one, so nothing may be done by the hour before that.
"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import time

from . import db_check, usb_backup

LOW_DISK = 1024 ** 3
HOT_CELSIUS = 80  # the Pi slows down from here
OLD_BACKUP_SECONDS = 3 * 24 * 3600
WATCHDOG_SECONDS = 180


def clock_trusted(root=Path('/')):
    """False only when systemd keeps the time here and has not set it since the start."""
    folder = root / 'run/systemd/timesync'
    try:
        return not folder.is_dir() or (folder / 'synchronized').exists()
    except OSError:
        return True


def _read(path):
    try:
        return path.read_text(encoding='ascii').strip()
    except (OSError, ValueError):
        return None


def _supply(root):
    """(low now, low since start), or None when this computer does not tell."""
    raw = _read(root / 'sys/devices/platform/soc/soc:firmware/get_throttled')
    try:
        bits = int(raw, 16)
        return bool(bits & 0x1), bool(bits & 0x10000)
    except (TypeError, ValueError):
        pass
    for folder in (root / 'sys/class/hwmon').glob('hwmon*') if (root / 'sys/class/hwmon').is_dir() else ():
        if _read(folder / 'name') == 'rpi_volt':
            alarm = _read(folder / 'in0_lcrit_alarm')
            return (alarm == '1', alarm == '1') if alarm in ('0', '1') else None
    return None


def offcard(data_folder: Path, root=Path('/')):
    """The copy outside the memory card; None where the Raspberry Pi service for it is not installed."""
    try:
        status = json.loads((root / 'var/lib/jarvis-usb' / usb_backup.STATUS).read_text(encoding='utf-8'))
        there = [{'id': d['id'], 'name': d['name'], 'size': d['size']} for d in status['devices'] if (root / 'sys/class/block' / d['part']).exists()]
        chosen, last = usb_backup.approved(data_folder), status['last']
        same = chosen is not None and chosen == status['approved']
        return {'devices': there, 'chosen': chosen, 'connected': any(d['id'] == chosen for d in there),
                'working': chosen is not None and not same, 'last_copy': last['time'] if same and last else None, 'error': status['error'] if same else None}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def choose_offcard(data_folder: Path, ident, root=Path('/')):
    """The owner's click. False when that stick is not connected any more."""
    target = data_folder / usb_backup.APPROVED
    if ident is None:
        target.unlink(missing_ok=True)
        return True
    state = offcard(data_folder, root)
    if state is None or all(d['id'] != ident for d in state['devices']):
        return False
    fresh = target.with_name(target.name + '.new')
    fresh.write_text(ident, encoding='ascii')
    os.replace(fresh, target)
    return True


def report(data_folder: Path, root=Path('/'), now=None):
    now = time.time() if now is None else now
    disk = shutil.disk_usage(data_folder)
    heat = _read(root / 'sys/class/thermal/thermal_zone0/temp')
    supply = _supply(root)
    copies = [p.stat().st_mtime for p in (data_folder / 'backups').glob('nightly-*.sqlite3')]
    data = {'disk_free': disk.free, 'disk_total': disk.total, 'celsius': round(int(heat) / 1000, 1) if heat and heat.lstrip('-').isdigit() else None,
            'low_voltage_now': supply[0] if supply else None, 'low_voltage_since_start': supply[1] if supply else None,
            'clock_trusted': clock_trusted(root), 'last_backup': max(copies) if copies else None}
    data['offcard'] = usb = offcard(data_folder, root)
    problems = []
    if disk.free < LOW_DISK:
        problems.append(f'Na dysku zostało tylko {disk.free // 1024 ** 2} MB.')
    if data['celsius'] is not None and data['celsius'] >= HOT_CELSIUS:
        problems.append(f"Procesor ma {data['celsius']:.0f} °C i zwalnia. Popraw chłodzenie.")
    if data['low_voltage_now']:
        problems.append('Zasilacz daje za niskie napięcie. Użyj oryginalnego i krótkiego kabla.')
    elif data['low_voltage_since_start']:
        problems.append('Od uruchomienia zdarzyło się za niskie napięcie zasilania. To uszkadza kartę pamięci.')
    if not data['clock_trusted']:
        problems.append('Zegar nie jest jeszcze ustawiony z sieci. Harmonogram ogrzewania czeka.')
    if copies and data['clock_trusted'] and now - max(copies) > OLD_BACKUP_SECONDS:
        problems.append('Nocna kopia bazy nie zrobiła się od kilku dni.')
    if usb and usb['error']:
        problems.append('Kopia poza kartą: ' + usb['error'])
    elif usb and usb['chosen'] and not usb['working'] and data['clock_trusted'] and (usb['last_copy'] is None or now - usb['last_copy'] > OLD_BACKUP_SECONDS):
        problems.append('Kopia poza kartą nie zrobiła się od kilku dni.' + ('' if usb['connected'] else ' Podłącz pendrive z kopiami.'))
    return {**data, 'problems': problems}


def restored_message(database: Path):
    """Text about a database replaced before this start (db_check), or None. Call ``restored_told`` once it is stored."""
    try:
        note = json.loads(database.with_name(db_check.NOTE).read_text(encoding='utf-8'))
        made = time.strftime('%d.%m.%Y %H:%M', time.localtime(float(note['copy_time'])))
        return (f"Baza JARVIS-a była uszkodzona, pewnie po zaniku prądu. Przywróciłem kopię z {made}. Sprawdź zadania i notatki dodane później oraz "
                f"ostatnie przyjęcia aut w AutoLogice. Uszkodzony plik: {str(note['damaged'])[:80]}.")
    except (OSError, ValueError, KeyError, TypeError):
        return None


def restored_told(database: Path):
    database.with_name(db_check.NOTE).unlink(missing_ok=True)


# --------------------------------------------------------------------------- watchdog

def notify(message, address=None):
    """One message to systemd; does nothing when it did not start us."""
    address = address or os.environ.get('NOTIFY_SOCKET')
    if not address or not hasattr(socket, 'AF_UNIX'):
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect('\0' + address[1:] if address.startswith('@') else address)
            s.sendall(message.encode())
        return True
    except OSError:
        return False


async def watchdog():
    """Asks systemd to restart the program when it stops answering for 3 minutes, and keeps telling it that all is well.
    Turned on from here and not in the service file: an older version, after a rollback, would never report and be killed."""
    try:
        seconds = max(20, int(os.environ.get('JARVIS_WATCHDOG_SECONDS', WATCHDOG_SECONDS)))
    except ValueError:
        seconds = WATCHDOG_SECONDS
    if not notify(f'WATCHDOG_USEC={seconds * 1_000_000}\nWATCHDOG=1'):
        return
    while True:
        await asyncio.sleep(seconds / 4)
        notify('WATCHDOG=1')
