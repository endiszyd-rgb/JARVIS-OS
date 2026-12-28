"""CL-305: burner alarms as Web Push — encryption, signature, device list, delivery and what never leaves the server."""
import asyncio
import contextlib
import json
import sqlite3
from contextlib import closing

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient

from jarvis import burner, push
from jarvis.main import create_app

KEY = 'p' * 40
OWNER = {'X-Jarvis-Key': KEY}
APPLE = 'https://web.push.apple.com/QSyntheticDevice'
GOOGLE = 'https://fcm.googleapis.com/fcm/send/synthetic'


class Phone:
    """The receiving side, written from RFC 8291 independently of push.encrypt."""

    def __init__(self):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.public = push._public_bytes(self.key.public_key())
        self.secret = b'0123456789abcdef'
        self.p256dh, self.auth = push.b64(self.public), push.b64(self.secret)

    def read(self, body):
        salt, size, length = body[:16], int.from_bytes(body[16:20], 'big'), body[20]
        sender, record = body[21:21 + length], body[21 + length:]
        assert size == 4096 and len(record) <= size
        shared = self.key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), sender))
        ikm = push._hkdf(self.secret, shared, b'WebPush: info\0' + self.public + sender, 32)
        plain = AESGCM(push._hkdf(salt, ikm, b'Content-Encoding: aes128gcm\0', 16)).decrypt(push._hkdf(salt, ikm, b'Content-Encoding: nonce\0', 12), record, None)
        assert plain.endswith(b'\x02')
        return json.loads(plain[:-1])


def test_encryption_matches_the_rfc_8291_example():
    body = push.encrypt(b'When I grow up, I want to be a watermelon',
                        'BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4', 'BTBZMqHH6r4Tts7J_aSIgg',
                        ephemeral=push._private('yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw'), salt=push.unb64('DGv6ra1nlYgDCS1FRnbzlw', 16))
    assert push.b64(body) == ('DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl'
                              '7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN')


@pytest.mark.parametrize('endpoint', [
    'http://web.push.apple.com/x', 'https://web.push.apple.com.evil.example/x', 'https://evil.example/web.push.apple.com', 'https://push.apple.com.evil/x',
    'https://user:pw@web.push.apple.com/x', 'https://web.push.apple.com:8443/x', 'https://127.0.0.1/x', 'https://web.push.apple.com', 'https://web.push.apple.com:x/a',
    'https://fcm.googleapis.com/a b', 'https://xfcm.googleapis.com/a', 'https://web.push.apple.com/' + 'x' * 1000, '', None])
def test_only_browser_push_networks_are_contacted(endpoint):
    with pytest.raises(ValueError):
        push.check_endpoint(endpoint)


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path / 'push.db', KEY)
    app.state.path, app.state.requests, app.state.reply = tmp_path / 'push.db', [], lambda request: 201

    def network(request):
        app.state.requests.append(request)
        reply = app.state.reply(request)
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(reply)

    app.state.notifier.transport = httpx.MockTransport(network)
    app.state.notifier.sleep = lambda seconds: asyncio.sleep(0)
    return app


@pytest.fixture
def client(app):
    with TestClient(app, base_url='http://127.0.0.1:17321') as c:
        yield c


def add(client, phone, endpoint=APPLE, name='iPhone'):
    return client.post('/api/v1/push/devices', headers=OWNER, json={'endpoint': endpoint, 'p256dh': phone.p256dh, 'auth': phone.auth, 'name': name})


def test_test_message_reaches_the_device_encrypted_and_signed(client, app):
    phone = Phone()
    key = client.get('/api/v1/push', headers=OWNER).json()['public_key']
    ident = add(client, phone).json()['id']
    assert client.post(f'/api/v1/push/devices/{ident}/test', headers=OWNER).json() == {'sent': 1, 'failed': 0}
    request, = app.state.requests
    assert str(request.url) == APPLE and request.headers['content-encoding'] == 'aes128gcm' and int(request.headers['ttl']) > 0
    assert b'JARVIS' not in request.content and phone.read(request.content)['title'] == 'JARVIS'
    scheme, token, public = request.headers['authorization'].replace(',', '').split()
    head, claims, signature = token.removeprefix('t=').split('.')
    assert scheme == 'vapid' and public == 'k=' + key
    raw = push.unb64(signature, 64)
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.unb64(key, 65)).verify(
        encode_dss_signature(int.from_bytes(raw[:32], 'big'), int.from_bytes(raw[32:], 'big')), f'{head}.{claims}'.encode(), ec.ECDSA(hashes.SHA256()))
    import base64
    data = json.loads(base64.urlsafe_b64decode(claims + '=' * (-len(claims) % 4)))
    assert data['aud'] == 'https://web.push.apple.com' and data['sub'].startswith('https://')
    listed = client.get('/api/v1/push', headers=OWNER)
    assert listed.json()['public_key'] == key and listed.json()['devices'][0]['last_ok']
    assert APPLE not in listed.text and phone.auth not in listed.text and phone.p256dh not in listed.text


