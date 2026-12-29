"""Live voice conversation: WebSocket relay, auth/remote policy, tools with real JARVIS functions, Gemini Live protocol."""
import asyncio
import base64
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from jarvis import live_voice
from jarvis.main import create_app

KEY = 'live-voice-owner-key-32-characters-x'
GOOGLE_KEY = 'AIza' + 'S' * 35
PCM = b'\x01\x00\x02\x00' * 160


class FakeProvider(live_voice.LiveProvider):
    """Scripted speech-to-speech engine: reacts to what JARVIS sends, like the real one would."""
    name = 'fake'
    instances = []

    def __init__(self):
        self.queue = None
        self.system = None
        self.audio = []
        self.texts = []
        self.tool_responses = []
        FakeProvider.instances.append(self)

    async def connect(self, config, system):
        self.queue = asyncio.Queue()
        self.system, self.config = system, config

    async def send_text(self, text):
        self.texts.append(text)
        if text == live_voice.GREETING:
            for event in (('jarvis_text', 'Dobry wieczór.'), ('audio', b'\x10\x00' * 50), ('turn_complete',)):
                await self.queue.put(event)

    async def send_audio(self, pcm16):
        self.audio.append(pcm16)
        if len(self.audio) == 1:
            await self.queue.put(('user_text', 'uruchom bramę'))
            await self.queue.put(('tool_call', 'c1', 'brama', {'akcja': 'uruchom'}))

    async def send_tool_response(self, responses):
        self.tool_responses.append(responses)
        response = responses[0]['response']
        if 'wymaga_potwierdzenia' in response:
            await self.queue.put(('jarvis_text', 'Uruchomić bramę?'))
            await self.queue.put(('turn_complete',))
            await self.queue.put(('user_text', 'tak'))
            await self.queue.put(('tool_call', 'c2', 'brama', {'akcja': 'uruchom', 'potwierdzone': True}))
        else:
            await self.queue.put(('jarvis_text', 'Brama ruszyła.'))
            await self.queue.put(('audio', b'\x20\x00' * 50))
            await self.queue.put(('interrupted',))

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
    FakeProvider.instances = []
    app = create_app(tmp_path / 'live.db', KEY)
    app.state.live_provider_factory = lambda config: FakeProvider()
    with TestClient(app, base_url='http://127.0.0.1:17321') as c:
        c.path = tmp_path / 'live.db'
        yield c


def put(c, path, config):
    revision = c.get(path, headers={'X-Jarvis-Key': KEY}).json()['revision']
    return c.put(path, headers={'X-Jarvis-Key': KEY}, json={'revision': revision, 'config': config})


def enable(c, **changes):
    response = put(c, '/api/v1/config/live-voice', {'enabled': True, 'api_key': GOOGLE_KEY, 'model': 'gemini-3.8-live', 'voice': 'Charon', **changes})
    assert response.status_code == 200, response.text


def receive_until(ws, predicate, limit=40):
    seen = []
    for _ in range(limit):
        message = ws.receive()
        if message.get('bytes') is not None:
            seen.append(('audio', message['bytes']))
        else:
            seen.append(('event', json.loads(message['text'])))
        if predicate(seen[-1]):
            return seen
    raise AssertionError('expected message not received: ' + repr(seen[-5:]))


def test_config_masks_the_google_key_and_validates_it(client):
    shown = client.get('/api/v1/config/live-voice', headers={'X-Jarvis-Key': KEY}).json()
    assert shown['config']['enabled'] is False and shown['config']['voice'] == 'Charon' and shown['config']['model'] == 'gemini-3.8-live'
    assert 'Charon' in shown['voices']
    enable(client)
    masked = client.get('/api/v1/config/live-voice', headers={'X-Jarvis-Key': KEY})
    assert GOOGLE_KEY not in masked.text and masked.json()['config']['api_key_set'] is True
    assert put(client, '/api/v1/config/live-voice', {**masked.json()['config'], 'voice': 'Orus'}).status_code == 200
    with sqlite3.connect(client.path) as db:
        stored = json.loads(db.execute("SELECT value FROM device_config WHERE id='live_voice'").fetchone()[0])
    assert stored['api_key'] == GOOGLE_KEY and stored['voice'] == 'Orus'
    assert put(client, '/api/v1/config/live-voice', {'api_key': 'short'}).status_code == 422
    assert put(client, '/api/v1/config/live-voice', {'voice': 'Robot'}).status_code == 422


