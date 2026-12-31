"""CL-106: pairing with AutoLogika over real TLS, against a small server with its own certificate, and saving from the panel."""
import asyncio
import base64
import contextlib
from datetime import datetime, timedelta, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sqlite3
import ssl
import sys
import threading
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
import pytest

from jarvis import bridge_link, sealed
from jarvis.bridge import BridgeError
from jarvis.main import create_app
from tests.test_intake_flow import JAN, JEEP, SAID, Talk, Workshop
from tests.test_intake_voice import DATA, END, SAVE, YES, Script
from tests.test_live_voice import KEY, enable

HEAD = {'X-Jarvis-Key': KEY}
PAIRED = {'state': 'PAIRED', 'principal_id': 'jarvis_1', 'owner_id': 'owner_1', 'workshop_id': 'w', 'provider_id': 'p', 'scopes': ['intake:commit'], 'channels': ['panel']}
CAPABILITY = {'contract_version': '1.0-draft', 'provider_id': 'p', 'workshop_id': 'w', 'generation': 'g', 'mode': 'LAB', 'capabilities': ['intake:commit'],
              'timezone': 'Europe/Warsaw', 'default_diagnostic_minutes': 60}


def error(code):
    return {'code': code, 'message': 'x', 'request_id': '33333333-3333-4333-8333-333333333333', 'retryable': False}


@pytest.fixture(autouse=True)
def nothing_in_the_background(monkeypatch):
    monkeypatch.setattr(bridge_link, 'POLL_SECONDS', 600)  # a test that needs the background sets its own pace


@pytest.fixture
def autologika(tmp_path):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'AutoLogika Bridge')])
    now = datetime.now(timezone.utc)
    cert = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(7).not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=9)).sign(key, hashes.SHA256())
    pem = tmp_path / 'server.txt'
    pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))

    class Handler(BaseHTTPRequestHandler):
        def answer(self):
            body = json.loads(self.rfile.read(int(self.headers.get('content-length') or 0)) or 'null')
            server.seen.append((self.path, body, self.headers.get('authorization')))
            status, data = server.replies[self.path.removeprefix('/bridge/v1')]
            data = json.dumps(data).encode()
            self.send_response(status); self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
        do_GET = do_POST = answer

        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem)
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    server.seen, server.replies = [], {'/pair': (202, {'state': 'WAITING'}), '/capabilities': (200, CAPABILITY), '/pairing': (200, PAIRED)}
    server.fingerprint, server.origin = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest(), f'https://127.0.0.1:{server.server_port}'
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    yield server
    server.shutdown(); server.server_close()


def code(server, **change):
    data = {'a': [server.origin], 'f': server.fingerprint, 'c': 'c' * 22, **change}
    return 'JARVIS1-' + base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip('=')


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / 'link.db', KEY), base_url='http://127.0.0.1:17321') as value:
        yield value


def stored(client):
    return client.app.state.bridge_link._load()


def raw(client):
    """What a person with only the database, or its backup, would see."""
    with contextlib.closing(sqlite3.connect(client.app.state.runtime_config.database_path)) as c:
        row = c.execute("SELECT value FROM device_config WHERE id='bridge_link'").fetchone()
    return row and row[0]


def start(client, text):
    return client.post('/api/v1/bridge/link', json={'text': text}, headers=HEAD)


def status(client):
    return client.get('/api/v1/bridge/link', headers=HEAD).json()


def test_off_until_the_owner_pairs(client):
    assert status(client) == {'state': 'none'} and client.app.state.intake_factory('s') is None and stored(client) is None
    assert client.get('/api/v1/bridge/link').status_code == 401 and client.get('/api/v1/intake/questions').status_code == 401


