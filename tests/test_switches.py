"""CL-304: lights, sockets and computers. A local HTTP server stands in for the devices; the protocols are the gate's."""
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from jarvis import burner, gate, live_voice, switches
from jarvis.main import create_app
from tests.test_intake_voice import END, YES, Script
from tests.test_live_voice import KEY, enable

HEAD = {'X-Jarvis-Key': KEY}


@pytest.fixture
def box():
    """Relay with paths /<name>/on|off|press|state; ``state`` can be broken or missing."""
    class Relay(BaseHTTPRequestHandler):
        states, calls, broken = {}, [], set()

        def do_GET(self):
            name, action = self.path.strip('/').split('/')[:2]
            self.calls.append((name, action))
            if (name, action) in self.broken or action in self.broken:
                self.send_error(500)
                return
            if action in ('on', 'off'):
                self.states[name] = action == 'on'
            if action == 'press':
                self.states[name] = not self.states.get(name, False)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({'ison': self.states.get(name, False)}).encode())

        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Relay)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Relay.url = f'http://127.0.0.1:{server.server_port}'
    yield Relay
    server.shutdown()
    server.server_close()


def lamp(box, name, path, kind='light', status=True, **more):
    return {'name': name, 'kind': kind, 'driver': 'http', **more,
            'http': {'on_url': f'{box.url}/{path}/on', 'off_url': f'{box.url}/{path}/off', **({'status_url': f'{box.url}/{path}/state', 'status_on_match': '"ison": true'} if status else {})}}


def pc(box, **more):
    press = f'{box.url}/pc/press'
    return {'name': 'Komputer w biurze', 'kind': 'computer', 'driver': 'http', 'http': {'on_url': press, 'off_url': press, 'status_url': f'{box.url}/pc/state', 'status_on_match': '"ison": true'}, **more}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / 's.db', KEY), base_url='http://127.0.0.1:17321') as c:
        yield c


def put(c, *devices, revision=None):
    revision = c.get('/api/v1/config/switches', headers=HEAD).json()['revision'] if revision is None else revision
    return c.put('/api/v1/config/switches', headers=HEAD, json={'revision': revision, 'config': {'devices': list(devices)}})


def ids(c):
    return {d['name']: d['id'] for d in c.get('/api/v1/devices/switches', headers=HEAD).json()['devices']}


def press(c, name, on, **more):
    return c.post('/api/v1/devices/switches/' + ids(c)[name], headers=HEAD, json={'on': on, **more})


# ------------------------------------------------------------------ names

@pytest.mark.parametrize('said, expected', [
    ('światło w biurze', ['Biuro']), ('halogen', []), ('komputer', ['Komputer w biurze']), ('biuro', ['Biuro']), ('Biurko', ['Biurko']), ('lampę na hali', ['Hala lewa', 'Hala prawa']), ('hala lewa', ['Hala lewa']),
    ('komputer w biurze', ['Komputer w biurze']), ('wyłączone', []), ('garaż', []), ('', []), ('światło', ['Biuro', 'Biurko', 'Hala lewa', 'Hala prawa'])])
def test_a_name_is_found_by_its_words(said, expected):
    http = lambda n: {'on_url': f'http://192.168.1.5/{n}/on', 'off_url': f'http://192.168.1.5/{n}/off'}  # noqa: E731
    config = switches.Config.model_validate({'devices': [{'name': n, 'kind': k, 'driver': 'http', 'http': http(n), 'enabled': n != 'Garaż'} for n, k in (
        ('Biuro', 'light'), ('Biurko', 'light'), ('Hala lewa', 'light'), ('Hala prawa', 'light'), ('Komputer w biurze', 'computer'), ('Garaż', 'light'))]})
    assert [d.name for d in switches.find(config, said)] == expected


# ------------------------------------------------------------------ settings

def test_settings_need_the_owner_and_hide_secrets(client, box):
    assert client.get('/api/v1/config/switches').status_code == 401 and client.get('/api/v1/devices/switches').status_code == 401
    device = lamp(box, 'Biuro', 'a')
    device['http'].update(username='u', password='tajne-haslo')
    saved = put(client, device)
    assert saved.status_code == 200 and 'tajne' not in saved.text
    masked = saved.json()['config']['devices'][0]
    assert masked['http']['password_set'] is True
    assert put(client, {**masked, 'name': 'Gabinet'}).json()['config']['devices'][0]['http']['password_set'] is True   # kept
    moved = {**masked, 'http': {**masked['http'], 'on_url': 'http://192.168.1.66/on'}}
    assert put(client, moved).json()['config']['devices'][0]['http']['password_set'] is False   # never sent to another address
    assert put(client, device, revision=0).status_code == 409