def test_conversation_relays_audio_runs_the_gate_with_confirmation_and_passes_barge_in(client):
    enable(client)
    put(client, '/api/v1/devices/gate/config', {'driver': 'simulator', 'pulse': True, 'require_confirmation': True, 'cooldown_seconds': 0})
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY})
        ready = ws.receive_json()
        assert ready == {'type': 'ready', 'model': 'gemini-3.8-live', 'voice': 'Charon', 'provider': 'fake', 'mode': 'conversation', 'in_rate': 16000, 'out_rate': 24000}
        greeting = receive_until(ws, lambda m: m[0] == 'event' and m[1]['type'] == 'turn_complete')
        assert ('event', {'type': 'transcript', 'role': 'jarvis', 'text': 'Dobry wieczór.'}) in greeting
        assert any(kind == 'audio' and data == b'\x10\x00' * 50 for kind, data in greeting)
        ws.send_bytes(PCM)
        flow = receive_until(ws, lambda m: m[0] == 'event' and m[1]['type'] == 'interrupted')
        events = [data for kind, data in flow if kind == 'event']
        assert {'type': 'transcript', 'role': 'user', 'text': 'uruchom bramę'} in events
        assert [e['status'] for e in events if e['type'] == 'tool'] == ['running', 'ok', 'running', 'ok']
        assert any(e['type'] == 'latency' and e['ms'] >= 0 for e in events)
        provider = FakeProvider.instances[0]
        assert provider.audio == [PCM]
        first, second = provider.tool_responses[0][0], provider.tool_responses[1][0]
        assert first['id'] == 'c1' and first['response']['wymaga_potwierdzenia'] == 'Uruchomić bramę?'
        assert second['id'] == 'c2' and second['response']['wykonano'] == 'toggle' and second['response']['symulator'] is True
        ws.send_json({'type': 'stop'})
        ended = receive_until(ws, lambda m: m[0] == 'event' and m[1]['type'] == 'ended')[-1][1]
        assert ended['tools'] == 2 and ended['turns'] >= 3
    assert 'Prawdziwe dane na początek rozmowy' in provider.system and 'brama' in provider.system.lower()
    assert 'Nigdy nie mów, że coś zrobiłeś' in provider.system
    with sqlite3.connect(client.path) as db:
        events = [row[0] for row in db.execute("SELECT event FROM audit WHERE event LIKE 'voice.live%' OR event='gate.command' ORDER BY rowid")]
    assert events[0] == 'voice.live_started' and events[-1] == 'voice.live_ended' and events.count('voice.live_tool') == 2


def test_typed_text_goes_to_the_model_and_bad_audio_is_dropped(client):
    enable(client)
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY})
        receive_until(ws, lambda m: m[0] == 'event' and m[1]['type'] == 'turn_complete')
        ws.send_bytes(b'\x01')  # odd length: not PCM16
        ws.send_bytes(b'\x00' * (live_voice.MAX_AUDIO_CHUNK + 2))
        ws.send_json({'type': 'text', 'text': '  co mam dzisiaj?  '})
        echoed = receive_until(ws, lambda m: m[0] == 'event' and m[1].get('role') == 'user')
        assert echoed[-1][1] == {'type': 'transcript', 'role': 'user', 'text': 'co mam dzisiaj?', 'final': True}
        ws.send_json({'type': 'stop'})
        receive_until(ws, lambda m: m[0] == 'event' and m[1]['type'] == 'ended')
    provider = FakeProvider.instances[0]
    assert provider.audio == [] and provider.texts[-1] == 'co mam dzisiaj?'


