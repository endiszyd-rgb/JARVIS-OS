"""Standby with the local wake word „Jarvis” (option A), continuous mode (B), silent actions and learned rules."""
import asyncio
import json
import os
import sqlite3
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from jarvis import live_voice, wake
from jarvis.main import create_app

KEY = 'wake-standby-owner-key-32-characters-x'
OWNER = {'X-Jarvis-Key': KEY}
GOOGLE_KEY = 'AIza' + 'W' * 35


# ------------------------------------------------------------------ the wake word itself

@pytest.mark.parametrize('text', ['Jarvis, otwórz bramę.', 'Hej, Jarvis', 'Jarvis otwór brama', 'Żarwis jaki mam plan?', 'Te i arwis, co mam do zrobienia?',
                                  'No dobra, ja arwis, która godzina.', 'jarwisk która godzina?', 'Jalwis', 'Dżarwis', 'JARVIS!'])
def test_wake_word_variants_written_by_whisper(text):
    assert wake.is_wake(text)


@pytest.mark.parametrize('text', ['Jarek, podaj mi klucz dziesiątkę.', 'Jak tam serwis, wszystko gotowe?', 'Zawiasy w drzwiach trzeba nasmarować.',
                                  'Ja rozław wihie mi stułem za op', 'Jarzyny i warzywa są w lodówce.', 'Darek, przestaw auto.',
                                  'Byliśmy wczoraj na jarmarku.', 'W serwisie mówili, że to czujnik.', 'Radio Zet, wiadomości.', ''])
def test_ordinary_workshop_speech_does_not_wake(text):
    assert not wake.is_wake(text)


def test_pcm_round_trip_and_missing_models_are_reported(tmp_path):
    pcm = b''.join(int(v).to_bytes(2, 'little', signed=True) for v in (0, 1000, -1000, 32767, -32768))
    floats = wake.pcm16_to_floats(pcm)
    assert floats[1] == pytest.approx(1000 / 32768) and floats[4] == -1.0
    back = wake.floats_to_pcm16(floats)
    assert abs(int.from_bytes(back[2:4], 'little', signed=True) - 1000) <= 1 and len(back) == len(pcm)
    state = wake.status(tmp_path)
    assert state['available'] is False and 'tools\\wake' in state['reason']


@pytest.mark.skipif(not os.environ.get('JARVIS_WAKE_MODELS') or not os.environ.get('JARVIS_WAKE_TEST_WAVS'),
                    reason='needs the real wake models and recorded phrases (pos_*.wav / neg_*.wav, 16 kHz PCM16)')
def test_real_models_detect_jarvis_in_polish_phrases_without_false_alarms():
    listener = wake.Listener(wake.Engine(os.environ['JARVIS_WAKE_MODELS']))
    found = {'pos': [0, 0], 'neg': [0, 0]}
    for path in sorted(Path(os.environ['JARVIS_WAKE_TEST_WAVS']).glob('*.wav')):
        with wave.open(str(path)) as file:
            pcm = file.readframes(file.getnframes()) + b'\0\0' * 16000
        hit = False
        for offset in range(0, len(pcm), 3200):  # 100 ms frames, like the browser sends
            for segment in listener.feed(pcm[offset:offset + 3200]):
                hit = hit or wake.is_wake(listener.transcribe(segment))
        kind = 'pos' if path.name.startswith('pos') else 'neg'
        found[kind][0] += hit
        found[kind][1] += 1
    assert found['pos'][0] >= 0.85 * found['pos'][1] and found['neg'][0] == 0, found


# ------------------------------------------------------------------ fakes

PHRASES = {1: 'Jarvis, otwórz bramę.', 2: 'Jarek, podaj mi klucz dziesiątkę.', 3: 'No dobra, Dżarwis, która godzina?'}


def frame(phrase_id):
    """A 100 ms frame whose first sample tells the fake listener which phrase it is."""
    return phrase_id.to_bytes(2, 'little') + b'\x00\x00' * 1599


