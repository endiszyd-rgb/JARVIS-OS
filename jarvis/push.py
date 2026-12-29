"""CL-305: alarms on the owner's phone through standard Web Push (installed JARVIS icon on iPhone/Android, or a browser).

No account and no extra service: the phone's own push network (Apple, Google, Mozilla, Microsoft) carries a message that
only that device can decrypt (RFC 8291), signed with this server's key (VAPID, RFC 8292). The keys and the device list
live in device_config. A push is a convenience: burner safety never depends on it.
"""
import asyncio
import base64
import json
import logging
import os
import time
from urllib.parse import urlsplit
import uuid

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from fastapi import HTTPException
import httpx

CONFIG_ID = 'push'
MAX_DEVICES = 10
MAX_PAYLOAD = 2000
TTL_SECONDS = 12 * 3600       # an alarm older than that is no longer news
RETRY_DELAYS = (5, 30, 120)
CONTACT = 'https://github.com/endiszyd-rgb/JARVIS-OS'
# Only the browsers' push networks: the address comes from a client, so it must not become a request to anything else.
HOSTS = ('fcm.googleapis.com', 'updates.push.services.mozilla.com')
HOST_SUFFIXES = ('.push.apple.com', '.notify.windows.com', '.push.services.mozilla.com')



class _HideAddress(logging.Filter):
    """httpx logs every request address at INFO. A device's address lets anyone write to it, so only the network stays."""
    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(f'https://{a.host}/…' if isinstance(a, httpx.URL) and _push_host(a.host) else a for a in record.args)
        return True


def _push_host(host):
    return host in HOSTS or host.endswith(HOST_SUFFIXES)


logging.getLogger('httpx').addFilter(_HideAddress())


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def unb64(text, length):
    try:
        data = base64.b64decode(text + '=' * (-len(text) % 4), altchars=b'-_', validate=True)
    except (ValueError, TypeError):
        raise ValueError('nieprawidłowy klucz urządzenia') from None
    if len(data) != length:
        raise ValueError('nieprawidłowy klucz urządzenia')
    return data


def _public_bytes(key):
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _private(text):
    return ec.derive_private_key(int.from_bytes(unb64(text, 32), 'big'), ec.SECP256R1())


def _hkdf(salt, secret, info, length):
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


def encrypt(payload: bytes, p256dh: str, auth: str, *, ephemeral=None, salt=None):
    """One aes128gcm record (RFC 8188) keyed for one device (RFC 8291)."""
    if len(payload) > MAX_PAYLOAD:
        raise ValueError('za długa wiadomość')
    device_bytes, secret = unb64(p256dh, 65), unb64(auth, 16)
    device = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), device_bytes)
    ephemeral = ephemeral or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    own = _public_bytes(ephemeral.public_key())
    ikm = _hkdf(secret, ephemeral.exchange(ec.ECDH(), device), b'WebPush: info\0' + device_bytes + own, 32)
    key = _hkdf(salt, ikm, b'Content-Encoding: aes128gcm\0', 16)
    nonce = _hkdf(salt, ikm, b'Content-Encoding: nonce\0', 12)
    return salt + (4096).to_bytes(4, 'big') + bytes([len(own)]) + own + AESGCM(key).encrypt(nonce, payload + b'\x02', None)


def authorization(endpoint, private_key, now=None):
    url = urlsplit(endpoint)
    key = _private(private_key)
    header = b64(b'{"typ":"JWT","alg":"ES256"}')
    claims = b64(json.dumps({'aud': f'{url.scheme}://{url.netloc}', 'exp': int(now or time.time()) + 6 * 3600, 'sub': CONTACT},
                            separators=(',', ':')).encode())
    r, s = decode_dss_signature(key.sign(f'{header}.{claims}'.encode('ascii'), ec.ECDSA(hashes.SHA256())))
    token = f"{header}.{claims}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    return f'vapid t={token}, k={b64(_public_bytes(key.public_key()))}'


def check_endpoint(value):
    if not isinstance(value, str) or len(value) > 1000 or not value.isascii() or any(ch.isspace() for ch in value):
        raise ValueError('nieprawidłowy adres powiadomień')
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError:
        raise ValueError('nieprawidłowy adres powiadomień') from None
    host = (url.hostname or '').lower()
    if (url.scheme != 'https' or url.username or url.password or url.fragment or port not in (None, 443) or len(url.path) < 2
            or not _push_host(host)):
        raise ValueError('nieobsługiwana sieć powiadomień')
    return value


def load(c):
    row = c.execute('SELECT value FROM device_config WHERE id=?', (CONFIG_ID,)).fetchone()
    try:
        data = json.loads(row[0]) if row else {}
        unb64(data['private_key'], 32)
        return data if isinstance(data['devices'], list) else None
    except (ValueError, KeyError, TypeError):
        return None


def _save(c, data):
    c.execute('INSERT INTO device_config VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value,revision=revision+1,'
              'updated=excluded.updated', (CONFIG_ID, json.dumps(data, ensure_ascii=False), time.time()))


def ensure(c):
    data = load(c)
    if data is None:
        number = ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value
        data = {'private_key': b64(number.to_bytes(32, 'big')), 'devices': []}
        _save(c, data)
    return data


def public_key(data):
    return b64(_public_bytes(_private(data['private_key']).public_key()))


def listed(data):
    """What the panel may see: the address and keys of a device let anyone write to it, so they stay here."""
    return [{k: d.get(k) for k in ('id', 'name', 'created', 'last_ok', 'last_error')} for d in data['devices']]


