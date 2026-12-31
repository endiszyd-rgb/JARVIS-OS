"""CL-303 part 3: doors, windows and alarms are named when the workshop is closed and in the evening report."""
import pytest

from jarvis import report, sensors
from tests.test_heating import FakeBurner  # noqa: F401
from tests.test_intake_voice import END
from tests.test_routine import run
from tests.test_sensors import DOOR, HALL, HEAD, broker, by_id, quick, save, until  # noqa: F401 - fixtures
from tests.test_switches import box, client, lamp, put, talk  # noqa: F401 - fixtures

DOOR = {**DOOR, 'closing': True}
FLOOD = {'id': 'flood1', 'name': 'Zalanie kotłownia', 'kind': 'alarm', 'topic': 'hala/zalanie', 'availability_topic': 'hala/status', 'closing': True}
WINDOW = {**DOOR, 'id': 'okno1', 'name': 'Okno hala', 'topic': 'hala/okno', 'availability_topic': ''}


def monitor(*items, **state):
    bench = sensors.Monitor(None, clock=lambda: 10_000.0)
    bench.apply(sensors.Config(enabled=True, host='127.0.0.1', sensors=[sensors.Sensor(**i) for i in items]))
    bench.connected = state.get('connected', True)
    bench.available = {'hala/status': True}
    bench.readings = state.get('readings', {})
    return bench


def evening(found):
    return report.evening(devices={}, heating=None, gate=None, sensors=found, tasks=[], today='2026-12-31', problems=[])


def test_only_the_sensors_the_owner_picked_and_only_when_reading_is_on():
    now = {'door1': (True, 10_000.0, False), 'hall1': (3.0, 10_000.0, False)}
    assert monitor({**DOOR, 'closing': False}, {**HALL, 'closing': True}, readings=now).at_closing() is None
    off = monitor(DOOR, readings=now)
    off.config = off.config.model_copy(update={'enabled': False})
    assert off.at_closing() is None and 'Otwarte' not in evening(None)


def test_open_doors_and_alarms_are_named():
    found = monitor(DOOR, FLOOD, readings={'door1': (True, 10_000.0, False), 'flood1': (True, 10_000.0, False)}).at_closing()
    assert found.lines() == ['Alarm: Zalanie kotłownia.', 'Otwarte: Drzwi biuro.']
    assert evening(found) == 'Alarm: Zalanie kotłownia. Otwarte: Drzwi biuro.'


def test_all_clear_only_when_every_sensor_is_current():
    closed = {'door1': (False, 100.0, False), 'flood1': (False, 100.0, False)}
    found = monitor(DOOR, FLOOD, readings=closed).at_closing()
    assert found.lines() == [] and evening(found) == 'Sprawdzone: drzwi i okna zamknięte, czujniki bez alarmu.'
    alone = monitor(FLOOD, readings=closed).at_closing()
    assert evening(alone) == 'Sprawdzone: czujniki bez alarmu.'


@pytest.mark.parametrize('reading, text', [(None, 'brak odczytu'), ((None, 10_000.0, False), 'nieprawidłową wartość'), ((True, 7_000.0, False), 'ostatnio otwarte, 50 min temu'),
                                           ((False, 10_000.0, True), 'ostatnio zamknięte, nie wiadomo kiedy')])
def test_what_is_not_known_for_sure_is_never_called_closed(reading, text):
    found = monitor(DOOR, WINDOW, readings={'door1': (False, 10_000.0, False), **({'okno1': reading} if reading else {})}).at_closing()
    line, = found.lines()
    assert line.startswith('Czujniki do sprawdzenia: Okno hala (') and text in line and 'zamknięte, ' not in evening(found).replace(text, '')


def test_a_lost_broker_means_nothing_is_known():
    line, = monitor(DOOR, FLOOD, connected=False).at_closing().lines()
    assert line == 'Czujniki do sprawdzenia: Drzwi biuro, Zalanie kotłownia (brak połączenia z brokerem).'


def test_closing_the_workshop_names_the_open_door(client, box, broker):  # noqa: F811
    put(client, lamp(box, 'Hala', 'a'))
    save(client, broker, DOOR)
    until(lambda: broker.live)
    broker.send('hala/status', 'online')
    broker.send(DOOR['topic'], 'ON')
    until(lambda: by_id(client)['door1']['state'] == 'ok')
    assert run(client, 'zamknij')['czujniki'] == ['Otwarte: Drzwi biuro.']
    assert 'czujniki' not in run(client, 'otworz')
    shown = client.post('/api/v1/reports/show', headers=HEAD, json={'ktory': 'wieczorny'})
    assert 'Otwarte: Drzwi biuro.' in shown.json()['text']
    broker.send(DOOR['topic'], 'OFF')
    until(lambda: by_id(client)['door1']['value'] is False)
    assert 'czujniki' not in run(client, 'zamknij')
    assert set(broker.kinds) <= {0x82, 0xC0}