class FakeListener:
    """Ends a phrase on every frame with a non-zero first sample; transcribes it from PHRASES."""
    instances = []

    def __init__(self):
        self.resets = 0
        FakeListener.instances.append(self)

    def feed(self, pcm):
        first = int.from_bytes(pcm[:2], 'little')
        return [wake.pcm16_to_floats(pcm)] if first in PHRASES else []

    def transcribe(self, samples):
        return PHRASES[round(samples[0] * 32768)]

    def reset(self):
        self.resets += 1


class Scripted(live_voice.LiveProvider):
    """Gemini stand-in: answers after it heard audio or text, runs scripted tool calls one by one."""
    name = 'scripted'
    instances = []
    script = []

    def __init__(self):
        self.queue = None
        self.audio = b''
        self.texts = []
        self.responses = []
        self.remaining = list(type(self).script)
        self.answered = False
        Scripted.instances.append(self)

    async def connect(self, config, system):
        self.system = system
        self.queue = asyncio.Queue()

    async def send_text(self, text):
        self.texts.append(text)
        if text == live_voice.GREETING:
            await self.queue.put(('jarvis_text', 'Dobry wieczór.'))
            await self.queue.put(('turn_complete',))
        else:
            await self.reply()

    async def send_audio(self, pcm16):
        self.audio += pcm16
        if not self.answered:
            await self.reply()

    async def reply(self):
        self.answered = True
        await self.queue.put(('user_text', 'polecenie'))
        await self.next()

    async def next(self):
        if not self.remaining:
            await self.queue.put(('jarvis_text', 'Słucham?'))
            await self.queue.put(('audio', b'\x01\x00' * 10))
            await self.queue.put(('turn_complete',))
            return
        name, args = self.remaining.pop(0)
        await self.queue.put(('tool_call', 'id-' + name, name, args))

    async def send_tool_response(self, responses):
        self.responses.append((responses[0]['name'], responses[0]['response']))
        await self.queue.put(('jarvis_text', 'Wykonane: ' + responses[0]['name']))
        await self.queue.put(('audio', b'\x02\x00' * 10))
        await self.queue.put(('turn_complete',))
        if self.remaining:
            await self.next()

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
    Scripted.instances, Scripted.script, FakeListener.instances = [], [], []
    app = create_app(tmp_path / 'wake.db', KEY)
    app.state.live_provider_factory = lambda config: Scripted()
    app.state.wake_listener_factory = FakeListener
    app.state.live_time_scale = 0.02  # 40 s of silence → 0.8 s
    with TestClient(app, base_url='http://127.0.0.1:17321') as c:
        c.app_ref = app
        c.path = tmp_path / 'wake.db'
        yield c


def enable(c, **changes):
    revision = c.get('/api/v1/config/live-voice', headers=OWNER).json()['revision']
    response = c.put('/api/v1/config/live-voice', headers=OWNER, json={'revision': revision, 'config': {'enabled': True, 'api_key': GOOGLE_KEY, **changes}})
    assert response.status_code == 200, response.text
    return response.json()['config']


def until(ws, predicate, limit=300):
    seen = []
    for _ in range(limit):
        message = ws.receive()
        if message.get('bytes') is not None:
            seen.append(('audio', message['bytes']))
            continue
        if message.get('text') is None:
            raise AssertionError('socket closed: %r' % (seen,))
        data = json.loads(message['text'])
        seen.append(('event', data))
        if predicate(data):
            return seen
    raise AssertionError(seen)


def events(seen):
    return [data for kind, data in seen if kind == 'event']


# ------------------------------------------------------------------ option A: standby