def test_pairing_waits_for_the_owner_and_hands_out_no_key(client, autologika):
    waiting = start(client, '  ' + code(autologika)[:40] + '\n' + code(autologika)[40:]).json()
    assert waiting['state'] == 'waiting' and client.app.state.intake_factory('s') is None
    path, body, authorization = autologika.seen[0]
    row = stored(client)
    assert authorization is None and body['key_sha256'] == hashlib.sha256(row['device_key'].encode()).hexdigest()
    assert waiting['check'].replace(' ', '') == hashlib.sha256(f"{body['owner_public_key']}.{body['key_sha256']}".encode()).hexdigest()[:12].upper()
    assert status(client) == waiting
    autologika.replies['/pair'] = (200, PAIRED)
    done = status(client)
    assert done == {**waiting, 'state': 'paired', 'voice': False} and 'code' not in stored(client)
    assert client.app.state.intake_factory('s') is not None
    sent, audit = json.dumps(autologika.seen), client.get('/api/v1/audit', headers=HEAD).text
    for secret in (row['device_key'], row['signing_key'], row['signing_key'].splitlines()[1]):
        assert secret not in sent and secret not in json.dumps([waiting, done]) and secret not in audit
    assert start(client, code(autologika)).status_code == 409  # one AutoLogika at a time


@pytest.mark.parametrize('change', [{'f': '0' * 64}, {'a': ['https://127.0.0.1:1']}])
def test_nothing_is_sent_to_another_program(client, autologika, change):
    answer = start(client, code(autologika, **change))
    assert answer.status_code == 409 and autologika.seen == [] and stored(client) is None


def test_other_texts_are_refused(client, autologika):
    for text in ('x', 'JARVIS1-', 'JARVIS1-ą', *(code(autologika, a=a) for a in ([], ['http://192.168.1.2:8788'], ['https://8.8.8.8:1'], ['https://example.com:1'], ['https://u@10.0.0.1:1'], ['https://10.0.0.1:99999'])), code(autologika, f='z' * 64), code(autologika, c=1)):
        answer = start(client, text)
        assert answer.status_code == 409 and 'kod z AutoLogiki' in answer.json()['detail'], text
    assert autologika.seen == []


def test_a_rejected_or_expired_code_ends_the_wait_and_a_break_does_not(client, autologika):
    start(client, code(autologika))
    autologika.replies['/pair'] = (503, error('UNAVAILABLE'))
    assert status(client)['state'] == 'waiting'
    autologika.replies['/pair'] = (403, error('FORBIDDEN'))
    assert 'odrzuciła' in status(client)['problem'] and stored(client) is None
    autologika.replies['/pair'] = (401, error('UNAUTHENTICATED'))
    assert 'wygasł' in start(client, code(autologika)).json()['detail'] and stored(client) is None


def pair(client, server, **change):
    server.replies['/pair'] = server.replies['/pairing'] = (200, {**PAIRED, **change})
    assert start(client, code(server)).json()['state'] == 'paired'


def test_check_learns_voice_and_notices_a_disconnection(client, autologika):
    pair(client, autologika)
    check = lambda: client.post('/api/v1/bridge/link/test', headers=HEAD)
    assert check().json()['ready'] is True and check().json()['voice'] is False
    autologika.replies['/pairing'] = (200, {**PAIRED, 'channels': ['panel', 'voice']})
    assert check().json()['voice'] is True and status(client)['voice'] is True
    autologika.replies['/capabilities'] = (401, error('UNAUTHENTICATED'))
    assert 'odłączyła' in check().json()['detail']
    assert client.delete('/api/v1/bridge/link', headers=HEAD).json() == {'state': 'none'} and stored(client) is None


def test_a_new_address_is_found_and_another_certificate_is_not_trusted(client, autologika):
    pair(client, autologika)
    link = stored(client)
    found = bridge_link.LinkedClient({**link, 'urls': ['https://127.0.0.1:1', autologika.origin]})
    assert asyncio.run(found.connect()).workshop_id == 'w' and found.url.startswith(autologika.origin)
    other = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'AutoLogika Bridge')])
    fake = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(other.public_key()).serial_number(7).not_valid_before(datetime(2025, 1, 1)).not_valid_after(datetime(2049, 1, 1)).sign(other, hashes.SHA256())
    before = len(autologika.seen)
    with pytest.raises(BridgeError) as refused:
        asyncio.run(bridge_link.LinkedClient({**link, 'certificate': fake.public_bytes(serialization.Encoding.PEM).decode()}).connect())
    assert refused.value.code == 'UNREACHABLE' and len(autologika.seen) == before


