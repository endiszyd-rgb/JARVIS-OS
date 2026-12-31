"""CL-504: JARVIS speaks up by himself. Relays, the gate and the burner are played by local fakes, clocks by numbers."""
from datetime import datetime

import pytest

from jarvis import burner, watch
from tests.test_routine import heated  # noqa: F401
from tests.test_switches import HEAD, box, client, ids, lamp, pc, put  # noqa: F401 - fixtures

URL = '/api/v1/config/watch'


def settings(c, **parts):
    now = c.get(URL, headers=HEAD).json()
    for name, change in parts.items():
        now['config'][name].update(change)
    return c.put(URL, headers=HEAD, json={'revision': now['revision'], 'config': now['config']})


@pytest.fixture
def look(client):  # noqa: F811
    """look(minutes, hour) → everything told so far, after a check made ``minutes`` later at that hour."""
    watcher, sent = client.app.state.watcher, []
    now = {'steady': 1000.0}
    watcher.steady, watcher.clock_trusted = lambda: now['steady'], lambda: True
    watcher.send = lambda group, text: sent.append(text)

    def check(minutes=5, hour=12):
        now['steady'] += minutes * 60
        watcher.clock = datetime(2026, 12, 10, hour, 30, tzinfo=burner.TZ).timestamp
        client.portal.call(watcher.tick)
        stored = [row['message'].split(': ', 1)[1] for row in client.get('/api/v1/notifications', headers=HEAD).json() if row['message'].split(':')[0] in watch.TITLES.values()]
        assert sorted(stored) == sorted(sent)
        return list(sent)
    return check


def gate_is(client, box, on, sensor=True):  # noqa: F811
    """A gate with a sensor, or one that only takes commands."""
    box.states['gate'] = on
    http = {'open_url': f'{box.url}/gate/on', 'close_url': f'{box.url}/gate/off', **({'status_url': f'{box.url}/gate/state', 'status_open_match': '"ison": true'} if sensor else {})}
    revision = client.get('/api/v1/devices/gate', headers=HEAD).json()['revision']
    return client.put('/api/v1/devices/gate/config', headers=HEAD, json={'revision': revision, 'config': {'driver': 'http', 'http': http}})


def test_nothing_is_said_until_the_owner_turns_it_on(client, box, look):  # noqa: F811
    put(client, lamp(box, 'Hala', 'a'))
    box.states['a'] = True
    assert look(60, 23) == [] and look(60, 23) == [] and ('a', 'state') not in box.calls


def test_a_light_left_on_is_told_once_a_night(client, box, look):  # noqa: F811
    put(client, lamp(box, 'Hala', 'a'), lamp(box, 'Biuro', 'b'), lamp(box, 'Kompresor', 'k', kind='plug'), pc(box))
    box.states.update(a=True, k=True, pc=True)
    assert settings(client, po_godzinach={'enabled': True}).status_code == 200
    assert look(5, 19) == [] and look(5, 20) == [] and look(5, 20) == []
    assert look(5, 20) == ['Nadal włączone: Hala.']
    assert len(look(5, 21)) == 1 and len(look(60, 23)) == 1
    box.states['b'] = True                          # a new thing: the message names both, it replaces the first on the phone
    look(5, 23); look(5, 23)
    assert look(5, 23)[1:] == ['Nadal włączone: Hala, Biuro.']
    look(5, 12); look(5, 21); look(5, 21)
    assert len(look(5, 21)) == 3                     # the next evening


def test_chosen_devices_and_a_failed_reading(client, box, look):  # noqa: F811
    put(client, lamp(box, 'Hala', 'a'), lamp(box, 'Kompresor', 'k', kind='plug'))
    box.states.update(a=True, k=True)
    settings(client, po_godzinach={'enabled': True, 'devices': [ids(client)['Kompresor']]})
    look(5, 22)
    box.broken.add(('k', 'state'))
    assert look(5, 22) == [] and look(5, 22) == []   # unknown is not "still on"
    box.broken.clear()
    assert look(5, 22) == ['Nadal włączone: Kompresor.']


def test_silence_longer_than_a_quarter_starts_counting_again(client, box, look):  # noqa: F811
    put(client, lamp(box, 'Hala', 'a'))
    settings(client, po_godzinach={'enabled': True})
    box.states['a'] = True
    look(5, 22)
    box.broken.add(('a', 'state'))
    for _ in range(4):
        look(5, 22)
    box.broken.clear()
    assert look(5, 22) == [] and look(5, 22) == [] and look(5, 22) == ['Nadal włączone: Hala.']


def test_an_open_gate_by_day_and_again_after_hours(client, box, look):  # noqa: F811
    assert gate_is(client, box, True).status_code == 200
    settings(client, brama={'enabled': True, 'minutes': 30}, po_godzinach={'enabled': True, 'heating': False})
    for _ in range(6):
        assert look(5, 12) == []
    told = look(5, 12)
    assert len(told) == 1 and told[0] == 'Brama jest otwarta.'
    assert len(look(60, 14)) == 1
    look(5, 21); look(5, 21)
    assert len(look(5, 21)) == 2                      # nobody should be there: ten minutes are enough
    box.states['gate'] = False
    look(5, 22)
    box.states['gate'] = True
    look(5, 22); look(5, 22)
    assert len(look(5, 22)) == 3                      # opened again
    assert not {('gate', 'on'), ('gate', 'off'), ('gate', 'stop')} & set(box.calls)


