"""CL-303 part 2: a phone notification when a chosen sensor crosses what the owner set. Invented sensors, a broker of our own, no real push."""
from datetime import datetime

import pytest

from jarvis import sensor_alerts, sensors
from tests.test_sensors import DOOR, HALL, HEAD, broker, client, quick, read, save, until  # noqa: F401 - fixtures

FROST = {'enabled': True, 'low': 5}
OPEN = {'enabled': True}
NOON, NIGHT = datetime(2026, 12, 30, 12, 0), datetime(2026, 12, 30, 23, 30)


class Bench:
    """The alert rules with a clock in our hands."""
    def __init__(self, *items):
        self.now, self.hour, self.sent = 1000.0, NOON, []
        self.monitor = sensors.Monitor(None, clock=lambda: self.now, hour=lambda: self.hour)
        self.monitor.on_alert = lambda title, body, tag: self.sent.append((title, body, tag))
        self.use(*items)

    def use(self, *items):
        self.monitor.apply(sensors.Config(enabled=True, host='127.0.0.1', sensors=[sensors.Sensor(**i) for i in items]))
        self.monitor.connected = True

    def say(self, ident, value, kept=False):
        self.monitor.readings[ident] = (value, self.now, kept)
        self.monitor.check()

    def wait(self, minutes, again=None):
        """Time in steps of 10 s; ``again``: a sensor that keeps repeating its value."""
        for _ in range(int(minutes * 6)):
            self.now += 10
            if again:
                self.monitor.readings[again] = (self.monitor.readings[again][0], self.now, False)
            self.monitor.check()

    def news(self):
        sent, self.sent = self.sent, []
        return sent


def hall(**alert):
    return {**HALL, 'availability_topic': '', 'alert': {'enabled': True, **alert}}


def door(**alert):
    return {**DOOR, 'alert': {'enabled': True, **alert}}


def test_nothing_is_sent_until_the_owner_turns_it_on():
    bench = Bench(HALL, DOOR)
    bench.say('hall1', -10.0)
    bench.say('door1', True)
    bench.wait(120)
    assert bench.sent == []


def test_frost_is_told_once_and_again_only_after_it_was_really_over():
    bench = Bench(hall(low=5))
    bench.say('hall1', 5.0)
    assert bench.news() == []
    bench.say('hall1', 4.5)
    assert bench.news() == [('Temperatura hala', '4,5 °C, poniżej 5 °C.', 'sensor-hall1')]
    bench.wait(60, 'hall1')
    for value in (5.1, 4.9, 5.2, 4.8):  # swinging around the limit
        bench.say('hall1', value)
        bench.wait(20, 'hall1')
    assert bench.news() == []
    bench.say('hall1', 6.0)
    bench.wait(20, 'hall1')
    bench.say('hall1', 3.0)
    assert len(bench.news()) == 1


def test_too_hot_is_told_too():
    bench = Bench(hall(low=5, high=30))
    bench.say('hall1', 31.0)
    assert bench.news()[0][1] == '31 °C, powyżej 30 °C.'


def test_it_has_to_last_as_long_as_the_owner_set():
    bench = Bench(door(minutes=10))
    bench.say('door1', True)
    bench.wait(9)
    bench.say('door1', False)
    bench.wait(1)
    bench.say('door1', True)
    bench.wait(9)
    assert bench.news() == []
    bench.wait(1.5)
    assert bench.news() == [('Drzwi biuro', 'otwarte. Trwa co najmniej 10 min.', 'sensor-door1')]
    bench.wait(300)
    assert bench.news() == []


def test_a_door_left_open_for_long_is_told_although_it_reports_only_changes():
    bench = Bench(door(minutes=60))
    bench.say('door1', True)
    bench.wait(61)
    (_, body, _), = bench.news()
    assert 'ostatnio otwarte' in body and 'Trwa' not in body


def test_only_in_the_chosen_hours():
    bench = Bench(door(from_time='20:00', to_time='06:00'))
    bench.say('door1', True)
    bench.wait(5)
    assert bench.news() == []
    bench.hour = NIGHT
    bench.wait(1)
    assert len(bench.news()) == 1
    bench.hour = NOON.replace(hour=6)
    bench.wait(1)
    bench.hour = NIGHT
    bench.wait(20)
    assert len(bench.news()) == 1  # the next night it is told again


def test_repeated_motion_does_not_flood_the_phone():
    bench = Bench({**DOOR, 'kind': 'motion', 'alert': OPEN})
    for _ in range(10):
        bench.say('door1', True)
        bench.say('door1', False)
        bench.wait(1)
    assert len(bench.news()) == 1
    bench.wait(sensor_alerts.QUIET / 60)
    bench.say('door1', True)
    assert len(bench.news()) == 1


def test_an_unknown_or_old_temperature_says_nothing_about_frost():
    bench = Bench(hall(low=5))
    bench.say('hall1', 2.0, kept=True)
    bench.say('hall1', None)
    assert bench.news() == []
    kept = Bench({**DOOR, 'kind': 'motion', 'alert': OPEN})
    kept.say('door1', True, kept=True)
    assert kept.news() == []


def test_a_silent_sensor_is_told_when_the_owner_wants_it():
    bench = Bench(hall(low=5, lost=True))
    bench.say('hall1', 18.0)
    bench.wait(29)
    assert bench.news() == []
    bench.wait(2)
    (title, body, _), = bench.news()
    assert title == 'Temperatura hala' and 'Brak aktualnego odczytu od 30 min' in body
    bench.wait(300)
    assert bench.news() == []
    quiet = Bench(hall(low=5))
    quiet.say('hall1', 18.0)
    quiet.wait(300)
    assert quiet.news() == []


