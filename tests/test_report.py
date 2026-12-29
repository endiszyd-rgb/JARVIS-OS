"""CL-502: morning and evening report."""
from datetime import datetime

import pytest

from jarvis import autologika, burner, report
from tests.test_routine import heated  # noqa: F401
from tests.test_switches import HEAD, box, client, lamp, put  # noqa: F401 - fixtures

URL = '/api/v1/config/reports'


def at(day, hour, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=burner.TZ)


def setup(c, revision=0, **parts):
    config = {'poranny': {'enabled': True, 'time': '07:30', 'days': ['pn', 'wt', 'sr', 'cz', 'pt']}, 'wieczorny': {'enabled': True, 'time': '18:00', 'days': ['pn', 'wt', 'sr', 'cz', 'pt']}}
    for name, change in parts.items():
        config[name].update(change)
    return c.put(URL, headers=HEAD, json={'revision': revision, 'config': config})


def told(c):
    return [row['message'] for row in c.get('/api/v1/notifications', headers=HEAD).json() if row['message'].startswith('Raport')]


def tick(c, moment):
    reporter = c.app.state.reporter
    reporter.clock = moment.timestamp
    c.portal.call(reporter.tick)
    return told(c)


def test_each_report_comes_once_on_its_days(client):  # noqa: F811
    assert tick(client, at(11, 7, 31)) == []   # off until the owner turns it on
    client.app.state.reporter.clock = at(10, 12).timestamp
    assert setup(client).status_code == 200
    assert tick(client, at(11, 7, 29)) == []
    assert len(tick(client, at(11, 7, 31))) == 1 and len(tick(client, at(11, 7, 32))) == 1
    both = tick(client, at(11, 18, 40))        # JARVIS was off at six
    assert len(both) == 2 and any(m.startswith('Raport wieczorny: ') for m in both)
    assert len(tick(client, at(12, 7, 31))) == 2 and len(tick(client, at(14, 9))) == 2   # Saturday; an hour and a half late


def test_an_hour_that_has_just_passed_starts_tomorrow(client):  # noqa: F811
    client.app.state.reporter.clock = at(10, 18, 10).timestamp
    setup(client)
    assert tick(client, at(10, 18, 11)) == [] and len(tick(client, at(11, 18, 1))) == 1


def test_a_late_evening_report_is_caught_up_after_midnight(client):  # noqa: F811
    client.app.state.reporter.clock = at(10, 12).timestamp
    setup(client, wieczorny={'time': '23:30'}, poranny={'enabled': False})
    assert len(tick(client, at(12, 0, 10))) == 1 and len(tick(client, at(12, 0, 11))) == 1   # Friday's, on Saturday
    assert len(tick(client, at(14, 0, 10))) == 1                                              # Sunday has none
    assert len(tick(client, at(14, 23, 31))) == 2
    setup(client, revision=1, wieczorny={'time': '23:50'}, poranny={'enabled': False})        # set a moment after midnight
    client.app.state.reporter.clock = at(16, 0, 5).timestamp
    setup(client, revision=2, wieczorny={'time': '23:55'}, poranny={'enabled': False})
    assert len(tick(client, at(16, 0, 6))) == 2


def test_a_new_hour_does_not_repeat_the_report_of_that_day(client):  # noqa: F811
    client.app.state.reporter.clock = at(10, 12).timestamp
    setup(client)
    assert len(tick(client, at(11, 7, 31))) == 1
    setup(client, revision=1, poranny={'time': '09:00'})
    assert len(tick(client, at(11, 9, 1))) == 1 and len(tick(client, at(14, 9, 1))) == 2


def test_nothing_is_sent_by_an_untrusted_clock(client):  # noqa: F811
    client.app.state.reporter.clock = at(10, 12).timestamp
    setup(client)
    client.app.state.reporter.clock_trusted = lambda: False
    assert tick(client, at(11, 7, 31)) == []


def test_a_report_that_could_not_be_stored_comes_with_the_next_check(client):  # noqa: F811
    reporter = client.app.state.reporter
    reporter.clock = at(10, 12).timestamp
    setup(client)
    store, sent = reporter.store, []
    client.app.state.notifier.alarm = lambda *a, **k: sent.append(a)
    def broken(*args):
        raise OSError('disk full')
    reporter.store = broken
    with pytest.raises(OSError):
        tick(client, at(11, 7, 31))
    assert told(client) == [] and sent == []
    reporter.store = store
    assert len(tick(client, at(11, 7, 32))) == 1 and len(sent) == 1