def test_after_disconnecting_nothing_can_be_signed(client, autologika):
    pair(client, autologika)
    intake = client.app.state.intake_factory('s')
    client.delete('/api/v1/bridge/link', headers=HEAD)
    with pytest.raises(BridgeError):
        intake.sign(None, 't', 'panel', time.time() + 60)


KEYS = pytest.mark.parametrize('system', [pytest.param(True, marks=pytest.mark.skipif(sys.platform != 'win32', reason='Windows only')), False])


@KEYS
def test_the_database_alone_does_not_give_the_keys_away(client, autologika, monkeypatch, system):
    monkeypatch.setattr(sealed, 'WINDOWS', system)
    start(client, code(autologika))
    link = stored(client)
    for secret in (link['device_key'], link['signing_key'].splitlines()[1], link['code'], link['kid']):
        assert secret not in raw(client)
    autologika.replies['/pair'] = (200, PAIRED)
    assert status(client)['state'] == 'paired'
    link = stored(client)
    assert link['device_key'] not in raw(client) and link['signing_key'].splitlines()[1] not in raw(client)
    key_file = client.app.state.bridge_link.key_file
    assert key_file.exists() is not system
    if not system and sys.platform != 'win32':
        assert key_file.stat().st_mode & 0o777 == 0o600


@KEYS
def test_a_database_moved_to_another_computer_asks_to_pair_again(client, autologika, monkeypatch, system):
    monkeypatch.setattr(sealed, 'WINDOWS', system)
    pair(client, autologika)
    if system:
        def refuse(*_):
            raise OSError('another Windows account')
        with monkeypatch.context() as other:
            other.setattr(sealed, '_dpapi', refuse)
            moved, intake = status(client), client.app.state.intake_factory('s')
        assert status(client)['state'] == 'paired'  # a passing failure removes nothing
    else:
        client.app.state.bridge_link.key_file.unlink()
        moved, intake = status(client), client.app.state.intake_factory('s')
    assert moved['state'] == 'none' and 'połącz' in moved['problem'].lower() and intake is None
    client.delete('/api/v1/bridge/link', headers=HEAD)
    assert status(client) == {'state': 'none'}
    pair(client, autologika)
    assert client.app.state.intake_factory('s') is not None


def test_keys_that_cannot_be_protected_are_not_stored(client, autologika, monkeypatch):
    def refuse(*_):
        raise OSError('disk full')
    monkeypatch.setattr(sealed, 'seal', refuse)
    answer = start(client, code(autologika))
    assert answer.status_code == 409 and 'zabezpieczyć' in answer.json()['detail'] and raw(client) is None and autologika.seen == []


def until(ready):
    for _ in range(100):
        if ready():
            return
        time.sleep(0.05)
    assert ready()


def test_the_approval_is_collected_with_the_settings_closed(client, autologika, monkeypatch):
    monkeypatch.setattr(bridge_link, 'POLL_SECONDS', 0.05)
    assert start(client, code(autologika)).json()['state'] == 'waiting'
    autologika.replies['/pair'] = (200, PAIRED)
    until(lambda: stored(client)['state'] == 'paired')


def test_the_wait_goes_on_after_a_restart_and_stops_when_cancelled(client, autologika, monkeypatch, tmp_path):
    monkeypatch.setattr(bridge_link, 'POLL_SECONDS', 0.05)
    start(client, code(autologika))
    row = stored(client)
    client.delete('/api/v1/bridge/link', headers=HEAD)
    time.sleep(0.3)
    before = len(autologika.seen)
    time.sleep(0.3)
    assert len(autologika.seen) == before and stored(client) is None
    app = create_app(tmp_path / 'again.db', KEY)
    app.state.bridge_link._save(row)
    autologika.replies['/pair'] = (200, PAIRED)
    with TestClient(app, base_url='http://127.0.0.1:17321') as again:
        until(lambda: stored(again)['state'] == 'paired')


