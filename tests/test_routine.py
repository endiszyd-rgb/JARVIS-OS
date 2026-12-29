"""CL-503: opening and closing the workshop. Real relays and a burner are played by local fakes."""
import asyncio

import httpx
import pytest

from jarvis import routine
from tests.test_heating import FakeBurner, connect
from tests.test_intake_voice import END
from tests.test_switches import HEAD, box, client, ids, lamp, pc, put, talk  # noqa: F401 - fixtures

URL = '/api/v1/routines'


def run(c, action):
    response = c.post(URL + '/run', headers=HEAD, json={'akcja': action})
    assert response.status_code == 200, response.text
    return response.json()


def settings(c, revision=None, **parts):
    now = c.get(URL, headers=HEAD).json()
    config, revision = now['config'], now['revision'] if revision is None else revision
    for name, change in parts.items():
        config[name].update(change)
    return c.put(URL, headers=HEAD, json={'revision': revision, 'config': config})


@pytest.fixture
def heated(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr('tests.test_heating.OWNER', HEAD)
    fake = FakeBurner()
    client.app.state.burner_monitor.transport = httpx.MockTransport(fake)
    connect(client)
    return fake


def test_closing_switches_off_lights_and_heating_but_not_the_rest(client, box, heated):  # noqa: F811
    put(client, lamp(box, 'Hala', 'a'), lamp(box, 'Biuro', 'b'), lamp(box, 'Kompresor', 'k', kind='plug'), pc(box))
    box.states.update(a=True, b=True, k=True, pc=True)
    result = run(client, 'zamknij')
    assert result == {'wykonano': ['Hala: wyłączone.', 'Biuro: wyłączone.', 'Ogrzewanie wyłączone'], 'nie_wykonano': []}
    assert box.states == {'a': False, 'b': False, 'k': True, 'pc': True} and heated.commands == [{'on': False}]


def test_opening_does_not_light_the_burner_unless_told(client, box, heated):  # noqa: F811
    put(client, lamp(box, 'Hala', 'a'), lamp(box, 'Kompresor', 'k', kind='plug'))
    assert run(client, 'otworz')['wykonano'] == ['Hala: włączone.'] and heated.commands == []
    assert settings(client, otworz={'heat': True, 'target': 19.0, 'devices': [ids(client)['Kompresor']]}).status_code == 200
    box.states.clear()
    assert run(client, 'otworz')['wykonano'] == ['Kompresor: włączone.', 'Ogrzewanie do 19,0 °C']
    assert box.states == {'k': True} and heated.commands == [{'on': True, 'target': 19.0}]


def test_everything_that_failed_or_asks_is_named(client, box, heated):  # noqa: F811
    put(client, lamp(box, 'Hala', 'a'), lamp(box, 'Biuro', 'b'), pc(box, ask_off=True))
    settings(client, zamknij={'devices': list(ids(client).values()) + ['nieistniejace']})
    box.states.update(a=True, b=True, pc=True)
    box.broken.add(('b', 'off'))
    heated.down = True
    result = run(client, 'zamknij')
    assert result['wykonano'] == ['Hala: wyłączone.'] and box.states['pc'] is True
    left = ' | '.join(result['nie_wykonano'])
    assert 'Biuro: Urządzenie odpowiedziało błędem 500' in left and 'Ogrzewanie NIE jest wyłączone' in left and 'Komputer w biurze: wymaga osobnego potwierdzenia' in left
    heated.down = False   # nobody is there any more: heating is switched off as soon as the burner answers
    monitor = client.app.state.burner_monitor
    client.portal.call(monitor.run_schedule, client.app.state.burner_config())
    assert heated.commands == [{'on': False}]


@pytest.mark.parametrize('state, remark', [('closed', 'zamknięta'), ('open', 'otwarta'), ('stopped', 'w połowie'), ('unknown', 'Nie wiem'), ('impulse', 'Nie wiem')])
def test_what_is_said_about_the_gate_when_closing(state, remark):
    assert remark in routine.gate_remark(True, state)
    assert routine.gate_remark(True, None) is None and routine.gate_remark(False, 'open') is None


@pytest.mark.parametrize('reported, closing, opening', [
    (True, 'Brama jest otwarta.', None), (False, 'Brama jest zamknięta.', 'Brama jest zamknięta.'), (None, 'Nie wiem, czy brama jest zamknięta. Sprawdź ją.', None)])
def test_the_gate_is_read_but_never_moved(client, box, reported, closing, opening):  # noqa: F811
    put(client, lamp(box, 'Hala', 'a'))
    http = {name: f'{box.url}/gate/{name[:-4]}' for name in ('open_url', 'close_url', 'stop_url')}
    if reported is not None:
        box.states['gate'] = reported
        http.update(status_url=f'{box.url}/gate/state', status_open_match='"ison": true')
    revision = client.get('/api/v1/devices/gate/config', headers=HEAD).json()['revision']
    assert client.put('/api/v1/devices/gate/config', headers=HEAD, json={'revision': revision, 'config': {'driver': 'http', 'http': http}}).status_code == 200
    assert run(client, 'zamknij').get('brama') == closing and run(client, 'otworz').get('brama') == opening
    assert {action for name, action in box.calls if name == 'gate'} <= {'state'}


def test_a_slow_device_does_not_hold_the_answer_and_is_not_cut_off():
    async def scenario():
        finished, running = [], set()
        async def slow():
            await asyncio.sleep(.2)
            finished.append(1)
            return 'x', True
        async def quick(): return 'Hala: wyłączone.', True
        async def broken(): raise RuntimeError
        done, problems = await routine.gather([('Kompresor', slow()), ('Hala', quick()), ('Biuro', broken())], running, patience=.05)
        assert done == ['Hala: wyłączone.'] and problems == ['Kompresor: jeszcze nie odpowiada, sprawdź', 'Biuro: nie udało się']
        await asyncio.sleep(.3)
        assert finished == [1] and not running
    asyncio.run(scenario())


def test_by_voice_and_only_when_there_is_something_to_switch(client, box):  # noqa: F811
    assert talk(client, [END]).optional_tools == ()
    put(client, lamp(box, 'Hala', 'a'))
    box.states['a'] = True
    from tests.test_intake_voice import Script
    from tests.test_live_voice import KEY
    script = Script([[{'tool': 'warsztat', 'akcja': 'zamknij'}], [END]])
    client.app.state.live_provider_factory = lambda config: script
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY})
        while ws.receive().get('type') != 'websocket.close' and not script.answers:
            pass
    assert script.answers[0]['wykonano'] == ['Hala: wyłączone.']


def test_settings_are_checked_and_need_the_owner(client):  # noqa: F811
    assert client.get(URL).status_code == 401 and client.post(URL + '/run', json={'akcja': 'zamknij'}).status_code == 401
    assert client.post(URL + '/run', headers=HEAD, json={'akcja': 'brama'}).status_code == 422
    for bad in ({'otworz': {'target': 40}}, {'otworz': {'devices': 'x'}}, {'inne': {}}):
        assert client.put(URL, headers=HEAD, json={'revision': 0, 'config': bad}).status_code == 422
    assert settings(client, zamknij={'heat_off': False}).json()['revision'] == 1
    stale = settings(client, revision=0, otworz={'heat': True})   # a second open window must not undo the change
    assert stale.status_code == 409 and client.get(URL, headers=HEAD).json()['config']['otworz']['heat'] is False
    assert run(client, 'zamknij') == {'wykonano': ['Nic nie jest ustawione do wyłączenia'], 'nie_wykonano': []}