def test_a_sensor_that_reports_rarely_does_not_flood_the_phone():
    bench = Bench(hall(low=5, lost=True))
    for _ in range(5):   # once an hour, current for half an hour
        bench.say('hall1', 18.0)
        bench.wait(60)
    assert len(bench.news()) == 1
    bench.wait(sensor_alerts.LOST_QUIET / 60)
    assert len(bench.news()) == 1  # really silent: told again after the pause


def test_a_sensor_that_does_not_come_back_with_the_broker_is_told():
    bench = Bench(hall(low=5, lost=True), {**HALL, 'id': 'hall2', 'name': 'Temperatura biuro', 'availability_topic': '', 'alert': {'enabled': True, 'low': 5, 'lost': True}})
    bench.say('hall1', 18.0)
    bench.say('hall2', 18.0)
    bench.monitor._forget()
    bench.wait(60)
    assert [title for title, _, _ in bench.news()] == ['Czujniki']
    bench.monitor.connected = True
    bench.say('hall1', 18.0)
    bench.wait(29, 'hall1')
    assert bench.news() == []
    bench.wait(2, 'hall1')
    assert [title for title, _, _ in bench.news()] == ['Temperatura biuro']


def test_a_broker_that_comes_and_goes_does_not_flood_the_phone():
    bench = Bench(hall(low=5, lost=True))
    for _ in range(4):
        bench.monitor.connected = True
        bench.say('hall1', 18.0)
        bench.monitor._forget()
        bench.wait(60)
    assert len(bench.news()) == 1


@pytest.mark.parametrize('kind', sensor_alerts.ON_OFF)
def test_silence_cannot_be_promised_for_a_sensor_that_would_not_show_it(kind):
    with pytest.raises(ValueError, match='temat dostępności'):
        sensors.Sensor(**{**door(lost=True), 'kind': kind, 'availability_topic': ''})
    sensors.Sensor(**{**door(lost=True), 'kind': kind})


def test_a_closed_door_is_not_a_silent_sensor():
    bench = Bench(door(lost=True))
    bench.say('door1', False)
    bench.wait(600)
    assert bench.news() == []
    bench.monitor.available['hala/status'] = False
    bench.wait(31)
    assert 'czujnik nie odpowiada' in bench.news()[0][1]


def test_a_lost_broker_is_one_message_not_one_for_each_sensor():
    bench = Bench(hall(low=5, lost=True), {**door(lost=True), 'max_age_minutes': 60})
    bench.say('hall1', 18.0)
    bench.say('door1', False)
    bench.monitor._forget()
    bench.wait(40)
    (title, body, _), = bench.news()
    assert title == 'Czujniki' and 'Temperatura hala, Drzwi biuro' in body
    bench.wait(300)
    assert bench.news() == []


def test_a_short_break_neither_repeats_an_alert_nor_counts_as_time_open():
    bench = Bench(door(minutes=10))
    bench.say('door1', True)
    bench.wait(8)
    bench.monitor._forget()
    bench.wait(5)
    bench.monitor.connected = True
    bench.say('door1', True)
    bench.wait(8)
    assert bench.news() == []
    bench.wait(3)
    assert len(bench.news()) == 1
    bench.monitor._forget()
    bench.wait(20)
    bench.monitor.connected = True
    bench.say('door1', True)
    bench.wait(30)
    assert bench.news() == []


def test_after_the_computer_slept_time_is_counted_anew():
    bench = Bench(hall(low=5, lost=True), door(minutes=10))
    bench.say('hall1', 18.0)
    bench.say('door1', True)
    bench.now += 8 * 3600
    bench.monitor.check()
    assert bench.news() == []


def test_saving_other_settings_does_not_repeat_an_alert():
    bench = Bench(hall(low=5), DOOR)
    bench.say('hall1', 2.0)
    assert len(bench.news()) == 1
    bench.use(hall(low=5))
    bench.say('hall1', 2.0)
    assert bench.news() == []
    bench.use(hall(low=3))
    bench.say('hall1', 2.0)
    assert len(bench.news()) == 1


def test_a_broken_notification_does_not_stop_reading():
    bench = Bench(hall(low=5))

    def broken(*_):
        raise RuntimeError('boom')
    bench.monitor.on_alert = broken
    bench.say('hall1', 2.0)
    assert bench.monitor.view(bench.monitor.config.sensors[0])['state'] == 'ok'


@pytest.mark.parametrize('item', [hall(), hall(low=30, high=5), hall(low=float('nan')), hall(low=5, minutes=-1), hall(low=5, from_time='20:00'), hall(low=5, from_time='25:00', to_time='06:00'),
                                  hall(low=5, from_time='06:00', to_time='06:00'), hall(low=5, other=1)])
def test_wrong_alert_settings_are_refused(item):
    with pytest.raises(ValueError):
        sensors.Sensor(**item)


def test_the_running_app_notifies_the_phone_and_the_panel(client, broker, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(client.app.state.notifier, 'alarm', lambda title, body, *, tag, view: sent.append((title, body, tag, view)))
    monkeypatch.setattr(sensor_alerts, 'CHECK_SECONDS', 0.05)
    save(client, broker, {**HALL, 'alert': FROST})
    until(lambda: broker.live)
    broker.send(HALL['topic'], '3')
    until(lambda: sent)
    assert sent == [('Temperatura hala', '3 °C, poniżej 5 °C.', 'sensor-hall1', 'notifications')]
    until(lambda: 'Temperatura hala: 3 °C, poniżej 5 °C.' in client.get('/api/v1/notifications', headers=HEAD).text)
    assert client.get('/api/v1/config/sensors', headers=HEAD).json()['config']['sensors'][0]['alert']['low'] == 5
    assert set(broker.kinds) <= {0x82, 0xC0}