def test_an_approval_missed_for_longer_than_the_code_lives_still_counts(client, autologika):
    start(client, code(autologika))
    row = stored(client)
    client.app.state.bridge_link._save({**row, 'until': time.time() - 3600})
    autologika.replies['/pair'] = (401, error('UNAUTHENTICATED'))
    assert status(client)['state'] == 'paired' and stored(client)['principal_id'] == 'jarvis_1' and 'code' not in stored(client)
    assert autologika.seen[-1][0] == '/bridge/v1/pairing' and autologika.seen[-1][2] == 'Bearer ' + row['device_key']


@pytest.mark.parametrize('reply', ['UNAVAILABLE', 'RECOVERY_REQUIRED', 'BRIDGE_DISABLED'])
def test_no_clear_answer_never_ends_the_wait(client, autologika, reply):
    start(client, code(autologika))
    client.app.state.bridge_link._save({**stored(client), 'until': time.time() - 3600})
    autologika.replies['/pair'] = (503, error(reply))
    seen = status(client)
    assert seen['state'] == 'waiting' and 'Anuluj' in seen['problem']
    autologika.replies['/pair'] = autologika.replies['/pairing'] = (401, error('UNAUTHENTICATED'))
    assert 'wygasł' in status(client)['problem'] and stored(client) is None


def test_addresses_outside_the_private_network_are_skipped(client, autologika):
    assert start(client, code(autologika, a=['https://8.8.8.8:8788', autologika.origin])).json()['state'] == 'waiting'
    assert stored(client)['urls'] == [autologika.origin]


def test_disconnecting_also_stops_the_open_conversation(client, autologika):
    pair(client, autologika)
    intake = client.app.state.intake_factory('s')
    asyncio.run(intake.client.connect())
    client.delete('/api/v1/bridge/link', headers=HEAD)
    before = len(autologika.seen)
    for read in (lambda: intake.client.search_customers('name', 'Jan'), intake.client.connect):
        with pytest.raises(BridgeError) as refused:
            asyncio.run(read())
        assert refused.value.code == 'UNAUTHENTICATED'
    assert len(autologika.seen) == before
    pair(client, autologika)
    with pytest.raises(BridgeError):  # a new pairing does not wake the old conversation
        asyncio.run(intake.client.connect())


# ------------------------------------------------------------------ the panel is the only place that saves, unless AutoLogika allows voice

def conversation(tmp_path, steps, *, channels=('panel',), inside=None):
    server, talks = Workshop([JAN], [JEEP]), []
    script = Script([[dict(e) if isinstance(e, dict) else e for e in step] for step in steps])
    app = create_app(tmp_path / 'panel.db', KEY)
    app.state.live_provider_factory = lambda config: script

    def factory(session_id):
        talk = Talk(server)
        talk.intake.client.channels = channels
        talks.append(talk)
        return app.state.bridge_link.watch(talk.intake)
    app.state.intake_factory = factory
    with TestClient(app, base_url='http://127.0.0.1:17321') as client:
        enable(client)
        with client.websocket_connect('/api/v1/voice/live') as ws:
            ws.send_json({'type': 'auth', 'token': KEY})
            while True:
                message = ws.receive()
                if message['type'] == 'websocket.close' or message.get('text') and json.loads(message['text'])['type'] in ('ended', 'error'):
                    break
        inside(client, server, talks[0])
    return script


def test_a_spoken_yes_is_not_enough_and_the_question_outlives_the_conversation(tmp_path):
    def inside(client, server, talk):
        assert server.saved() == 0 and talk.signed == []
        [question] = client.get('/api/v1/intake/questions', headers=HEAD).json()['items']
        assert SAID['usterka'] in question['text'] and question['text'].endswith('Zapisać?')
        path = '/api/v1/intake/questions/'
        assert client.post(path + 'inne', json={'save': True}, headers=HEAD).status_code == 404 and server.saved() == 0
        assert client.post(path + question['id'], json={'save': True}).status_code == 401 and server.saved() == 0
        done = client.post(path + question['id'], json={'save': True}, headers=HEAD).json()
        assert done['saved'] is True and done['order_number'] and done['items'] == [] and server.saved() == 1
        assert talk.signed[0][1].startswith('panel_') and talk.signed[0][2] == 'panel'
        assert client.post(path + question['id'], json={'save': True}, headers=HEAD).status_code == 404 and server.saved() == 1
    script = conversation(tmp_path, [[DATA], [END, YES, SAVE], [END]], inside=inside)
    assert all(a['potwierdzenie_w_panelu'] is True and 'wymaga_potwierdzenia' not in a and 'przyciskiem w panelu' in a['pytanie'] for a in script.answers)


