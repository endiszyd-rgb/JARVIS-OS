"""Etap 3: the owner calls JARVIS (Twilio webhook + Media Stream ⇄ Gemini Live); other callers are forwarded."""
import asyncio
import audioop
import base64
import json
import re
import sqlite3
import time
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient
from twilio.request_validator import RequestValidator

from jarvis import live_voice, phone
from jarvis.main import create_app

KEY = 'phone-calls-owner-key-32-characters-x'
OWNER = {'X-Jarvis-Key': KEY}
GOOGLE_KEY = 'AIza' + 'T' * 35
ACCOUNT = 'AC' + 'a' * 32
TOKEN = '0123456789abcdef0123456789abcdef'
PUBLIC = 'https://warsztat.tail1234.ts.net'
ME = '+48600100200'
CALL = 'CA' + 'b' * 32


class Line(live_voice.LiveProvider):
    """Gemini stand-in for a phone call: greets, then runs scripted tools after hearing ~1 s of audio."""
    name = 'line'
    instances = []
    script = []

    def __init__(self):
        self.audio = b''
        self.texts = []
        self.responses = []
        self.remaining = list(type(self).script)
        self.queue = None
        Line.instances.append(self)

    async def connect(self, config, system):
        self.system = system
        self.queue = asyncio.Queue()

    async def send_text(self, text):
        self.texts.append(text)
        await self.queue.put(('jarvis_text', 'Cześć, tu JARVIS.'))
        await self.queue.put(('audio', b'\x10\x00' * 2400))  # 100 ms at 24 kHz
        await self.queue.put(('turn_complete',))

    async def send_audio(self, pcm16):
        self.audio += pcm16
        if len(self.audio) >= 32000 and self.remaining:
            name, args = self.remaining.pop(0)
            await self.queue.put(('user_text', 'polecenie'))
            await self.queue.put(('tool_call', 'id-' + name, name, args))
            if not self.remaining:
                self.audio = b''

    async def send_tool_response(self, responses):
        self.responses.append((responses[0]['name'], responses[0]['response']))
        await self.queue.put(('interrupted',))
        await self.queue.put(('jarvis_text', 'Gotowe.'))
        await self.queue.put(('turn_complete',))

    async def events(self):
        while True:
            event = await self.queue.get()
            if event is None:
                return
            yield event

    async def close(self):
        if self.queue is not None:
            await self.queue.put(None)


@pytest.fixture
def client(tmp_path):
    Line.instances, Line.script = [], []
    app = create_app(tmp_path / 'phone.db', KEY)
    app.state.phone_provider_factory = lambda config: Line()
    with TestClient(app, base_url='http://127.0.0.1:17321') as c:
        c.app_ref, c.path = app, tmp_path / 'phone.db'
        yield c


def set_phone(c, **changes):
    revision = c.get('/api/v1/config/phone', headers=OWNER).json()['revision']
    return c.put('/api/v1/config/phone', headers=OWNER, json={'revision': revision, 'config': {
        'enabled': True, 'account_sid': ACCOUNT, 'auth_token': TOKEN, 'public_url': PUBLIC, 'owner_numbers': [ME], **changes}})


def enable_live(c):
    revision = c.get('/api/v1/config/live-voice', headers=OWNER).json()['revision']
    assert c.put('/api/v1/config/live-voice', headers=OWNER, json={'revision': revision, 'config': {'enabled': True, 'api_key': GOOGLE_KEY}}).status_code == 200


def twilio(c, path, caller=ME, sign=True, **extra):
    params = {'AccountSid': ACCOUNT, 'CallSid': CALL, 'From': caller, 'To': '+48500600700', 'CallStatus': 'ringing', **extra}
    signature = RequestValidator(TOKEN).compute_signature(PUBLIC + path, params) if sign else 'bad'
    return c.post(path, content=urlencode(params), headers={'Content-Type': 'application/x-www-form-urlencoded', 'X-Twilio-Signature': signature,
                                                            'X-Forwarded-For': '54.172.60.1', 'Host': 'warsztat.tail1234.ts.net'})


def stream_token(xml):
    match = re.search(r'<Parameter name="token" value="([^"]+)"/>', xml)
    return match.group(1) if match else None


