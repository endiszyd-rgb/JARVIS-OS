"""CL-106: pairing with AutoLogika and the identity JARVIS uses there afterwards.

The owner carries one text from AutoLogika to JARVIS. It names the address, the fingerprint of AutoLogika's certificate and a
code that works for 10 minutes. Rules:
- nothing is sent before the certificate behind the address has exactly that fingerprint; later only that certificate is trusted;
- both keys are made here. AutoLogika gets the public signing key and a hash of the device key, never the keys themselves;
- AutoLogika answers "paired" only after the owner accepted this device there. The answer may be asked for again.

One encrypted row in ``device_config`` (see sealed.py), removed when the owner disconnects. Keys and the code never appear in results, errors or logs.
"""
import asyncio
import base64
import binascii
import hashlib
import ipaddress
import json
import secrets
import ssl
import time
from typing import Annotated, Literal
from urllib.parse import urlsplit
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import httpx
from pydantic import Field, TypeAdapter, ValidationError

from . import owner_proof, sealed
from .bridge import CONTRACT, BridgeClient, BridgeError, ErrorBody, Ref, Strict
from .intake_flow import Intake

ROW = 'bridge_link'
PREFIX = 'JARVIS1-'
CODE_SECONDS = 600
POLL_SECONDS = 3      # how often the owner's decision is collected while the code works; later once a minute
SHARED = ipaddress.ip_network('100.64.0.0/10')  # Tailscale


class LinkError(Exception):
    """``str()`` is meant for the owner."""


class Waiting(Strict):
    state: Literal['WAITING']


class Paired(Strict):
    state: Literal['PAIRED']
    principal_id: Ref
    owner_id: Ref
    workshop_id: Ref
    provider_id: Ref
    scopes: Annotated[list[str], Field(max_length=10)]
    channels: Annotated[list[Literal['panel', 'voice']], Field(min_length=1, max_length=2)]


Answer = TypeAdapter(Annotated[Waiting | Paired, Field(discriminator='state')])


def _local(url):
    parts = urlsplit(url)
    try:
        address, port = ipaddress.IPv4Address(parts.hostname or ''), parts.port
    except ValueError:
        return False
    return (parts.scheme == 'https' and bool(port) and not (parts.username or parts.password or parts.query or parts.fragment or parts.path)
            and (address.is_private or address.is_loopback or address in SHARED) and not address.is_unspecified)


def read_text(text):
    """(addresses, fingerprint, code) from the text copied in AutoLogika."""
    text = ''.join(str(text or '').split())
    try:
        if not text.startswith(PREFIX) or len(text) > 2000:
            raise ValueError
        body = text[len(PREFIX):]
        data = json.loads(base64.b64decode(body + '=' * (-len(body) % 4), altchars=b'-_', validate=True))
        urls, fingerprint, code = data['a'], data['f'], data['c']
        good = (isinstance(urls, list) and 0 < len(urls) <= 6 and all(isinstance(u, str) for u in urls)
                and isinstance(fingerprint, str) and len(fingerprint) == 64 and isinstance(code, str) and 16 <= len(code) <= 64 and code.isascii())
        bytes.fromhex(fingerprint)
        urls = [u for u in urls if _local(u)] if good else []  # a public address of that computer is never contacted
        if not urls:
            raise ValueError
    except (ValueError, KeyError, TypeError, binascii.Error, RecursionError):
        raise LinkError('To nie jest kod z AutoLogiki. Skopiuj go tam jeszcze raz w całości.') from None
    return urls, fingerprint.lower(), code