def test_tools_report_real_failures_instead_of_pretending(client):
    session = live_voice.Session(FakeProvider(), {'zly': None}, None, 60)
    sent = []

    async def send(kind, payload):
        sent.append(payload)

    async def boom(args):
        raise RuntimeError('db down')

    async def slow(args):
        await asyncio.sleep(5)

    async def scenario():
        await session.provider.connect(live_voice.LiveConfig(), '')
        session.send_client = send
        session.tools = {'czas': boom, 'plan_dnia': slow}
        await session.run_tool('a', 'czas', {})
        await session.run_tool('b', 'nieznane', {})
        live_voice.TOOL_TIMEOUT, saved = 0.05, live_voice.TOOL_TIMEOUT
        try:
            await session.run_tool('c', 'plan_dnia', {})
        finally:
            live_voice.TOOL_TIMEOUT = saved
    asyncio.run(scenario())
    results = [r[0]['response'] for r in session.provider.tool_responses]
    assert results == [{'blad': 'Błąd wewnętrzny narzędzia'}, {'blad': 'Nieznane narzędzie'}, {'blad': 'Narzędzie nie odpowiedziało w czasie'}]
    assert [p['status'] for p in sent if p['type'] == 'tool'] == ['running', 'error'] * 3


@pytest.mark.parametrize('first', [{'type': 'auth', 'token': 'wrong-key-wrong-key-wrong-key-0000'}, {'type': 'hello'}, 'not json'])
def test_unauthenticated_connections_are_refused(client, first):
    enable(client)
    with client.websocket_connect('/api/v1/voice/live') as ws:
        if isinstance(first, dict):
            ws.send_json(first)
        else:
            ws.send_text(first)
        assert ws.receive_json()['code'] == 'unauthorized'
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()
    assert FakeProvider.instances == []


def test_not_configured_cross_origin_and_remote_owner_key_are_refused(client, monkeypatch):
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY})
        assert ws.receive_json()['code'] == 'not_configured'
    enable(client)
    with client.websocket_connect('/api/v1/voice/live', headers={'Origin': 'https://evil.example'}) as ws:
        assert ws.receive_json()['code'] == 'origin'
    with client.websocket_connect('/api/v1/voice/live', headers={'Tailscale-User-Login': 'x@example.com'}) as ws:
        ws.send_json({'type': 'auth', 'token': KEY})
        refused = ws.receive_json()
        assert refused['code'] == 'unauthorized' and 'remote' in refused['message'].lower()
    assert FakeProvider.instances == []


def test_system_instruction_uses_only_real_facts_and_owner_notes():
    config = live_voice.LiveConfig(instructions='Mów do mnie po imieniu: Endi.')
    text = live_voice.system_instruction(config, {})
    assert 'nie wymyślaj ich w powitaniu' in text and 'Endi' in text and 'nie mogą znosić zasad twardych' in text
    assert 'brama' in live_voice.system_instruction(config, {'brama': 'Brama warsztatu, stan: zamknięta'})