@pytest.mark.parametrize('change, text', [
    ({'http': {'on_url': 'http://192.168.1.5/press?a=1&b=2', 'off_url': 'http://192.168.1.5:80/press?b=2&a=1'}}, 'adres stanu'),
    ({'http': {'on_url': 'http://192.168.1.5/x', 'off_url': 'http://192.168.1.5/x'}}, 'adres stanu'), ({'driver': 'tuya_local'}, 'dane połączenia'),
    ({'http': {'on_url': 'ftp://x/y'}}, ''), ({'name': '--'}, 'nazwę'), ({'obcy': 1}, '')])
def test_bad_settings_are_refused(client, box, change, text):
    answer = put(client, {**lamp(box, 'Biuro', 'a'), **change})
    assert answer.status_code == 422 and text in answer.json()['detail']


def test_two_devices_cannot_share_a_name(client, box):
    assert put(client, lamp(box, 'Światło', 'a'), lamp(box, 'swiatlo', 'b')).status_code == 422


def test_the_gate_and_the_burner_cannot_be_added_as_switches(client, box):
    G = gate.GateConfig(driver='http', http=gate.HttpDriver(open_url='http://192.168.1.9/relay/0?turn=on'), tuya_local=gate.TuyaLocalDriver(device_id='gate1', address='192.168.1.10'),
                        home_assistant=gate.HomeAssistantDriver(entity_id='switch.brama'))
    B = burner.BurnerConfig(url='http://192.168.1.20')
    make = lambda **k: switches.Device.model_validate({'name': 'Lampa', **k})  # noqa: E731
    http = lambda on: make(driver='http', http={'on_url': on})  # noqa: E731
    assert switches.reserved(http('http://192.168.1.9:80/relay/0?turn=toggle'), G, B) == 'brama'
    assert switches.reserved(http('http://192.168.1.9/relay/1?turn=on'), G, B) is None   # another relay of the same controller
    assert switches.reserved(http('http://192.168.1.20/api/heat'), G, B) == 'palnik'
    for url, what in (('http://192.168.1.9/relay/0?turn=on', 'brama'), ('http://192.168.1.20/api/state', 'palnik')):   # reading it would act too
        assert switches.reserved(make(driver='http', http={'on_url': 'http://192.168.1.5/on', 'status_url': url}), G, B) == what
    assert switches.reserved(make(driver='tuya_local', tuya_local={'device_id': 'gate1', 'address': '192.168.1.77'}), G, B) == 'brama'
    assert switches.reserved(make(driver='tuya_local', tuya_local={'device_id': 'x', 'address': '192.168.1.10'}), G, B) == 'brama'
    assert switches.reserved(make(driver='home_assistant', home_assistant={'entity_id': 'switch.brama'}), G, B) == 'brama'
    # the gate moved to this address after the lamp had been added
    assert put(client, lamp(box, 'Lampa', 'a')).status_code == 200
    revision = client.get('/api/v1/devices/gate/config', headers=HEAD).json()['revision']
    moved = client.put('/api/v1/devices/gate/config', headers=HEAD, json={'revision': revision, 'config': {'driver': 'http', 'pulse': True, 'http': {'open_url': box.url + '/a/on'}}})
    assert moved.status_code == 200
    assert press(client, 'Lampa', True).status_code == 422 and box.calls == []


def test_reading_the_state_never_moves_a_gate_configured_later(client, box):
    device = lamp(box, 'Lampa', 'a')
    device['http']['status_url'] = box.url + '/gate/press'
    assert put(client, device).status_code == 200
    revision = client.get('/api/v1/devices/gate/config', headers=HEAD).json()['revision']
    client.put('/api/v1/devices/gate/config', headers=HEAD, json={'revision': revision, 'config': {'driver': 'http', 'pulse': True, 'http': {'open_url': box.url + '/gate/press'}}})
    assert client.get('/api/v1/devices/switches/' + ids(client)['Lampa'], headers=HEAD).status_code == 422
    talk(client, [{'akcja': 'stan'}], [END])
    assert box.calls == []