def test_device_list_is_owner_only_bounded_and_without_duplicates(client):
    for call in (client.get('/api/v1/push'), client.post('/api/v1/push/devices', json={}), client.delete('/api/v1/push/devices/' + '0' * 32)):
        assert call.status_code == 401
    phone = Phone()
    first = add(client, phone).json()['id']
    assert add(client, phone, name='iPhone Endiego').json()['id'] == first
    assert [d['name'] for d in client.get('/api/v1/push', headers=OWNER).json()['devices']] == ['iPhone Endiego']
    assert [add(client, phone, f'{GOOGLE}{n}').status_code for n in range(10)] == [201] * 9 + [409]
    assert client.delete(f'/api/v1/push/devices/{first}', headers=OWNER).status_code == 200
    assert client.delete(f'/api/v1/push/devices/{first}', headers=OWNER).status_code == 404
    assert client.post(f'/api/v1/push/devices/{first}/test', headers=OWNER).status_code == 502


@pytest.mark.parametrize('change', [{'endpoint': 'https://192.168.1.10/x'}, {'auth': 'krotki'}, {'p256dh': push.b64(b'\x04' + b'\x01' * 64)}, {'p256dh': '$$$'}])
def test_bad_registration_is_refused_and_not_stored(client, change):
    phone = Phone()
    response = client.post('/api/v1/push/devices', headers=OWNER, json={'endpoint': APPLE, 'p256dh': phone.p256dh, 'auth': phone.auth, **change})
    assert response.status_code == 422 and client.get('/api/v1/push', headers=OWNER).json()['devices'] == []


def deliver(app, **options):
    return asyncio.run(app.state.notifier.send('Awaria', 'opis', tag='burner', view='heating', **options))


def test_retry_unsubscribed_device_and_one_failure_not_stopping_the_others(client, app):
    phone = Phone()
    for name in ('gone', 'flaky', 'dead', 'fine'):
        add(client, phone, GOOGLE + name, name)
    attempts = {}

    def reply(request):
        name = str(request.url).removeprefix(GOOGLE)
        attempts[name] = attempts.get(name, 0) + 1
        return {'gone': 410, 'fine': 201, 'flaky': 503 if attempts[name] < 3 else 201, 'dead': httpx.ConnectError('offline')}[name]

    app.state.reply = reply
    assert deliver(app) == {'sent': 2, 'failed': 2}
    assert attempts == {'gone': 1, 'flaky': 3, 'dead': 4, 'fine': 1}
    devices = {d['name']: d for d in client.get('/api/v1/push', headers=OWNER).json()['devices']}
    assert set(devices) == {'flaky', 'dead', 'fine'} and devices['dead']['last_error'] and not devices['flaky']['last_error']


def test_removing_a_device_stops_the_remaining_attempts(client, app):
    ident = add(client, Phone()).json()['id']
    app.state.reply = lambda request: 503

    async def removed_while_waiting(seconds):
        with contextlib.closing(sqlite3.connect(app.state.path)) as c, c:
            assert push.remove(c, ident) is True

    app.state.notifier.sleep = removed_while_waiting
    assert deliver(app) == {'sent': 0, 'failed': 0} and len(app.state.requests) == 1


def test_no_attempt_starts_after_the_removal_was_answered(client, app, monkeypatch):
    ident = add(client, Phone()).json()['id']
    notifier, read = app.state.notifier, app.state.notifier._registered

    def removed_just_after_reading(wanted):
        device = read(wanted)
        assert client.delete('/api/v1/push/devices/' + ident, headers=OWNER).status_code == 200
        return device

    monkeypatch.setattr(notifier, '_registered', removed_just_after_reading)
    assert deliver(app) == {'sent': 0, 'failed': 0} and app.state.requests == []


def test_a_failed_removal_leaves_the_device_working(client, app, monkeypatch):
    ident = add(client, Phone()).json()['id']
    app.state.reply = lambda request: 201
    with monkeypatch.context() as broken:
        broken.setattr(push, 'remove', lambda c, wanted: False)
        assert client.delete('/api/v1/push/devices/' + ident, headers=OWNER).status_code == 404
    assert deliver(app) == {'sent': 1, 'failed': 0}


def test_the_device_address_is_not_in_the_logs(client, app, caplog):
    add(client, Phone())
    app.state.reply = lambda request: 201
    with caplog.at_level('DEBUG'):
        assert deliver(app)['sent'] == 1
    assert 'https://web.push.apple.com/…' in caplog.text and APPLE not in caplog.text and APPLE.rsplit('/', 1)[1] not in caplog.text