def test_standby_ignores_other_speech_wakes_on_jarvis_and_returns_after_silence(client):
    config = enable(client, listen_mode='wake')
    assert config['listen_mode'] == 'wake' and config['follow_up_seconds'] == 40
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY, 'mode': 'standby'})
        assert ws.receive_json() == {'type': 'standby', 'follow_up_seconds': 40}
        ws.send_bytes(frame(2))          # „Jarek, podaj mi klucz” — nobody is woken, nothing goes to Gemini
        ws.send_bytes(b'\x00\x00' * 1600)
        ws.send_bytes(frame(1))          # „Jarvis, otwórz bramę”
        woke = ws.receive_json()
        assert woke == {'type': 'wake', 'how': 'voice', 'heard': 'Jarvis, otwórz bramę.'}
        ready = ws.receive_json()
        assert ready['type'] == 'ready' and ready['mode'] == 'standby' and len(Scripted.instances) == 1
        talk = until(ws, lambda m: m['type'] == 'turn_complete')
        provider = Scripted.instances[0]
        assert provider.audio.startswith(wake.floats_to_pcm16(wake.pcm16_to_floats(frame(1))))  # the wake phrase itself reached Gemini
        assert live_voice.GREETING not in provider.texts and 'nie witaj się' in provider.system
        assert {'type': 'transcript', 'role': 'jarvis', 'text': 'Słucham?'} in events(talk)
        rest = until(ws, lambda m: m['type'] == 'standby')  # ~0.8 s without JARVIS speaking → back to standby
        ended = [m for m in events(rest) if m['type'] == 'ended'][0]
        assert ended['reason'] == 'idle' and ended['call_id']
        assert FakeListener.instances[0].resets == 1

        ws.send_json({'type': 'wake'})   # orb clicked in standby
        assert ws.receive_json() == {'type': 'wake', 'how': 'manual', 'heard': ''}
        until(ws, lambda m: m['type'] == 'turn_complete')
        assert Scripted.instances[1].texts == ['(Właściciel wywołał Cię przyciskiem. Odpowiedz jednym słowem: „Słucham?”)']
        ws.send_json({'type': 'hangup'})  # the owner ends this conversation; JARVIS keeps waiting for „Jarvis”
        assert [m['reason'] for m in events(until(ws, lambda m: m['type'] == 'standby')) if m['type'] == 'ended'] == ['idle']
        ws.send_json({'type': 'wake'})
        until(ws, lambda m: m['type'] == 'turn_complete')
        ws.send_json({'type': 'stop'})
        final = until(ws, lambda m: m['type'] == 'ended')
        assert events(final)[-1]['reason'] == 'stop'
    calls = client.get('/api/v1/voice/calls', headers=OWNER).json()
    assert calls['total'] == 3
    with sqlite3.connect(client.path) as db:
        logged = [row[0] for row in db.execute("SELECT event FROM audit WHERE event LIKE 'voice.%' ORDER BY id")]
    assert logged.count('voice.woken') == 3 and 'voice.standby_started' in logged and 'voice.standby_ended' in logged


def test_saying_goodbye_returns_to_standby_and_typing_wakes_too(client):
    enable(client, listen_mode='wake')
    Scripted.script = [('koniec_rozmowy', {})]
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY, 'mode': 'standby'})
        ws.receive_json()
        ws.send_json({'type': 'text', 'text': 'Dzięki, to wszystko'})
        assert ws.receive_json() == {'type': 'wake', 'how': 'text', 'heard': 'Dzięki, to wszystko'}
        seen = until(ws, lambda m: m['type'] == 'standby')
        assert [m['reason'] for m in events(seen) if m['type'] == 'ended'] == ['idle']
        assert Scripted.instances[0].responses == [('koniec_rozmowy', {'koniec': True})]
        ws.send_json({'type': 'stop'})


def test_standby_without_models_says_why(client):
    enable(client, listen_mode='wake')
    client.app_ref.state.wake_listener_factory = None
    os.environ.pop('JARVIS_WAKE_MODELS', None)
    assert client.get('/api/v1/config/live-voice', headers=OWNER).json()['wake']['available'] is False
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY, 'mode': 'standby'})
        error = ws.receive_json()
    assert error['type'] == 'error' and error['code'] == 'wake_unavailable' and 'instalator' in error['message']


# ------------------------------------------------------------------ option B and the cost guard

def test_continuous_mode_keeps_talking_in_new_records_and_respects_the_daily_limit(client):
    enable(client, listen_mode='continuous', max_minutes=1, daily_minutes=1)
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY, 'mode': 'continuous'})
        first = until(ws, lambda m: m['type'] == 'ended')   # 1 min × 0.02 → renewed after ~1.2 s
        assert events(first)[0]['mode'] == 'continuous' and events(first)[-1]['reason'] == 'renew'
        second = until(ws, lambda m: m['type'] == 'ready')
        assert second and live_voice.GREETING not in Scripted.instances[1].texts
        ws.send_json({'type': 'stop'})
        until(ws, lambda m: m['type'] == 'ended')
    with sqlite3.connect(client.path) as db:  # pretend a whole minute was used today
        db.execute('UPDATE live_usage SET seconds=60')
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY})
        error = ws.receive_json()
    assert error['code'] == 'limit' and 'dzienny limit' in error['message']
    assert client.get('/api/v1/config/live-voice', headers=OWNER).json()['used_today_minutes'] == 1.0


