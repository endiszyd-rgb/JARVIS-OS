"""Build the offline Raspberry Pi package: jarvis-os-<version>-rpi-<arch>.tar.gz

Contents: app/ (JARVIS + built control panel), python/ (python-build-standalone CPython 3.12 for the target),
wheels/ (all locked dependencies for the target, no compiler needed on the Pi), tools/go2rtc (camera previews),
install.sh, VERSION, ARCH, START-HERE.md. Every download is checked against the SHA-256 GitHub publishes.

Usage (Linux, Python 3.12, Node for the panel):
  python scripts/build_rpi_package.py --output /tmp/rpi-build              # aarch64 (Raspberry Pi OS 64-bit)
  python scripts/build_rpi_package.py --arch x86_64 --output /tmp/x86      # same layout for tests on a PC
The GitHub Actions workflow .github/workflows/rpi-package.yml builds it and test-installs it on an arm64 runner.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_RELEASES = 'https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest'
GO2RTC_RELEASE = 'https://api.github.com/repos/AlexxIT/go2rtc/releases/tags/v1.9.14'
TARGETS = {
    'aarch64': {'runtime': r'^cpython-3\.12\.\d+\+\d+-aarch64-unknown-linux-gnu-install_only\.tar\.gz$', 'go2rtc': 'go2rtc_linux_arm64',
                'pip': ['manylinux_2_28_aarch64', 'manylinux_2_17_aarch64', 'manylinux2014_aarch64', 'linux_aarch64']},
    'x86_64': {'runtime': r'^cpython-3\.12\.\d+\+\d+-x86_64-unknown-linux-gnu-install_only\.tar\.gz$', 'go2rtc': 'go2rtc_linux_amd64',
               'pip': ['manylinux_2_28_x86_64', 'manylinux_2_17_x86_64', 'manylinux2014_x86_64', 'linux_x86_64']},
}


def github_json(url):
    request = urllib.request.Request(url, headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'jarvis-os-build'})
    if os.environ.get('GITHUB_TOKEN'):
        request.add_header('Authorization', 'Bearer ' + os.environ['GITHUB_TOKEN'])
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def download_verified(asset, target: Path) -> Path:
    digest = asset.get('digest') or ''
    if not digest.startswith('sha256:'):
        raise SystemExit('GitHub did not publish a SHA-256 for ' + asset['name'])
    path = target / asset['name']
    urllib.request.urlretrieve(asset['browser_download_url'], path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest.split(':', 1)[1]:
        raise SystemExit('Checksum mismatch for ' + asset['name'])
    return path


def safe_extract(archive: Path, target: Path):
    """The 'data' filter refuses absolute paths, '..' and links that point outside the target."""
    with tarfile.open(archive) as tar:
        tar.extractall(target, filter='data')


def runtime(arch, work: Path) -> Path:
    release = github_json(RUNTIME_RELEASES)
    pattern = re.compile(TARGETS[arch]['runtime'])
    assets = sorted((a for a in release['assets'] if pattern.match(a['name'])), key=lambda a: a['name'])
    if not assets:
        raise SystemExit('No CPython 3.12 install_only runtime for ' + arch + ' in ' + release['tag_name'])
    archive = download_verified(assets[-1], work)
    safe_extract(archive, work / 'runtime')
    python = work / 'runtime' / 'python'
    if not (python / 'bin' / 'python3').exists():
        raise SystemExit('Runtime archive has no bin/python3')
    return python, {'release': release['tag_name'], 'asset': assets[-1]['name'], 'sha256': assets[-1]['digest']}


def version():
    text = (ROOT / 'jarvis' / 'main.py').read_text(encoding='utf-8')
    match = re.search(r"version='(\d+\.\d+\.\d+)'", text)
    if not match:
        raise SystemExit('Version missing in jarvis/main.py')
    return match.group(1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--arch', choices=sorted(TARGETS), default='aarch64')
    parser.add_argument('--output', type=Path, required=True, help='Fresh output folder')
    parser.add_argument('--skip-frontend-build', action='store_true', help='Use the existing frontend/dist')
    parser.add_argument('--runtime-dir', type=Path, help='Tests only: use this local Python 3.12 prefix instead of downloading one')
    parser.add_argument('--go2rtc-bin', type=Path, help='Tests only: use this local go2rtc binary instead of downloading one')
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 12):
        raise SystemExit('Build with Python 3.12 (the locked wheels are for 3.12)')
    output = args.output.resolve()
    if output.exists() and any(output.iterdir()):
        raise SystemExit('Use a fresh output folder; builds are never overwritten')
    ver = version()
    name = f'jarvis-os-{ver}-rpi-{args.arch}'
    stage = output / name
    work = output / 'download'
    work.mkdir(parents=True)
    if not args.skip_frontend_build:
        subprocess.run(['npm', '--prefix', str(ROOT / 'frontend'), 'run', 'build'], check=True, cwd=ROOT)
    if not (ROOT / 'frontend' / 'dist' / 'index.html').exists():
        raise SystemExit('frontend/dist is missing — build the panel first')

    app = stage / 'app'
    for folder in ('jarvis', 'migrations', 'third_party'):
        shutil.copytree(ROOT / folder, app / folder, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    shutil.copytree(ROOT / 'frontend' / 'dist', app / 'frontend' / 'dist')
    shutil.copytree(ROOT / 'scripts' / 'rpi', app / 'scripts' / 'rpi')
    (app / 'docs').mkdir()
    for doc in ('RASPBERRY-PI.md', 'ZADZWON-DO-JARVISA.md', 'PYTANIA-BEZ-RAK.md', 'DOSTEP-ZDALNY.md', 'OGRZEWANIE.md'):
        shutil.copy2(ROOT / 'docs' / doc, app / 'docs' / doc)
    for file in ('requirements.txt', 'requirements.lock'):
        shutil.copy2(ROOT / file, app / file)
    shutil.copy2(ROOT / 'scripts' / 'rpi' / 'install.sh', stage / 'install.sh')
    shutil.copy2(ROOT / 'docs' / 'RASPBERRY-PI.md', stage / 'START-HERE.md')
    (stage / 'VERSION').write_text(ver + '\n', encoding='ascii')
    (stage / 'ARCH').write_text(args.arch + '\n', encoding='ascii')

    if args.runtime_dir:
        python, runtime_info = args.runtime_dir.resolve(), {'release': 'local', 'asset': str(args.runtime_dir), 'sha256': 'not checked (test build)'}
    else:
        python, runtime_info = runtime(args.arch, work)
    shutil.copytree(python, stage / 'python', symlinks=True, ignore=shutil.ignore_patterns('__pycache__', 'test', 'tests', 'idle_test'))

    wheels = stage / 'wheels'
    platforms = [part for tag in TARGETS[args.arch]['pip'] for part in ('--platform', tag)]
    subprocess.run([sys.executable, '-m', 'pip', 'download', '--quiet', '--only-binary=:all:', '--python-version', '3.12', *platforms,
                    '-d', str(wheels), '-r', str(ROOT / 'requirements.lock')], check=True, cwd=ROOT)
    # pip/setuptools for the venv come from the runtime itself (ensurepip); nothing is compiled on the Pi

    if args.go2rtc_bin:
        release, asset, binary = {'tag_name': 'local'}, {'name': args.go2rtc_bin.name, 'digest': 'not checked (test build)'}, args.go2rtc_bin
    else:
        release = github_json(GO2RTC_RELEASE)
        asset = next(a for a in release['assets'] if a['name'] == TARGETS[args.arch]['go2rtc'])
        binary = download_verified(asset, work)
    (stage / 'tools').mkdir()
    shutil.copy2(binary, stage / 'tools' / 'go2rtc')
    (stage / 'tools' / 'go2rtc').chmod(0o755)
    (stage / 'tools' / 'THIRD-PARTY.txt').write_text(
        f"- go2rtc {release['tag_name']} ({asset['name']}) — licencja MIT — https://github.com/AlexxIT/go2rtc ({asset['digest']})\n"
        f"- CPython {runtime_info['asset']} z python-build-standalone {runtime_info['release']} — licencja PSF ({runtime_info['sha256']})\n"
        "- FFmpeg z pakietów systemu (apt), licencja LGPL/GPL zależnie od dystrybucji\n", encoding='utf-8')

    for path in stage.rglob('*'):
        if path.is_file() and (path.name == '.env' or path.suffix in ('.db', '.sqlite3', '.gguf', '.safetensors')):
            raise SystemExit('Unexpected private/runtime file in the package: ' + str(path))
    archive = output / (name + '.tar.gz')
    with tarfile.open(archive, 'w:gz', compresslevel=6) as tar:
        tar.add(stage, arcname=name)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output / (archive.name + '.sha256')).write_text(f'{digest}  {archive.name}\n', encoding='ascii')
    print(json.dumps({'package': str(archive), 'sha256': digest, 'bytes': archive.stat().st_size, 'version': ver, 'arch': args.arch,
                      'runtime': runtime_info, 'go2rtc': release['tag_name'], 'wheels': len(list(wheels.glob('*.whl')))}))


if __name__ == '__main__':
    main()