def add(c, endpoint, p256dh, auth, name):
    try:
        check_endpoint(endpoint)
        unb64(auth, 16)
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(p256dh, 65))
    except ValueError as exc:
        text = str(exc)
        raise HTTPException(422, text if text.startswith('nie') else 'nieprawidłowy klucz urządzenia') from None
    data = ensure(c)
    others = [d for d in data['devices'] if d['endpoint'] != endpoint]
    previous = next((d for d in data['devices'] if d['endpoint'] == endpoint), None)
    if len(others) >= MAX_DEVICES:
        raise HTTPException(409, f'Najwyżej {MAX_DEVICES} urządzeń; usuń któreś z listy')
    # the id stays with the device, the revision changes with every registration: late results of an old one are ignored
    device = {'id': previous['id'] if previous else str(uuid.uuid4()), 'revision': str(uuid.uuid4()), 'name': ' '.join(str(name).split())[:60] or 'Urządzenie', 'endpoint': endpoint,
              'p256dh': p256dh, 'auth': auth, 'created': time.time(), 'last_ok': None, 'last_error': ''}
    data['devices'] = others + [device]
    _save(c, data)
    return device['id']


def remove(c, ident, revision=None):
    """``revision``: remove only that registration (an answer from the push network); without it the owner removes the device."""
    data = load(c)
    kept = [d for d in data['devices'] if d['id'] != ident or (revision is not None and d['revision'] != revision)] if data else []
    if data is None or len(kept) == len(data['devices']):
        return False
    data['devices'] = kept
    _save(c, data)
    return True


def _mark(c, ident, revision, error):
    data = load(c)
    for device in data['devices'] if data else []:
        if device['id'] == ident and device['revision'] == revision:
            device['last_error'] = error
            if not error:
                device['last_ok'] = time.time()
            _save(c, data)
            return


async def deliver(device, private_key, payload, client):
    """'' when accepted, 'gone' when the device unsubscribed, otherwise a short reason (retry may help)."""
    try:
        response = await client.post(device['endpoint'], content=encrypt(payload, device['p256dh'], device['auth']), headers={
            'Authorization': authorization(device['endpoint'], private_key), 'Content-Encoding': 'aes128gcm',
            'Content-Type': 'application/octet-stream', 'TTL': str(TTL_SECONDS), 'Urgency': 'high'})
    except httpx.HTTPError:
        return 'brak połączenia z siecią powiadomień'
    if response.status_code in (404, 410):
        return 'gone'
    return '' if response.status_code < 300 else f'sieć powiadomień zwróciła {response.status_code}'


class Notifier:
    def __init__(self, c_factory, audit, transport=None, sleep=asyncio.sleep):
        self.db, self.audit, self.transport, self.sleep = c_factory, audit, transport, sleep
        self.jobs = set()
        self.removed = set()  # ids the owner is removing or has removed; an id is never used again

    def _write(self, action):
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            action(c)

    def _registered(self, ident):
        with self.db() as c:
            data = load(c)
        return next((d for d in data['devices'] if d['id'] == ident), None) if data else None

    async def _to_device(self, ident, private_key, payload, delays):
        """'' sent, None when the owner removed the device meanwhile, otherwise the reason. The registration is read again
        before every attempt: a removed device gets nothing more, a renewed one gets the alarm under its new keys. Only
        a request already on its way cannot be called back."""
        error = None
        async with httpx.AsyncClient(timeout=15, follow_redirects=False, trust_env=self.transport is None, transport=self.transport) as client:
            for delay in (0, *delays):
                if delay:
                    await self.sleep(delay)
                device = await asyncio.to_thread(self._registered, ident)
                # The second check has no await before the request: once removal was answered, no new attempt starts.
                if device is None or ident in self.removed:
                    return error if error == 'gone' else None
                error = await deliver(device, private_key, payload, client)
                revision = device['revision']
                await asyncio.to_thread(self._write, lambda c: remove(c, ident, revision) if error == 'gone' else _mark(c, ident, revision, error))
                if not error:
                    break
        return error

    async def send(self, title, body, *, tag, view, only=None, delays=RETRY_DELAYS):
        """Send now and report {'sent', 'failed'}. ``view``: the panel page opened by touching the notification."""
        def read():
            with self.db() as c:
                return load(c)
        data = await asyncio.to_thread(read)
        devices = [d for d in data['devices'] if only is None or d['id'] == only] if data else []
        payload = json.dumps({'title': title[:80], 'body': body[:300], 'tag': tag, 'view': view, 'at': int(time.time())}, ensure_ascii=False).encode()
        results = await asyncio.gather(*(self._to_device(d['id'], data['private_key'], payload, delays) for d in devices), return_exceptions=True)
        results = [result for result in results if result is not None]  # removed by the owner in the meantime
        sent = sum(result == '' for result in results)
        if devices:
            await asyncio.to_thread(self._write, lambda c: self.audit(c, 'push.sent', {'tag': tag, 'sent': sent, 'failed': len(results) - sent}))
        return {'sent': sent, 'failed': len(results) - sent}

    def alarm(self, title, body, *, tag, view):
        """Fire and forget from a monitor: never waits, never raises into it."""
        job = asyncio.get_running_loop().create_task(self.send(title, body, tag=tag, view=view))
        self.jobs.add(job)
        job.add_done_callback(self._finished)

    def _finished(self, job):
        self.jobs.discard(job)
        if not job.cancelled():
            job.exception()

    async def stop(self):
        for job in list(self.jobs):
            job.cancel()
        await asyncio.gather(*self.jobs, return_exceptions=True)