# ------------------------------------------------------------------ silent actions and learned rules

def test_owner_teaches_silent_gate_and_rules_by_voice(client):
    enable(client)
    client.put('/api/v1/devices/gate/config', headers=OWNER, json={'revision': client.get('/api/v1/devices/gate/config', headers=OWNER).json()['revision'],
               'config': {'driver': 'simulator', 'pulse': True, 'require_confirmation': False, 'cooldown_seconds': 0}})
    Scripted.script = [('tryb_cichy', {'czynnosc': 'brama', 'cicho': True}),
                       ('naucz_sie', {'zasada': 'Gdy mówię „brama”, po prostu ją uruchom.'}),
                       ('naucz_sie', {'zasada': 'gdy mówię „brama”, po prostu ją uruchom'}),
                       ('brama', {'akcja': 'uruchom'})]
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY})
        ws.receive_json()
        until(ws, lambda m: m['type'] == 'turn_complete')  # greeting
        ws.send_bytes(b'\x00\x00' * 1600)
        seen = until(ws, lambda m: m['type'] == 'tool' and m['name'] == 'brama' and m['status'] != 'running')
        after = until(ws, lambda m: m['type'] == 'turn_complete')
        ws.send_json({'type': 'stop'})
    provider = Scripted.instances[0]
    answers = dict((name, response) for name, response in provider.responses)
    assert answers['tryb_cichy'] == {'czynnosc': 'brama', 'cicho': True, 'czynnosci_ciche': ['brama']}
    assert [r for n, r in provider.responses if n == 'naucz_sie'] == [{'zapisano': 'Gdy mówię „brama”, po prostu ją uruchom.'},
                                                                     {'juz_znam': 'Gdy mówię „brama”, po prostu ją uruchom.'}]
    gate = answers['brama']
    assert gate['wykonano'] and gate['scheduling'] == 'SILENT' and 'po cichu' in gate['cicho']
    done = [m for m in events(seen) if m['type'] == 'tool' and m['name'] == 'brama'][-1]
    assert done['status'] == 'ok' and done['silent'] is True
    # what JARVIS said after the silent gate never reached the owner; the turn still completed
    assert ('audio', b'\x02\x00' * 10) not in after and {'type': 'transcript', 'role': 'jarvis', 'text': 'Wykonane: brama'} not in events(after)
    assert ('event', {'type': 'transcript', 'role': 'jarvis', 'text': 'Wykonane: tryb_cichy'}) in seen  # other answers are spoken

    rules = client.get('/api/v1/voice/rules', headers=OWNER).json()
    assert [r['text'] for r in rules['rules']] == ['Gdy mówię „brama”, po prostu ją uruchom.'] and rules['silent'] == ['brama']
    Scripted.script = [('zapomnij_zasade', {'opis': 'brama uruchom'}), ('tryb_cichy', {'czynnosc': 'brama', 'cicho': False}),
                       ('tryb_cichy', {'czynnosc': 'plan_dnia', 'cicho': True})]
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY})
        ws.receive_json()
        until(ws, lambda m: m['type'] == 'turn_complete')
        second = Scripted.instances[1]
        assert 'Zasady, których nauczył Cię właściciel' in second.system and 'po prostu ją uruchom' in second.system
        assert 'Czynności wykonywane po cichu (bez odpowiedzi głosem, chyba że wystąpi błąd albo trzeba potwierdzenia): brama.' in second.system
        ws.send_bytes(b'\x00\x00' * 1600)
        until(ws, lambda m: m['type'] == 'tool' and m['name'] == 'tryb_cichy' and m['status'] == 'error')
        ws.send_json({'type': 'stop'})
    assert second.responses[0] == ('zapomnij_zasade', {'usunieto': 'Gdy mówię „brama”, po prostu ją uruchom.'})
    assert second.responses[2][1]['blad'].startswith('Nieprawidłowa wartość: czynnosc')
    assert client.get('/api/v1/voice/rules', headers=OWNER).json() == {'rules': [], 'silent': [], 'silentable': list(live_voice.SILENTABLE)}