def test_phone_settings_are_masked_validated_and_complete_before_enabling(client):
    refused = set_phone(client, account_sid='', auth_token='')
    assert refused.status_code == 422 and 'Account SID' in refused.json()['detail']
    assert set_phone(client, public_url='http://warsztat.example.com').status_code == 422
    assert set_phone(client, forward_to=ME).status_code == 422  # would call itself
    saved = set_phone(client, pin='2468', forward_to='+48 501 234 567')
    assert saved.status_code == 200, saved.text
    data = saved.json()
    assert data['config']['auth_token'] == phone.SECRET_MASK and data['config']['pin'] == phone.SECRET_MASK and TOKEN not in saved.text
    assert data['config']['forward_to'] == '+48501234567' and data['webhook'] == PUBLIC + '/webhooks/twilio/call' and data['missing'] == []
    assert set_phone(client, auth_token=phone.SECRET_MASK, pin=phone.SECRET_MASK, forward_to='').status_code == 200
    with sqlite3.connect(client.path) as db:
        stored = json.loads(db.execute("SELECT value FROM device_config WHERE id='phone'").fetchone()[0])
    assert stored['auth_token'] == TOKEN and stored['pin'] == '2468'
    assert client.get('/api/v1/config/phone').status_code == 401


def test_owner_call_is_connected_and_other_callers_are_forwarded(client):
    enable_live(client)
    set_phone(client, forward_to='+48501234567')
    answer = twilio(client, phone.CALL_PATH)
    assert answer.status_code == 200 and answer.headers['content-type'].startswith('application/xml')
    assert '<Connect><Stream url="wss://warsztat.tail1234.ts.net/webhooks/twilio/call/stream">' in answer.text and stream_token(answer.text)
    other = twilio(client, phone.CALL_PATH, caller='+48777888999')
    assert other.text.endswith('<Dial timeout="25">+48501234567</Dial></Response>') and 'Stream' not in other.text
    set_phone(client, forward_to='')
    assert '<Say language="pl-PL">Dzień dobry, tu warsztat.' in twilio(client, phone.CALL_PATH, caller='+48777888999').text
    assert twilio(client, phone.CALL_PATH, sign=False).status_code == 403
    assert twilio(client, phone.CALL_PATH, AccountSid='AC' + 'c' * 32).status_code == 403
    with sqlite3.connect(client.path) as db:
        logged = db.execute("SELECT detail FROM audit WHERE event='phone.other_caller'").fetchall()
    assert logged and '777888999' not in logged[0][0] and '+48…999' in logged[0][0]


def test_jarvis_unavailable_and_disabled(client):
    set_phone(client, forward_to='+48501234567')
    busy = twilio(client, phone.CALL_PATH)  # live conversation not configured
    assert 'JARVIS nie ma włączonej rozmowy na żywo.' in busy.text and '<Dial timeout="25">+48501234567</Dial>' in busy.text
    set_phone(client, enabled=False)
    assert twilio(client, phone.CALL_PATH).status_code == 503


def test_pin_is_asked_checked_and_limited(client):
    enable_live(client)
    set_phone(client, pin='2468')
    first = twilio(client, phone.CALL_PATH)
    assert '<Gather input="dtmf" finishOnKey="#" timeout="8" numDigits="4" action="https://warsztat.tail1234.ts.net/webhooks/twilio/call/pin"' in first.text
    assert 'Stream' not in first.text
    wrong = twilio(client, phone.PIN_PATH, Digits='1111')
    assert 'Zły PIN' in wrong.text
    good = twilio(client, phone.PIN_PATH, Digits='2468')
    assert stream_token(good.text)
    twilio(client, phone.PIN_PATH, Digits='0000')
    assert 'Zbyt wiele prób' in twilio(client, phone.PIN_PATH, Digits='0000').text
    assert 'Stream' not in twilio(client, phone.PIN_PATH, caller='+48777888999', Digits='2468').text


def frame(seconds=0.02):
    pcm8 = b'\x00\x10' * int(8000 * seconds)
    return base64.b64encode(audioop.lin2ulaw(pcm8, 2)).decode()


def start_stream(c, token, call=CALL):
    ws = c.websocket_connect(phone.STREAM_PATH).__enter__()
    ws.send_json({'event': 'connected', 'protocol': 'Call', 'version': '1.0.0'})
    ws.send_json({'event': 'start', 'sequenceNumber': '1', 'start': {'streamSid': 'MZ' + 'd' * 32, 'callSid': call, 'accountSid': ACCOUNT,
                                                                      'customParameters': {'token': token, 'caller': ME}}})
    return ws