def test_a_missing_database_is_not_created_anew(client, tmp_path):  # noqa: F811
    for path in tmp_path.glob('s.db*'):
        path.unlink()
    client.portal.call(client.app.state.reporter.tick)
    assert not (tmp_path / 's.db').exists()


def test_the_phone_gets_it_too(client):  # noqa: F811
    client.app.state.reporter.clock = at(10, 12).timestamp
    setup(client)
    sent = []
    client.app.state.notifier.alarm = lambda title, body, **more: sent.append((title, body, more['view']))
    tick(client, at(11, 7, 31))
    assert sent == [('Raport poranny', 'Nic nie czeka na dziś.', 'notifications')]


def test_the_evening_names_what_was_left_on(client, box, heated):  # noqa: F811
    put(client, lamp(box, 'Hala', 'a'), lamp(box, 'Biuro', 'b'), lamp(box, 'Kompresor', 'k', kind='plug'), lamp(box, 'Szyld', 's', status=False))
    box.states.update(a=True)
    box.broken.add(('k', 'state'))
    heated.state.update(armed=True, st=4, target=18.0)
    show = lambda: client.post('/api/v1/reports/show', headers=HEAD, json={'ktory': 'wieczorny'}).json()['text']  # noqa: E731
    text = show()
    assert 'Włączone: Hala.' in text and 'Ogrzewanie włączone, do 18,0 °C.' in text and 'Nie znam stanu: Kompresor, Szyld.' in text
    heated.down = True
    assert 'Nie wiem, czy ogrzewanie jest wyłączone.' in show() and told(client) == []   # showing it sends nothing
    assert not any(action in ('on', 'off') for _, action in box.calls)


KNOWN = {'devices': {'Hala': False}, 'heating': {'online': True, 'on': False, 'target': 18.0}, 'gate': 'closed', 'tasks': [], 'today': '2026-12-11', 'problems': []}


def test_all_clear_only_when_everything_answered():
    assert report.evening(**KNOWN) == 'Sprawdzone: urządzenia i światła wyłączone, ogrzewanie wyłączone, brama zamknięta.'
    for change, text in (({'gate': 'open'}, 'Brama jest otwarta.'), ({'gate': 'unknown'}, 'Nie wiem, czy brama'), ({'gate': 'impulse'}, 'Nie wiem, czy brama'),
                         ({'devices': {'Hala': None}}, 'Nie znam stanu: Hala.')):
        said = report.evening(**{**KNOWN, **change})
        assert text in said and 'Sprawdzone' not in said
    assert report.evening(devices={}, heating=None, gate=None, tasks=[], today='x', problems=[]) == 'Nie mam podłączonych urządzeń do sprawdzenia.'


def test_the_morning_says_what_waits():
    tasks = [{'text': 'Zadzwonić do Kowalskiego', 'due': '2026-12-11'}, {'text': 'Kiedyś', 'due': ''}, {'text': 'Jutro', 'due': '2026-12-12'}]
    work = {'due_today': [1, 2], 'overdue': [1], 'ready': [], 'waiting_customer': [1] * 5, 'to_order': [1], 'partial': False}
    text = report.morning(workshop=work, tasks=tasks, today='2026-12-11', problems=['Na dysku zostało tylko 5 MB.'])
    assert text == ('AutoLogika: na dziś: 2 auta, po terminie: 1 auto, czeka na klienta: 5 aut, do zamówienia: 1 część. '
                    'Zadania na dziś: Zadzwonić do Kowalskiego. Na dysku zostało tylko 5 MB.')
    assert 'nie odpowiada' in report.morning(workshop=False, tasks=[], today='x', problems=[])
    long = report.short('słowo ' * 100)
    assert len(long) < 300 and long.endswith('Reszta w panelu.')


def test_the_brief_has_every_field_the_morning_uses():
    source = __import__('inspect').getsource(autologika.brief)
    assert all(f"'{key}'" in source for key in ('due_today', 'overdue', 'ready', 'waiting_customer', 'to_order', 'partial'))


def test_settings_are_checked(client):  # noqa: F811
    assert client.get(URL).status_code == 401 and client.post('/api/v1/reports/show', json={'ktory': 'poranny'}).status_code == 401
    for change in ({'time': '25:00'}, {'days': []}, {'days': ['xx']}, {'enabled': 'tak'}):
        assert setup(client, poranny=change).status_code == 422
    assert setup(client).json()['revision'] == 1 and setup(client).status_code == 409


@pytest.mark.parametrize('count, text', [(1, '1 auto'), (3, '3 auta'), (5, '5 aut'), (12, '12 aut'), (22, '22 auta')])
def test_polish_numbers(count, text):
    assert report.number(count, 'auto', 'auta', 'aut') == text