def test_one_device_is_listed_once_and_its_state_address_does_not_switch_it(client, box):
    assert 'dwa razy' in put(client, pc(box), pc(box, name='Serwer')).json()['detail']
    tuya = {'driver': 'tuya_local', 'tuya_local': {'device_id': 'd', 'address': '192.168.1.5', 'dp': 1}}
    assert put(client, {'name': 'Jeden', **tuya}, {'name': 'Dwa', **tuya}).status_code == 422
    assert put(client, {'name': 'Jeden', **tuya}, {'name': 'Dwa', **tuya, 'tuya_local': {**tuya['tuya_local'], 'dp': 2}}).status_code == 200
    for path in ('a/on', 'b/off'):   # its own command or another device's
        device = lamp(box, 'Biuro', 'a')
        device['http']['status_url'] = f'{box.url}/{path}'
        assert 'adres stanu' in put(client, device, lamp(box, 'Hala', 'b')).json()['detail']


def test_adding_the_computer_again_does_not_reset_the_pause(box):
    async def scenario():
        controller = switches.Controller()
        await controller.set(switches.Device.model_validate(pc(box)), True)
        with pytest.raises(HTTPException) as again:
            await controller.set(switches.Device.model_validate(pc(box, name='Nowy')), False)
        assert again.value.status_code == 409 and box.states['pc'] is True
    asyncio.run(scenario())


# ------------------------------------------------------------------ commands

def test_the_state_told_is_the_one_read_back(client, box):
    put(client, lamp(box, 'Biuro', 'a'), lamp(box, 'Hala', 'b', status=False))
    assert press(client, 'Biuro', True).json() == {'on': True, 'sent': True, 'message': 'Biuro: włączone.'}
    assert client.get('/api/v1/devices/switches/' + ids(client)['Biuro'], headers=HEAD).json() == {'on': True}
    assert press(client, 'Hala', True).json()['message'] == 'Hala: polecenie wysłane, urządzenie nie podało stanu.'
    box.broken.add('state')
    assert press(client, 'Biuro', False).json() == {'on': None, 'sent': True, 'message': 'Biuro: polecenie wysłane, urządzenie nie podało stanu.'}
    box.broken.add('on')
    failed = press(client, 'Biuro', True)
    assert failed.status_code == 502 and 'Biuro' in failed.json()['detail'] and box.url not in failed.text


def test_a_device_that_ignores_the_command_is_reported():
    class Stuck:
        async def command(self, action, state):
            return {}

        async def status(self, state):
            return {'state': 'closed'}
    device = switches.Device.model_validate({'name': 'Biuro', 'driver': 'http', 'http': {'on_url': 'http://192.168.1.5/on'}})
    result = asyncio.run(switches.Controller(lambda d: Stuck()).set(device, True))
    assert 'nadal podaje stan wyłączone' in switches.spoken(device, True, result)


def test_one_signal_is_sent_only_against_a_known_opposite_state(box):
    async def scenario():
        now = [1000.0]
        device, controller = switches.Device.model_validate(pc(box)), switches.Controller(clock=lambda: now[0])
        assert await controller.set(device, False) == {'wyslano': False, 'stan': False}      # already off: no press
        assert (await controller.set(device, True))['wyslano'] is True and box.states['pc'] is True
        with pytest.raises(HTTPException) as again:                                          # still starting
            await controller.set(device, False)
        assert again.value.status_code == 409 and box.states['pc'] is True
        now[0] += 30
        box.broken.add('state')
        with pytest.raises(HTTPException):
            await controller.set(device, False)
        assert box.states['pc'] is True and [c for c in box.calls if c[1] == 'press'] == [('pc', 'press')]
    asyncio.run(scenario())


def test_two_taps_at_once_press_the_button_once(box):
    async def scenario():
        device, controller = switches.Device.model_validate(pc(box)), switches.Controller()
        await asyncio.gather(controller.set(device, True), controller.set(device, True), return_exceptions=True)
        assert [c for c in box.calls if c[1] == 'press'] == [('pc', 'press')]
    asyncio.run(scenario())


def test_an_internet_address_is_not_called():
    device = switches.Device.model_validate({'name': 'Biuro', 'driver': 'http', 'http': {'on_url': 'http://8.8.8.8/on'}})
    with pytest.raises(HTTPException) as refused:
        asyncio.run(switches.Controller().set(device, True))
    assert 'poza siecią' in refused.value.detail