@pytest.mark.parametrize('late', [410, 503])
def test_a_late_answer_does_not_touch_a_renewed_registration(client, app, late):
    old, new = Phone(), Phone()
    ident = add(client, old).json()['id']

    def reply(request):
        if len(app.state.requests) > 1:
            return 201
        with contextlib.closing(sqlite3.connect(app.state.path)) as c, c:  # the phone registers again during the request
            assert push.add(c, APPLE, new.p256dh, new.auth, 'iPhone') == ident
        return late

    app.state.reply = reply
    assert deliver(app, delays=()) == {'sent': 0, 'failed': 1}
    device, = client.get('/api/v1/push', headers=OWNER).json()['devices']
    assert device['id'] == ident and device['last_error'] == '' and device['last_ok'] is None
    app.state.requests.clear()
    app.state.reply = lambda request: 201
    assert deliver(app) == {'sent': 1, 'failed': 0} and new.read(app.state.requests[-1].content)['title'] == 'Awaria'


def test_an_alarm_reaches_a_phone_that_renewed_its_registration_between_attempts(client, app):
    old, new = Phone(), Phone()
    add(client, old)
    app.state.reply = lambda request: 503 if len(app.state.requests) == 1 else 201

    async def renewed(seconds):
        with contextlib.closing(sqlite3.connect(app.state.path)) as c, c:
            push.add(c, APPLE, new.p256dh, new.auth, 'iPhone')

    app.state.notifier.sleep = renewed
    assert deliver(app) == {'sent': 1, 'failed': 0} and new.read(app.state.requests[1].content)['title'] == 'Awaria'


def test_redirects_are_not_followed(client, app):
    add(client, Phone())
    app.state.reply = lambda request: 307
    assert deliver(app, delays=()) == {'sent': 0, 'failed': 1} and len(app.state.requests) == 1


STATE = {'state': 'PRACA', 'fault': ''}


def test_burner_alarms_are_pushed_once_and_a_broken_notifier_does_not_stop_the_monitor(client, app, monkeypatch):
    config = burner.BurnerConfig(enabled=True, url='http://192.168.1.50', token='t' * 20, offline_alarm_seconds=60)
    clock, answer, sent = [1000.0], [STATE], []

    async def read_state(config, transport=None):
        if answer[0] is None:
            raise burner.HTTPException(502, 'Palnik nie odpowiada')
        return answer[0]

    monkeypatch.setattr(burner, 'read_state', read_state)
    monkeypatch.setattr(burner, 'store_point', lambda *a, **k: None)

    def database():
        c = sqlite3.connect(app.state.path)
        c.row_factory = sqlite3.Row
        return c

    monitor = burner.Monitor(database, lambda *a: None, clock=lambda: clock[0])
    monitor.on_alarm = lambda title, message: sent.append((title, message))

    def poll(state, at):
        answer[0], clock[0] = state, at
        asyncio.run(monitor.poll_once(config))

    fault = {'state': burner.FAULT_STATE, 'fault': 'brak płomienia'}
    for state, at in ((STATE, 1000), (fault, 1010), (fault, 1020), (STATE, 1030), (None, 1050), (None, 1100), (None, 1200)):
        poll(state, at)
    assert [title for title, _ in sent] == ['Awaria palnika', 'Ogrzewanie: brak kontaktu'] and 'brak płomienia' in sent[0][1]

    def broken(title, message):
        raise RuntimeError('boom')
    monitor.on_alarm = broken
    poll(STATE, 1300)
    poll(fault, 1310)
    assert monitor.state == fault


def test_the_running_app_sends_burner_alarms(client, app):
    phone = Phone()
    add(client, phone)
    client.portal.call(lambda: app.state.burner_monitor.on_alarm('Awaria palnika', 'Awaria palnika: test'))
    for _ in range(100):
        if app.state.requests and not app.state.notifier.jobs:
            break
        client.portal.call(asyncio.sleep, 0.02)
    message = phone.read(app.state.requests[0].content)
    assert message['title'] == 'Awaria palnika' and message['view'] == 'heating'
    with closing(sqlite3.connect(app.state.path)) as c:
        audits = [row[0] for row in c.execute("SELECT detail FROM audit WHERE event LIKE 'push.%'")]
    assert audits and not any(secret in text for text in audits for secret in (APPLE, phone.auth, phone.p256dh))


def test_worker_only_shows_notifications():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / 'frontend' / 'public' / 'push-worker.js').read_text(encoding='utf-8')
    assert "addEventListener('push'" in text and "'fetch'" not in text and 'caches' not in text