def test_call_streams_audio_both_ways_runs_tools_and_saves_the_call(client):
    enable_live(client)
    set_phone(client)
    Line.script = [('brama', {'akcja': 'uruchom'}), ('dodaj_zadanie', {'tresc': 'Kupić płyn do spryskiwaczy'})]
    token = stream_token(twilio(client, phone.CALL_PATH).text)
    ws = start_stream(client, token)
    greeting = ws.receive_json()
    assert greeting['event'] == 'media' and greeting['streamSid'] == 'MZ' + 'd' * 32
    assert len(base64.b64decode(greeting['media']['payload'])) == 800  # 100 ms of 24 kHz → 800 μ-law bytes at 8 kHz
    line = Line.instances[0]
    assert 'rozmawiasz z właścicielem przez telefon' in line.system and line.texts[0].startswith('(Właściciel dzwoni')
    for _ in range(110):  # 2.2 s of caller audio in 20 ms Twilio frames
        ws.send_json({'event': 'media', 'media': {'payload': frame()}})
    seen = []
    while len(line.responses) < 2 or not any(m.get('event') == 'clear' for m in seen[-2:]):
        seen.append(ws.receive_json())
    assert {'event': 'clear', 'streamSid': 'MZ' + 'd' * 32} in seen  # caller interrupted JARVIS → Twilio drops queued audio
    assert line.responses[0] == ('brama', {'blad': 'Brama przez telefon działa tylko z ustawionym PIN-em (Ustawienia → Telefon).'})
    assert line.responses[1] == ('dodaj_zadanie', {'dodano': 'Kupić płyn do spryskiwaczy'})
    assert len(line.audio) == 0 or len(line.audio) % 3200 == 0  # 16 kHz, in 100 ms batches
    ws.send_json({'event': 'stop', 'stop': {'callSid': CALL}})
    with pytest.raises(Exception):  # JARVIS saves the call and closes the stream
        for _ in range(100):
            ws.receive_json()
    ws.__exit__(None, None, None)
    for _ in range(100):
        calls = client.get('/api/v1/voice/calls', headers=OWNER).json()
        if calls['total']:
            break
        time.sleep(0.05)
    record = calls['calls'][0]
    assert record['channel'] == 'telefon' and record['caller'] == 'właściciel +48…200'
    assert [t['text'] for t in client.get('/api/v1/tasks', headers=OWNER).json()['tasks']] == ['Kupić płyn do spryskiwaczy']


def test_gate_works_on_the_phone_only_with_a_pin(client):
    enable_live(client)
    set_phone(client, pin='2468')
    client.put('/api/v1/devices/gate/config', headers=OWNER, json={'revision': client.get('/api/v1/devices/gate/config', headers=OWNER).json()['revision'],
               'config': {'driver': 'simulator', 'pulse': True, 'require_confirmation': False, 'cooldown_seconds': 0}})
    Line.script = [('brama', {'akcja': 'uruchom'})]
    twilio(client, phone.CALL_PATH)
    token = stream_token(twilio(client, phone.PIN_PATH, Digits='2468').text)
    ws = start_stream(client, token)
    ws.receive_json()
    for _ in range(110):
        ws.send_json({'event': 'media', 'media': {'payload': frame()}})
    while not Line.instances[0].responses:
        ws.receive_json()
    assert Line.instances[0].responses[0][1]['wykonano']
    ws.send_json({'event': 'stop'})
    ws.__exit__(None, None, None)


def test_stream_needs_a_fresh_token_for_the_same_call(client):
    enable_live(client)
    set_phone(client)
    token = stream_token(twilio(client, phone.CALL_PATH).text)
    with client.websocket_connect(phone.STREAM_PATH) as ws:  # token for another call
        ws.send_json({'event': 'start', 'start': {'streamSid': 'MZ1', 'callSid': 'CA' + 'e' * 32, 'customParameters': {'token': token}}})
        with pytest.raises(Exception):
            ws.receive_json()
    with client.websocket_connect(phone.STREAM_PATH) as ws:  # the token is already used
        ws.send_json({'event': 'start', 'start': {'streamSid': 'MZ1', 'callSid': CALL, 'customParameters': {'token': token}}})
        with pytest.raises(Exception):
            ws.receive_json()
    assert Line.instances == []
    with sqlite3.connect(client.path) as db:
        assert db.execute("SELECT COUNT(*) FROM audit WHERE event='phone.stream_refused'").fetchone()[0] == 2


def test_goodbye_hangs_up_the_line(client):
    enable_live(client)
    set_phone(client)
    Line.script = [('koniec_rozmowy', {})]
    ws = start_stream(client, stream_token(twilio(client, phone.CALL_PATH).text))
    ws.receive_json()
    for _ in range(110):
        ws.send_json({'event': 'media', 'media': {'payload': frame()}})
    closed = False
    for _ in range(200):
        try:
            ws.receive_json()
        except Exception:
            closed = True
            break
    ws.__exit__(None, None, None)
    assert closed and Line.instances[0].responses == [('koniec_rozmowy', {'koniec': True})]


def test_line_audio_conversion_sizes():
    line = phone.LineAudio()
    sizes = [len(line.from_line(frame())) for _ in range(20)]
    assert set(sizes) <= {0, 3200} and sum(sizes) >= 3 * 3200  # 20 ms Twilio frames → 100 ms batches at 16 kHz
    assert len(base64.b64decode(line.to_line(b'\x00\x00' * 2400))) in (799, 800)
    assert line.from_line('not base64!!') == b''