def test_a_gate_that_does_not_tell_its_state_is_never_called_open(client, box, look):  # noqa: F811
    gate_is(client, box, True)
    settings(client, brama={'enabled': True, 'minutes': 10})
    box.broken.add(('gate', 'state'))
    assert [look(30, 12) for _ in range(4)][-1] == []


def test_a_gate_without_a_sensor_is_unknown_in_the_watch_and_in_the_report(client, box, look):  # noqa: F811
    assert gate_is(client, box, True, sensor=False).status_code == 200
    settings(client, brama={'enabled': True, 'minutes': 10})
    evening = lambda: client.post('/api/v1/reports/show', headers=HEAD, json={'ktory': 'wieczorny'}).json()['text']  # noqa: E731
    for remembered in ('open', 'closed'):             # what the last command should have done
        client.app.state.gate.state['state'] = remembered
        assert [look(10, 12) for _ in range(3)][-1] == []
        assert client.post('/api/v1/devices/gate/test', headers=HEAD).json()['gate']['state_label'].startswith('prawdopodobnie ')
        assert 'Nie wiem, czy brama jest zamknięta.' in evening() and 'Sprawdzone' not in evening()
    gate_is(client, box, False)
    assert 'Sprawdzone: brama zamknięta.' in evening()


def facts(late=True, heating=None, gate=None, **parts):
    config = watch.Config.model_validate({name: {'enabled': True, **change} for name, change in parts.items()})
    return watch.facts(config, late=late, heating=heating, gate=gate)


def test_heating():
    on = {'on': True, 'timer': False}
    assert facts(po_godzinach={}, heating=on)['heating'].true is True
    assert facts(po_godzinach={}, heating={'on': True, 'timer': True})['heating'].true is False   # ends by itself
    assert facts(po_godzinach={}, heating={'on': None, 'timer': False})['heating'].true is None
    assert facts(po_godzinach={'heating': False}, heating=on) == {} and facts(late=False, po_godzinach={}, heating=on) == {}
    assert facts(late=False, brama={}, gate='open', heating=on)['gate'].text == 'Brama jest otwarta. Ogrzewanie działa.'


@pytest.mark.parametrize('state,true', [('closed', False), ('stopped', True), ('opening', True), ('impulse', None), ('unknown', None)])
def test_gate_states(state, true):
    assert facts(late=False, brama={}, gate=state)['gate'].true is true


def test_a_computer_problem_is_not_repeated_when_its_number_changes(client, look, monkeypatch):  # noqa: F811
    settings(client, komputer={'enabled': True})
    problems = ['Na dysku zostało tylko 400 MB.']
    monkeypatch.setattr('jarvis.host.report', lambda *a, **k: {'problems': problems})
    look(); look()
    assert look() == ['Na dysku zostało tylko 400 MB.']
    problems[0] = 'Na dysku zostało tylko 390 MB.'
    assert len(look()) == 1
    problems.clear(); look()
    problems.append('Na dysku zostało tylko 380 MB.')
    look(); look()
    assert len(look()) == 2


def test_hours_after_midnight_and_an_unset_clock(client, box, look):  # noqa: F811
    late = watch.Late(enabled=True)
    assert [late.now(datetime(2026, 12, 10, h)) for h in (0, 5, 6, 19, 20)] == [True, True, False, False, True]
    assert [watch.Late(od='00:00', do='05:00').now(datetime(2026, 12, 10, h)) for h in (0, 5, 23)] == [True, False, False]
    put(client, lamp(box, 'Hala', 'a'))
    settings(client, po_godzinach={'enabled': True})
    box.states['a'] = True
    client.app.state.watcher.clock_trusted = lambda: False
    look(5, 22); look(5, 22)
    assert look(5, 22) == []


def test_an_unsaved_message_is_tried_again(client, box, look):  # noqa: F811
    put(client, lamp(box, 'Hala', 'a'))
    settings(client, po_godzinach={'enabled': True})
    box.states['a'] = True
    watcher = client.app.state.watcher
    store = watcher.store
    look(5, 22); look(5, 22)

    def broken(group, text):
        raise OSError
    watcher.store = broken
    with pytest.raises(OSError):
        look(5, 22)
    watcher.store = store
    assert look(5, 22) == ['Nadal włączone: Hala.']


def test_a_missing_database_is_not_created_again(client):  # noqa: F811
    client.app.state.watcher.available = lambda: False
    client.app.state.watcher.look = None
    client.portal.call(client.app.state.watcher.tick)


def test_settings_are_checked(client):  # noqa: F811
    assert client.get(URL).status_code == 401
    assert settings(client, po_godzinach={'od': '20:00', 'do': '20:00'}).status_code == 422
    assert settings(client, brama={'minutes': 5}).status_code == 422 and settings(client, brama={'inne': 1}).status_code == 422
    assert settings(client, brama={'enabled': True}).json()['revision'] == 1
    assert client.put(URL, headers=HEAD, json={'revision': 0, 'config': {}}).status_code == 409