@pytest.mark.parametrize('on, value', [(True, True), (False, False)])
def test_tuya_uses_one_data_point(on, value):
    class Fake:
        dps, sent = {'20': not on}, []

        def set_value(self, dp, v):
            self.sent.append((dp, v))
            self.dps[str(dp)] = v

        def status(self):
            return {'dps': dict(self.dps)}
    device = switches.Device.model_validate({'name': 'Lampa', 'driver': 'tuya_local', 'tuya_local': {'device_id': 'd', 'local_key': 'k' * 16, 'address': '192.168.1.5', 'dp': 20}})

    def make(d):
        engine = switches.driver(d)
        engine.factory = lambda *_: fake
        return engine
    fake = Fake()
    assert asyncio.run(switches.Controller(make).set(device, on)) == {'wyslano': True, 'stan': on} and fake.sent == [(20, value)]


def test_the_panel_asks_first_when_told_to(client, box):
    put(client, pc(box, ask_off=True))
    box.states['pc'] = True
    assert press(client, 'Komputer w biurze', False).json()['detail'] == 'confirmation_required' and box.states['pc'] is True
    assert press(client, 'Komputer w biurze', False, confirmed=True).status_code == 200 and box.states['pc'] is False


# ------------------------------------------------------------------ voice

@pytest.fixture(autouse=True)
def short_wait(monkeypatch):
    monkeypatch.setattr(live_voice, 'TRANSCRIPT_WAIT_SECONDS', 0.1)


def talk(client, *steps):
    enable(client)
    script = Script([[dict(e, tool='wlacznik') if isinstance(e, dict) else e for e in step] for step in steps])
    client.app.state.live_provider_factory = lambda config: script
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY})
        while True:
            message = ws.receive()
            if message['type'] == 'websocket.close' or message.get('text') and json.loads(message['text'])['type'] in ('ended', 'error'):
                return script


def test_by_voice(client, box):
    put(client, lamp(box, 'Biuro', 'a'), lamp(box, 'Hala lewa', 'b'), lamp(box, 'Hala prawa', 'c'), lamp(box, 'Kompresor', 'k', kind='plug'))
    script = talk(client, [{'akcja': 'wlacz', 'nazwa': 'światło w biurze'}], [{'akcja': 'wlacz', 'nazwa': 'hala'}], [{'akcja': 'wlacz', 'wszystkie_swiatla': True}],
                  [{'akcja': 'stan'}], [{'akcja': 'wlacz', 'nazwa': 'basen'}], [{'akcja': 'wylacz'}], [END])
    one, several, every, state, missing, nameless = script.answers
    assert one == {'wykonano': ['Biuro: włączone.']} and several['pasuja'] == ['Hala lewa', 'Hala prawa'] and len(every['wykonano']) == 3
    assert state['stan'] == {'Biuro': 'włączone', 'Hala lewa': 'włączone', 'Hala prawa': 'włączone', 'Kompresor': 'wyłączone'}
    assert missing['blad'] and 'Kompresor' in missing['dostepne'] and nameless['blad']
    assert 'k' not in box.states and script.optional_tools == ('wlacznik', 'warsztat')


OFF = {'akcja': 'wylacz', 'nazwa': 'komputer'}


@pytest.mark.parametrize('steps, off', [
    ([[OFF], [END, YES, OFF]], True), ([[OFF], [OFF]], False), ([[OFF], [END, OFF]], False), ([[OFF], [END, ('user_text', 'nie'), OFF]], False),
    ([[OFF], [END, YES, {'akcja': 'wylacz', 'nazwa': 'serwer'}]], False),   # "tak" was about the other one
    ([[{**OFF, 'potwierdzone': True}]], False)])
def test_a_device_that_asks_needs_the_owners_yes(client, box, steps, off):
    put(client, pc(box, ask_off=True), lamp(box, 'Serwer', 's', kind='computer', ask_off=True))
    box.states.update(pc=True, s=True)
    talk(client, *steps, [END])
    assert box.states['pc'] is not off and box.states['s'] is True


def test_without_devices_the_tool_does_not_exist(client):
    script = talk(client, [{'akcja': 'stan'}], [END])
    assert script.answers == [{'blad': 'Nieznane narzędzie'}] and script.optional_tools == ()