def test_gate_confirmation_is_never_silenced(client):
    enable(client)
    client.put('/api/v1/devices/gate/config', headers=OWNER, json={'revision': client.get('/api/v1/devices/gate/config', headers=OWNER).json()['revision'],
               'config': {'driver': 'simulator', 'pulse': True, 'require_confirmation': True, 'cooldown_seconds': 0}})
    client.put('/api/v1/voice/silent', headers=OWNER, json={'tools': ['brama']})
    Scripted.script = [('brama', {'akcja': 'uruchom'})]
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY})
        ws.receive_json()
        until(ws, lambda m: m['type'] == 'turn_complete')
        ws.send_bytes(b'\x00\x00' * 1600)
        seen = until(ws, lambda m: m['type'] == 'transcript' and m['text'] == 'Wykonane: brama')
        ws.send_json({'type': 'stop'})
    gate = Scripted.instances[0].responses[0][1]
    assert 'wymaga_potwierdzenia' in gate and 'scheduling' not in gate
    assert [m['silent'] for m in events(seen) if m['type'] == 'tool' and m['status'] != 'running'] == [False]


def test_rules_api_is_owner_only_and_validated(client):
    assert client.get('/api/v1/voice/rules').status_code == 401
    created = client.post('/api/v1/voice/rules', headers=OWNER, json={'text': 'Mów do mnie po imieniu: Endi.'})
    assert created.status_code == 201 and created.json()['created'] is True
    assert client.post('/api/v1/voice/rules', headers=OWNER, json={'text': 'mów do mnie po imieniu: endi'}).json()['created'] is False
    assert client.post('/api/v1/voice/rules', headers=OWNER, json={'text': 'x'}).status_code == 422
    assert client.put('/api/v1/voice/silent', headers=OWNER, json={'tools': ['plan_dnia']}).status_code == 422
    assert client.put('/api/v1/voice/silent', headers=OWNER, json={'tools': ['brama', 'zapamietaj']}).json() == {'silent': ['brama', 'zapamietaj']}
    rule_id = created.json()['rule']['id']
    assert client.delete('/api/v1/voice/rules/' + rule_id, headers=OWNER).status_code == 200
    assert client.delete('/api/v1/voice/rules/' + rule_id, headers=OWNER).status_code == 404
    with pytest.raises(Exception):
        enable(client, follow_up_seconds=5)


def test_schema_17_migration_keeps_calls_and_adds_rules_with_a_backup(tmp_path):
    path = tmp_path / 'old.db'
    with TestClient(create_app(path, KEY)):
        pass
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO owner_tasks VALUES('t1','Zamówić olej','','open','panel',NULL,1,1)")
        db.execute('DROP TABLE live_rules')
        db.execute('DROP TABLE live_usage')
        db.execute('PRAGMA user_version=16')
    with TestClient(create_app(path, KEY)) as c:
        assert c.get('/api/v1/voice/rules', headers=OWNER).json()['rules'] == []
        assert [t['text'] for t in c.get('/api/v1/tasks', headers=OWNER).json()['tasks']] == ['Zamówić olej']
        assert c.get('/api/v1/config/live-voice', headers=OWNER).json()['config']['listen_mode'] == 'button'
    with sqlite3.connect(path) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 19
    backups = list((tmp_path / 'backups').glob('before-schema19-*.sqlite3'))
    assert len(backups) == 1


def test_reported_version_matches_the_installer_and_the_panel(client):
    root = Path(__file__).resolve().parents[1]
    package = json.loads((root / 'frontend' / 'package.json').read_text(encoding='utf-8'))['version']
    installer = next(line.split('=', 1)[1] for line in (root / 'packaging' / 'windows' / 'jarvis.iss').read_text(encoding='utf-8').splitlines()
                     if line.startswith('AppVersion='))
    assert client.get('/health').json()['version'] == package == installer