def test_the_owner_may_refuse_in_the_panel(tmp_path):
    def inside(client, server, talk):
        [question] = client.get('/api/v1/intake/questions', headers=HEAD).json()['items']
        assert client.post('/api/v1/intake/questions/' + question['id'], json={'save': False}, headers=HEAD).json()['items'] == []
        assert server.saved() == 0 and talk.signed == []
    conversation(tmp_path, [[DATA], [END]], inside=inside)


def test_with_voice_allowed_a_spoken_yes_saves_and_no_question_stays(tmp_path):
    def inside(client, server, talk):
        assert server.saved() == 1 and talk.signed[0][2] == 'voice'
        assert client.get('/api/v1/intake/questions', headers=HEAD).json() == {'items': []}
    conversation(tmp_path, [[DATA], [END, YES, SAVE], [END]], channels=('panel', 'voice'), inside=inside)


def test_refusing_while_the_save_is_on_its_way_tells_the_truth(tmp_path):
    def inside(client, server, talk):
        link = client.app.state.bridge_link
        [question] = link.questions()

        async def both():
            started, commit = asyncio.Event(), talk.intake.client.commit

            async def slow(*args):
                started.set()
                await asyncio.sleep(0.05)
                return await commit(*args)
            talk.intake.client.commit = slow
            save = asyncio.ensure_future(link.answer(question['id'], True))
            await asyncio.wait_for(started.wait(), 5)
            return await asyncio.gather(save, link.answer(question['id'], False))
        saved, refused = client.portal.call(both)
        assert server.saved() == 1 and saved['zapisano_w_autologice'] is True
        assert refused['zapisano_w_autologice'] is True and refused['numer_zlecenia'] == saved['numer_zlecenia']
    conversation(tmp_path, [[DATA], [END]], inside=inside)


def test_refusing_an_old_question_leaves_a_newer_one_alone(tmp_path):
    def inside(client, server, talk):
        old = talk.intake.question

        async def later():
            async with talk.intake.lock:  # new data arrives while the refusal waits for its turn
                refusal = asyncio.ensure_future(client.app.state.bridge_link.answer(old, False))
                await asyncio.sleep(0.05)
                talk.intake.preview = None
                talk.intake.draft.fields['usterka'] = 'nowa usterka'
                await talk.intake._next()
            return await refusal
        assert client.portal.call(later) is None
        assert talk.intake.question not in (None, old) and talk.intake.draft.fields['usterka'] == 'nowa usterka'
    conversation(tmp_path, [[DATA], [END]], inside=inside)


def test_a_question_disappears_with_the_link_and_the_button_does_not_crash(tmp_path):
    def inside(client, server, talk):
        [question] = client.get('/api/v1/intake/questions', headers=HEAD).json()['items']
        answer = lambda: client.post('/api/v1/intake/questions/' + question['id'], json={'save': True}, headers=HEAD)

        def refuse(*args):
            raise BridgeError('UNAUTHENTICATED')
        talk.intake.sign, sign = refuse, talk.intake.sign
        told = answer()
        assert told.status_code == 200 and told.json()['saved'] is False and 'klucza' in told.json()['message'] and server.saved() == 0
        talk.intake.sign = sign
    conversation(tmp_path, [[DATA], [END]], inside=inside)

    def gone(client, server, talk):
        [question] = client.get('/api/v1/intake/questions', headers=HEAD).json()['items']
        client.delete('/api/v1/bridge/link', headers=HEAD)
        assert client.get('/api/v1/intake/questions', headers=HEAD).json() == {'items': []}
        assert client.post('/api/v1/intake/questions/' + question['id'], json={'save': True}, headers=HEAD).status_code == 404 and server.saved() == 0
    (tmp_path / 'b').mkdir()
    conversation(tmp_path / 'b', [[DATA], [END]], inside=gone)