def pinned(pem):
    """Trusts this one certificate and nothing else; the address may change, the certificate may not."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.load_verify_locations(cadata=pem)
    return context


def _certificate(url):
    parts = urlsplit(url)
    return ssl.get_server_certificate((parts.hostname, parts.port), timeout=3)


def _check(public_key, key_sha256):
    """The same short mark AutoLogika shows, so the owner can compare both screens."""
    text = hashlib.sha256(f'{public_key}.{key_sha256}'.encode()).hexdigest()[:12].upper()
    return ' '.join(text[i:i + 4] for i in (0, 4, 8))


class LinkedClient(BridgeClient):
    """Finds AutoLogika again when its computer got another address, and learns which confirmations it accepts now."""

    def __init__(self, link):
        super().__init__(link['urls'][0], link['device_key'], workshop_id=link['workshop_id'], provider_id=link['provider_id'], verify=pinned(link['certificate']))
        self.origins, self.principal_id, self.channels = link['urls'], link['principal_id'], tuple(link['channels'])
        self.revoked = False  # the owner disconnected: a conversation still open reads nothing more

    async def _send(self, *args, **more):
        if self.revoked:
            raise BridgeError('UNAUTHENTICATED')
        return await super()._send(*args, **more)

    async def _answers(self, origin):
        parts = urlsplit(origin)
        try:
            _, writer = await asyncio.wait_for(asyncio.open_connection(parts.hostname, parts.port), 2)
        except (OSError, TimeoutError):
            return False
        writer.close()
        return True

    async def connect(self):
        if self.revoked:
            raise BridgeError('UNAUTHENTICATED')
        for origin in self.origins:
            if len(self.origins) > 1 and not await self._answers(origin):
                continue
            self.url = origin + '/bridge/v1'
            try:
                capability = await super().connect()
                paired = (await self._call('GET', '/pairing', Paired, bound=False))[0]
            except BridgeError as exc:
                self.capability = None
                if exc.code == 'UNREACHABLE' and origin != self.origins[-1]:
                    continue
                raise
            self.channels = tuple(paired.channels)
            return capability
        raise BridgeError('UNREACHABLE')


class Link:
    def __init__(self, db, journal, key_file, *, label='JARVIS', monotonic=time.monotonic):
        """``db()``: context manager with a connection, committed on success. ``key_file``: used where Windows does not protect the keys."""
        self.db, self.journal, self.key_file, self.label, self.monotonic = db, journal, key_file, label, monotonic
        self.lock = asyncio.Lock()
        self.intakes = []    # conversations that may hold a question for the panel
        self.collecting = None

    # ------------------------------------------------------------------ stored state

    def _read(self):
        """(link or None, whether a stored link cannot be read on this computer)"""
        with self.db() as c:
            row = c.execute('SELECT value FROM device_config WHERE id=?', (ROW,)).fetchone()
        if row is None:
            return None, False
        try:
            value = json.loads(sealed.unseal(row[0], self.key_file))
        except (OSError, ValueError):
            return None, True
        good = isinstance(value, dict) and value.get('state') in ('waiting', 'paired')
        return (value, False) if good else (None, True)

    def _load(self):
        return self._read()[0]

    def _save(self, value):
        text = None if value is None else sealed.seal(json.dumps(value), self.key_file)
        with self.db() as c:
            if value is None:
                c.execute('DELETE FROM device_config WHERE id=?', (ROW,))
            else:
                c.execute('INSERT INTO device_config VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value,revision=revision+1,updated=excluded.updated',
                          (ROW, text, time.time()))

    @staticmethod
    def _view(value, **more):
        if value is None:
            return {'state': 'none', **more}
        return {'state': value['state'], 'check': value['check'], **({'voice': 'voice' in value['channels']} if value['state'] == 'paired' else {}), **more}

    # ------------------------------------------------------------------ pairing

    async def start(self, text):
        urls, fingerprint, code = read_text(text)
        async with self.lock:
            current = await asyncio.to_thread(self._load)
            if current is not None and current['state'] == 'paired':
                raise LinkError('JARVIS jest już połączony z AutoLogiką. Najpierw go rozłącz.')
            url, certificate = await self._find(urls, fingerprint)
            signing, device_key = Ed25519PrivateKey.generate(), secrets.token_urlsafe(32)
            public, digest = owner_proof.public_text(signing), hashlib.sha256(device_key.encode()).hexdigest()
            value = {'state': 'waiting', 'urls': [url, *(u for u in urls if u != url)], 'certificate': certificate, 'code': code, 'until': time.time() + CODE_SECONDS,
                     'kid': 'jarvis_' + uuid.uuid4().hex, 'device_key': device_key, 'check': _check(public, digest),
                     'signing_key': signing.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()}
            try:
                await asyncio.to_thread(sealed.seal, json.dumps(value), self.key_file)  # before AutoLogika hears of a device that could not be kept
            except OSError:
                raise LinkError('Nie udało się zabezpieczyć kluczy połączenia na tym komputerze. Sprawdź wolne miejsce na dysku i spróbuj ponownie.') from None
            view = await self._settle(value, await self._ask(value))
        self.collect()
        return view

    async def _find(self, urls, fingerprint):
        other = False
        for url in urls:
            try:
                certificate = await asyncio.to_thread(_certificate, url)
            except (OSError, ValueError):
                continue
            if secrets.compare_digest(hashlib.sha256(ssl.PEM_cert_to_DER_cert(certificate)).hexdigest(), fingerprint):
                return url, certificate
            other = True
        raise LinkError('Pod tym adresem odpowiada inny program niż AutoLogika z kodu. Skopiuj kod jeszcze raz.' if other
                        else 'Nie widzę AutoLogiki. Sprawdź, czy jest włączona, czy oba komputery są w tej samej sieci i czy zapora Windows ją przepuszcza.')

    async def _ask(self, value):
        signing = self._signing(value)
        body = {'contract_version': CONTRACT, 'code': value['code'], 'kid': value['kid'], 'owner_public_key': owner_proof.public_text(signing),
                'key_sha256': hashlib.sha256(value['device_key'].encode()).hexdigest(), 'device_label': self.label}
        try:
            async with httpx.AsyncClient(timeout=8, trust_env=False, follow_redirects=False, verify=pinned(value['certificate'])) as client:
                response = await client.post(value['urls'][0] + '/bridge/v1/pair', json=body)
            data = response.json()
            if response.status_code in (200, 202):
                return Answer.validate_python(data)
            code = ErrorBody.model_validate(data).code
        except (httpx.HTTPError, OSError):
            raise BridgeError('UNREACHABLE') from None
        except (ValueError, ValidationError, RecursionError):
            raise BridgeError('INVALID_RESPONSE') from None
        raise BridgeError(code)

    async def _settle(self, value, answer):
        if isinstance(answer, Paired):
            value = {k: v for k, v in value.items() if k not in ('code', 'until')} | answer.model_dump(exclude={'state', 'scopes'}) | {'state': 'paired'}
        await asyncio.to_thread(self._save, value)
        return self._view(value)

    def collect(self):
        """Wait for the owner's decision also with the settings closed."""
        if self.collecting is None or self.collecting.done():
            self.collecting = asyncio.create_task(self._collect())

    async def resume(self):
        """JARVIS starts: go on waiting only if a pairing was left open. Otherwise nothing touches the database later."""
        if ((await asyncio.to_thread(self._load)) or {}).get('state') == 'waiting':
            self.collect()

    async def _collect(self):
        late = False
        while True:
            await asyncio.sleep(60 if late else POLL_SECONDS)
            try:
                value = await asyncio.to_thread(self._load)
                if value is None or value['state'] == 'paired' or (await self.status())['state'] != 'waiting':
                    return
                late = time.time() > value['until']
            except Exception:  # e.g. a busy database: the next round tries again
                late = True

    async def stop(self):
        if self.collecting is not None:
            self.collecting.cancel()
            await asyncio.gather(self.collecting, return_exceptions=True)

    async def _ask_again(self, value):
        """The code no longer works, but the owner may have accepted this device earlier: then its key already does."""
        try:
            return await self._ask(value)
        except BridgeError as exc:
            if exc.code != 'UNAUTHENTICATED':
                raise
        client = BridgeClient(value['urls'][0], value['device_key'], verify=pinned(value['certificate']))
        return (await client._call('GET', '/pairing', Paired, bound=False))[0]

    async def status(self):
        """While the owner has not accepted yet, every look asks AutoLogika again. Only its clear "no" ends the wait."""
        async with self.lock:
            value, unreadable = await asyncio.to_thread(self._read)
            if unreadable:
                return self._view(None, problem='Nie mogę odczytać kluczy połączenia zapisanych na innym komputerze lub koncie. '
                                                'Odłącz JARVIS-a w AutoLogice i połącz go od nowa.')
            if value is None or value['state'] == 'paired':
                return self._view(value)
            try:
                return await self._settle(value, await self._ask_again(value))
            except BridgeError as exc:
                if exc.code not in ('UNAUTHENTICATED', 'FORBIDDEN', 'IDENTITY_CONFLICT', 'INVALID_INPUT'):
                    return self._view(value, problem='AutoLogika chwilowo nie odpowiada.' if time.time() < value['until']
                                      else 'AutoLogika nie odpowiada. Jeśli połączenie anulowano, kliknij „Anuluj” i skopiuj nowy kod.')
                await asyncio.to_thread(self._save, None)
                return self._view(None, problem='AutoLogika odrzuciła to urządzenie.' if exc.code == 'FORBIDDEN' else 'Kod wygasł albo połączenie anulowano w AutoLogice. Skopiuj nowy kod.')

    async def test(self):
        value = await asyncio.to_thread(self._load)
        if value is None or value['state'] != 'paired':
            raise LinkError('JARVIS nie jest połączony z AutoLogiką.')
        client = LinkedClient(value)
        try:
            capability = await client.connect()
        except BridgeError as exc:
            raise LinkError('AutoLogika odłączyła JARVIS-a. Rozłącz go tutaj i połącz od nowa.' if exc.code == 'UNAUTHENTICATED' else f'{exc}.') from None
        current = {**value, 'channels': list(client.channels)}
        if current != value:
            await asyncio.to_thread(self._save, current)
        return self._view(current, ready='intake:commit' in capability.capabilities)

    async def forget(self):
        async with self.lock:
            for intake in self.intakes:
                intake.client.revoked = True
                intake.preview = None  # its question can no longer be answered
            await asyncio.to_thread(self._save, None)
        return self._view(None)

    # ------------------------------------------------------------------ use

    @staticmethod
    def _signing(value):
        return serialization.load_pem_private_key(value['signing_key'].encode(), None)

    def intake(self, session_id):
        """An ``Intake`` for one conversation, or None when AutoLogika is not paired."""
        value = self._load()
        if value is None or value['state'] != 'paired':
            return None
        signing = self._signing(value)

        def sign(preview, turn_id, channel, expires):
            current = self._load()
            if current is None or current.get('kid') != value['kid']:  # disconnected during the conversation
                raise BridgeError('UNAUTHENTICATED')
            return owner_proof.issue(signing, preview_expires=expires, kid=value['kid'], workshop_id=value['workshop_id'], provider_id=value['provider_id'],
                                     generation=preview.generation, principal_id=value['principal_id'], operation_id=preview.operation_id,
                                     plan_sha256=preview.plan_sha256, owner_id=value['owner_id'], session_id=session_id, turn_id=turn_id, channel=channel)
        return self.watch(Intake(LinkedClient(value), sign, journal=self.journal))

    def watch(self, intake):
        self.intakes = [i for i in self.intakes if not i.closed] + [intake]
        return intake

    def questions(self):
        """What the owner may confirm in the panel: exactly the text that would be read to him."""
        return [{'id': i.question, 'text': i.open_text} for i in self.intakes if not i.closed and i.open_text]

    async def answer(self, question, save):
        """The owner pressed a button next to ``question``. None: it is no longer open."""
        intake = next((i for i in self.intakes if not i.closed and i.open_text and i.question == question), None)
        if intake is None:
            return None
        return await (intake.confirm(question, 'panel_' + uuid.uuid4().hex, 'panel') if save else intake.cancel(question))
