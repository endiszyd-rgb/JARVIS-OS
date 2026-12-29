"""Raspberry Pi package (0.24.0): build script, installer script, systemd units and backup script.

The full install (systemd, crash restart, backup, import, update, rollback) runs on a real arm64 machine in
.github/workflows/rpi-package.yml (scripts/rpi_ci_check.sh). Here: static guarantees and the backup script.
"""
from pathlib import Path
import importlib.util
import os
import re
import shutil
import sqlite3
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
RPI = ROOT / 'scripts' / 'rpi'
# The Pi scripts run on Linux; Windows CI checks only the static guarantees.
posix_only = pytest.mark.skipif(os.name == 'nt', reason='bash scripts for the Raspberry Pi run on Linux')


def load_builder():
    spec = importlib.util.spec_from_file_location('build_rpi_package', ROOT / 'scripts' / 'build_rpi_package.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def render(unit):
    text = (RPI / unit).read_text(encoding='utf-8')
    for key, value in {'@PREFIX@': '/opt/jarvis-os', '@DATA@': '/var/lib/jarvis', '@ETC@': '/etc/jarvis', '@PORT@': '17321'}.items():
        text = text.replace(key, value)
    return text


def test_builder_reads_the_app_version_and_targets_the_pi():
    builder = load_builder()
    assert builder.version() == re.search(r"version='([\d.]+)'", (ROOT / 'jarvis' / 'main.py').read_text(encoding='utf-8')).group(1)
    pi = builder.TARGETS['aarch64']
    assert re.match(pi['runtime'], 'cpython-3.12.12+20261105-aarch64-unknown-linux-gnu-install_only.tar.gz')
    assert not re.match(pi['runtime'], 'cpython-3.13.9+20261105-aarch64-unknown-linux-gnu-install_only.tar.gz')
    assert not re.match(pi['runtime'], 'cpython-3.12.12+20261105-aarch64-unknown-linux-gnu-debug-full.tar.zst')
    assert pi['go2rtc'] == 'go2rtc_linux_arm64' and all('aarch64' in tag for tag in pi['pip'])


def test_builder_refuses_downloads_without_published_checksum(tmp_path):
    builder = load_builder()
    with pytest.raises(SystemExit, match='SHA-256'):
        builder.download_verified({'name': 'x.tar.gz', 'browser_download_url': 'https://example.invalid/x'}, tmp_path)


def test_builder_extracts_safely(tmp_path):
    import io
    import tarfile
    builder = load_builder()
    archive = tmp_path / 'evil.tar.gz'
    with tarfile.open(archive, 'w:gz') as tar:
        data = b'x'
        info = tarfile.TarInfo('../escape.txt'); info.size = 1
        tar.addfile(info, io.BytesIO(data))
    with pytest.raises(tarfile.TarError):
        builder.safe_extract(archive, tmp_path / 'out')
    assert not (tmp_path / 'escape.txt').exists()


@posix_only
def test_scripts_are_valid_bash_and_executable():
    for script in (RPI / 'install.sh', RPI / 'backup.sh', ROOT / 'scripts' / 'rpi_ci_check.sh'):
        subprocess.run(['bash', '-n', str(script)], check=True)
        assert script.stat().st_mode & 0o111, script


def test_installer_keeps_secrets_private_and_listens_locally():
    text = (RPI / 'install.sh').read_text(encoding='utf-8')
    assert 'set -euo pipefail' in text
    assert 'chmod 640 "$ETC/jarvis.env"' in text and 'JARVIS_REMOTE_ACCESS=true' in text
    assert '--no-index --find-links' in text           # nothing from the internet at install time
    assert 'before-import' in text and 'before-update' in text and '--rollback' in text
    # Windows paths never reach the Pi settings
    for managed in ('JARVIS_DB', 'JARVIS_GO2RTC_BIN', 'JARVIS_FFMPEG_BIN', 'JARVIS_WAKE_MODELS', 'JARVIS_REMOTE_ACCESS'):
        assert managed in text.split('--import-env')[-1]
    service = render('jarvis.service')
    assert '--host 127.0.0.1' in service and '--no-proxy-headers' in service
    assert 'User=jarvis' in service and 'ReadWritePaths=/var/lib/jarvis' in service and 'ProtectSystem=strict' in service
    assert 'Restart=always' in service and 'EnvironmentFile=/etc/jarvis/jarvis.env' in service
    assert 'WorkingDirectory=/var/lib/jarvis' in service      # relative data/… paths land in the data folder


def test_units_have_no_unreplaced_placeholders():
    for unit in ('jarvis.service', 'jarvis-backup.service', 'jarvis-backup.timer'):
        assert '@' not in render(unit).replace('noreply@', ''), unit
    installer = (RPI / 'install.sh').read_text(encoding='utf-8')
    for unit in ('jarvis.service', 'jarvis-backup.service', 'jarvis-backup.timer'):
        assert unit in installer


@posix_only
@pytest.mark.skipif(not shutil.which('systemd-analyze'), reason='systemd-analyze not installed')
def test_units_pass_systemd_verify(tmp_path):
    for unit in ('jarvis.service', 'jarvis-backup.service', 'jarvis-backup.timer'):
        (tmp_path / unit).write_text(render(unit), encoding='utf-8')
    result = subprocess.run(['systemd-analyze', 'verify', '--man=no', *(str(tmp_path / u) for u in ('jarvis.service', 'jarvis-backup.service', 'jarvis-backup.timer'))],
                            capture_output=True, text=True, env={'SYSTEMD_LOG_LEVEL': 'warning', 'PATH': '/usr/bin:/bin'})
    problems = [line for line in result.stderr.splitlines() if 'Unknown key' in line or 'Invalid' in line or 'Failed' in line]
    assert not problems, result.stderr


@posix_only
@pytest.mark.skipif(not shutil.which('sqlite3'), reason='sqlite3 command not installed')
def test_backup_script_makes_single_file_copies_and_rotates(tmp_path):
    db = tmp_path / 'jarvis.db'
    with sqlite3.connect(db) as connection:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('CREATE TABLE owner_tasks(text)')
        connection.execute("INSERT INTO owner_tasks VALUES ('wymienić klocki')")
    folder = tmp_path / 'backups'
    for _ in range(4):
        subprocess.run([str(RPI / 'backup.sh'), str(db), str(folder), '2'], check=True, capture_output=True)
        import time; time.sleep(1.05)
    copies = sorted(folder.iterdir())
    assert [p.suffix for p in copies] == ['.sqlite3', '.sqlite3'], copies   # 2 kept, no -wal/-shm left behind
    for copy in copies:
        assert copy.stat().st_mode & 0o777 == 0o600
        with sqlite3.connect(copy) as connection:
            assert connection.execute('PRAGMA journal_mode').fetchone()[0] == 'delete'
            assert connection.execute('SELECT text FROM owner_tasks').fetchone()[0] == 'wymienić klocki'


@posix_only
@pytest.mark.skipif(shutil.which('sqlite3') is None, reason='sqlite3 CLI not installed')
def test_a_copy_made_with_a_late_clock_is_still_the_newest(tmp_path):
    with sqlite3.connect(tmp_path / 'j.db') as connection:
        connection.execute('CREATE TABLE t(x)')
    folder = tmp_path / 'b'
    folder.mkdir()
    for number in range(3):
        shutil.copy(tmp_path / 'j.db', folder / f'nightly-2030010{number}-000000.sqlite3')
        os.utime(folder / f'nightly-2030010{number}-000000.sqlite3', (1893456000 + number,) * 2)   # 2030: ahead of the clock
    before = set(folder.iterdir())
    subprocess.run([str(RPI / 'backup.sh'), str(tmp_path / 'j.db'), str(folder), '2'], check=True, capture_output=True)
    left = sorted(folder.iterdir(), key=lambda p: p.stat().st_mtime)
    assert len(left) == 2 and left[-1] not in before


@posix_only
def test_every_script_that_makes_a_copy_uses_the_same_order(tmp_path):
    rule = re.compile(r'^stamp_newest\(\) \{\n.*?^\}\n', re.M | re.S)
    backup, install = ((RPI / name).read_text(encoding='utf-8') for name in ('backup.sh', 'install.sh'))
    assert rule.search(backup).group() == rule.search(install).group()
    assert install.count('stamp_newest "$') == 2 and 'stamp_newest "$imported"' in install.split('imported="$DATA')[1]
    for number, name in enumerate(('nightly-1', 'imported-1', 'before-update-1')):   # all within one second, by a late clock
        (tmp_path / f'{name}.sqlite3').touch()
        os.utime(tmp_path / f'{name}.sqlite3', (1000, 1000))
        subprocess.run(['bash', '-euo', 'pipefail', '-c', rule.search(backup).group() + 'stamp_newest "$1"', 'x', str(tmp_path / f'{name}.sqlite3')], check=True)
        assert (tmp_path / f'{name}.sqlite3').stat().st_mtime == 1000 + number


@posix_only
def test_backup_script_without_database_is_a_no_op(tmp_path):
    result = subprocess.run([str(RPI / 'backup.sh'), str(tmp_path / 'missing.db'), str(tmp_path / 'b'), '3'], capture_output=True, text=True)
    assert result.returncode == 0 and not (tmp_path / 'b').exists()


def test_package_docs_are_shipped_and_workflow_tests_on_arm():
    builder = (ROOT / 'scripts' / 'build_rpi_package.py').read_text(encoding='utf-8')
    for doc in set(re.findall(r"'([A-Z-]+\.md)'", builder)) - {'START-HERE.md'}:
        assert (ROOT / 'docs' / doc).exists(), doc
    workflow = (ROOT / '.github' / 'workflows' / 'rpi-package.yml').read_text(encoding='utf-8')
    assert 'ubuntu-24.04-arm' in workflow and 'rpi_ci_check.sh' in workflow and 'bookworm' in workflow