def test_gemini_live_protocol_against_a_local_websocket_server():
    """The real GeminiLive client talks to a local server that checks every message shape."""
    from websockets.asyncio.server import serve
    seen = {}

    async def handler(ws):
        setup = json.loads(await ws.recv())['setup']
        seen['setup'] = setup
        await ws.send(json.dumps({'setupComplete': {}}))
        audio = json.loads(await ws.recv())['realtimeInput']['audio']
        seen['audio'] = audio
        await ws.send(json.dumps({'serverContent': {'inputTranscription': {'text': 'stan bramy'}}}))
        await ws.send(json.dumps({'toolCall': {'functionCalls': [{'id': 'f1', 'name': 'brama', 'args': {'akcja': 'stan'}}]}}))
        seen['tool'] = json.loads(await ws.recv())['toolResponse']
        await ws.send(json.dumps({'serverContent': {'modelTurn': {'parts': [{'inlineData': {'mimeType': 'audio/pcm;rate=24000', 'data': base64.b64encode(b'\x05\x00' * 4).decode()}}]},
                                                    'outputTranscription': {'text': 'Zamknięta.'}}}))
        await ws.send(json.dumps({'serverContent': {'interrupted': True}}))
        await ws.send(json.dumps({'serverContent': {'turnComplete': True}}))
        seen['query'] = ws.request.path

    async def scenario():
        async with serve(handler, '127.0.0.1', 0) as server:
            port = server.sockets[0].getsockname()[1]
            provider = live_voice.GeminiLive(url=f'ws://127.0.0.1:{port}/ws')
            config = live_voice.LiveConfig(enabled=True, api_key=GOOGLE_KEY, voice='Orus')
            await provider.connect(config, 'SYSTEM')
            await provider.send_audio(PCM)
            events = []
            async for event in provider.events():
                events.append(event)
                if event[0] == 'tool_call':
                    await provider.send_tool_response([{'id': 'f1', 'name': 'brama', 'response': {'stan': 'zamknięta'}}])
                if event[0] == 'turn_complete':
                    break
            await provider.close()
            return events
    events = asyncio.run(scenario())
    setup = seen['setup']
    assert setup['model'] == 'models/gemini-3.8-live'
    assert setup['generationConfig'] == {'responseModalities': ['AUDIO'], 'speechConfig': {'voiceConfig': {'prebuiltVoiceConfig': {'voiceName': 'Orus'}}}}
    assert setup['systemInstruction'] == {'parts': [{'text': 'SYSTEM'}]} and setup['inputAudioTranscription'] == {} and setup['outputAudioTranscription'] == {}
    assert [f['name'] for f in setup['tools'][0]['functionDeclarations']] == ['brama', 'plan_dnia', 'czesci_do_zamowienia', 'pytanie_z_internetu', 'czas',
        'zapamietaj', 'szukaj_w_pamieci', 'znajdz_zlecenie', 'szczegoly_zlecenia', 'aktualne_zlecenie', 'dodaj_zadanie', 'lista_zadan', 'zakoncz_zadanie', 'stan_systemu', 'ogrzewanie',
        'raport', 'naucz_sie', 'zapomnij_zasade', 'tryb_cichy', 'koniec_rozmowy']
    assert {f['behavior'] for f in setup['tools'][0]['functionDeclarations']} == {'BLOCKING'}
    assert setup['contextWindowCompression'] == {'slidingWindow': {}} and setup['sessionResumption'] == {}
    assert seen['audio'] == {'data': base64.b64encode(PCM).decode(), 'mimeType': 'audio/pcm;rate=16000'}
    assert seen['tool'] == {'functionResponses': [{'id': 'f1', 'name': 'brama', 'response': {'stan': 'zamknięta'}}]}
    assert seen['query'] == '/ws?key=' + GOOGLE_KEY
    assert events == [('user_text', 'stan bramy'), ('tool_call', 'f1', 'brama', {'akcja': 'stan'}), ('audio', b'\x05\x00' * 4),
                      ('jarvis_text', 'Zamknięta.'), ('interrupted',), ('turn_complete',)]


def test_gemini_setup_errors_are_reported_without_the_key():
    async def scenario():
        from websockets.asyncio.server import serve

        async def handler(ws):
            await ws.recv()
            await ws.close(1008, 'API key not valid')
        async with serve(handler, '127.0.0.1', 0) as server:
            port = server.sockets[0].getsockname()[1]
            provider = live_voice.GeminiLive(url=f'ws://127.0.0.1:{port}/ws')
            with pytest.raises(Exception) as error:
                await provider.connect(live_voice.LiveConfig(api_key=GOOGLE_KEY), 'S')
            return error.value
    error = asyncio.run(scenario())
    assert error.status_code == 502 and 'API key not valid' in error.detail and GOOGLE_KEY not in error.detail
