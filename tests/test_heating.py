"""Workshop heating (0.25.0): the burner ESP32 stays the automat, JARVIS is the panel, schedule, voice and alarms."""
import json
import sqlite3
from datetime import datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from jarvis import burner
from jarvis.main import create_app
from tests.test_phone_assistant import GOOGLE_KEY, ask, enable_live, gemini
from tests.test_voice_ask import KEY, OWNER, TAILSCALE, account_with_2fa, configure

TOKEN = 'palnik-token-1234567890'


class FakeBurner:
    """The burner firmware's /api/state and /api/heat (Bearer token, 202, target 5–28 °C)."""

    def __init__(self):
        self.state = {'st': 0, 'stName': 'STOP', 'stSec': 40, 'armed': False, 'auto': 1, 'water': -999, 'oil': 41.0, 'misa': 24.0,
                      'kom': 22.0, 'flame': 2, 'flameOn': False, 'press': False, 'stb': True, 'power': 0, 'flow': 0, 'fan': 0,
                      'fault': '', 'room': 14.2, 'roomExt': False, 'src': 1, 'target': 18.0, 'sp': 14.2, 'rampMin': 60,
                      'rampLeft': 0, 'by': 'panel'}
        self.commands = []
        self.down = False

    def __call__(self, request):
        if self.down:
            raise httpx.ConnectError('no route to host')
        if request.method == 'GET' and request.url.path == '/api/state':
            return httpx.Response(200, json=self.state)
        if request.method == 'POST' and request.url.path == '/api/heat':
            if request.headers.get('authorization') != 'Bearer ' + TOKEN:
                return httpx.Response(403, json={'blad': 'brak uprawnien'})
            body = json.loads(request.content)
            self.commands.append(body)
            if body.get('on'):
                self.state.update(armed=True, by='JARVIS', st=4, stName='PRACA', power=55, flameOn=True)
                if 'target' in body:
                    self.state.update(target=body['target'], rampLeft=body.get('ramp', 60))
            else:
                self.state.update(armed=False, st=5, stName='WYGASZANIE', power=0, by='JARVIS')
            return httpx.Response(202, json={'ok': True})
        return httpx.Response(404)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('JARVIS_REMOTE_ACCESS', 'true')
    app = create_app(tmp_path / 'heat.db', KEY)
    app.state.burner_autostart = False   # tests drive the monitor by hand
    fake = FakeBurner()
    app.state.burner_monitor.transport = httpx.MockTransport(fake)
    with TestClient(app, base_url='http://127.0.0.1:17321') as c:
        c.app_ref, c.fake, c.path = app, fake, tmp_path / 'heat.db'
        yield c


def connect(c, **extra):
    revision = c.get('/api/v1/config/burner', headers=OWNER).json()['revision']
    body = {'enabled': True, 'url': 'http://palnik.local', 'token': TOKEN, **extra}
    response = c.put('/api/v1/config/burner', headers=OWNER, json={'revision': revision, 'config': body})
    assert response.status_code == 200, response.text
    return response.json()


def poll(c):
    monitor = c.app_ref.state.burner_monitor
    return c.portal.call(monitor.poll_once, c.app_ref.state.burner_config())


def test_config_is_masked_validated_and_needs_a_token_before_enabling(client):
    data = client.get('/api/v1/config/burner', headers=OWNER).json()
    assert data['config']['enabled'] is False and data['config']['url'] == 'http://palnik.local'
    revision = data['revision']
    refused = client.put('/api/v1/config/burner', headers=OWNER, json={'revision': revision, 'config': {'enabled': True}})
    assert refused.status_code == 422 and 'token' in refused.json()['detail']
    for url in ('http://8.8.8.8', 'http://palnik.local/api', 'ftp://palnik.local', 'http://user:pw@palnik.local'):
        bad = client.put('/api/v1/config/burner', headers=OWNER, json={'revision': revision, 'config': {'url': url}})
        assert bad.status_code == 422, url
    saved = connect(client, url='http://192.168.1.50/')
    assert saved['config']['token'] == '••••••••' and saved['config']['token_set'] is True and saved['config']['url'] == 'http://192.168.1.50'
    again = client.put('/api/v1/config/burner', headers=OWNER, json={'revision': saved['revision'], 'config': {**saved['config'], 'poll_seconds': 15}})
    assert again.status_code == 200
    with sqlite3.connect(client.path) as db:
        stored = json.loads(db.execute("SELECT value FROM device_config WHERE id='burner'").fetchone()[0])
        assert stored['token'] == TOKEN and stored['poll_seconds'] == 15        # the mask never overwrites the token
        assert db.execute('PRAGMA user_version').fetchone()[0] == 19
        audit = [json.loads(r[0]) for r in db.execute("SELECT detail FROM audit WHERE event='burner.config_changed'")]
        assert audit and TOKEN not in json.dumps(audit)
    assert client.post('/api/v1/config/burner/test', headers=OWNER).json()['summary'].startswith('Palnik: stop')


def test_panel_reads_state_sets_temperature_and_switches_off(client):
    connect(client)
    overview = client.get('/api/v1/heating?refresh=true', headers=OWNER).json()
    assert overview['configured'] and overview['online'] and overview['state']['room'] == 14.2 and overview['state']['water'] is None
    assert overview['summary'] == 'Palnik: stop, w warsztacie 14,2 °C, ogrzewanie wyłączone.'
    sent = client.post('/api/v1/heating/heat', headers=OWNER, json={'on': True, 'target': 19.3, 'ramp': 45}).json()
    assert sent['sent'] == {'on': True, 'target': 19.5, 'ramp': 45} and sent['message'] == 'Ogrzewanie do 19,5 °C, dojście 45 min'
    assert client.fake.commands[-1] == {'on': True, 'target': 19.5, 'ramp': 45}
    poll(client)
    state = client.get('/api/v1/heating', headers=OWNER).json()
    assert state['state']['running'] and state['state']['target'] == 19.5 and 'zadana 19,5 °C' in state['summary']
    assert client.post('/api/v1/heating/heat', headers=OWNER, json={'on': False}).json()['message'] == 'Ogrzewanie wyłączone'
    assert client.fake.commands[-1] == {'on': False}
    for body in ({'on': True, 'target': 35}, {'on': True, 'target': 4}, {'on': True, 'ramp': 900}, {'on': 'yes'}):
        assert client.post('/api/v1/heating/heat', headers=OWNER, json=body).status_code == 422, body
    events = client.get('/api/v1/heating', headers=OWNER).json()['events']
    assert [e['message'] for e in events][:2] == ['Ogrzewanie wyłączone', 'Ogrzewanie do 19,5 °C, dojście 45 min']


def test_wrong_token_and_unreachable_burner_are_explained(client):
    connect(client)
    with sqlite3.connect(client.path) as db:
        stored = json.loads(db.execute("SELECT value FROM device_config WHERE id='burner'").fetchone()[0])
        stored['token'] = 'inny-token-12345678'
        db.execute("UPDATE device_config SET value=? WHERE id='burner'", (json.dumps(stored),))
    refused = client.post('/api/v1/heating/heat', headers=OWNER, json={'on': True, 'target': 18})
    assert refused.status_code == 502 and 'odrzucił token' in refused.json()['detail']
    client.fake.down = True
    down = client.post('/api/v1/config/burner/test', headers=OWNER)
    assert down.status_code == 502 and 'nie odpowiada' in down.json()['detail']


def test_fault_and_lost_contact_raise_alarms_and_reach_the_conversation(client):
    connect(client, offline_alarm_seconds=60)
    monitor = client.app_ref.state.burner_monitor
    clock = [1_800_000_000.0]
    monitor.clock = lambda: clock[0]
    poll(client)
    client.fake.state.update(st=6, stName='AWARIA', fault='Zanik płomienia', flameOn=False)
    poll(client)
    overview = client.get('/api/v1/heating', headers=OWNER).json()
    assert [a['message'] for a in overview['alarms']] == ['Awaria palnika: Zanik płomienia']
    assert overview['summary'].startswith('Palnik: awaria — Zanik płomienia. Awarię kasuje się na panelu palnika')
    poll(client)  # still in fault: no duplicate alarm
    assert len(client.get('/api/v1/heating', headers=OWNER).json()['alarms']) == 1
    client.fake.state.update(st=0, stName='STOP', fault='')
    poll(client)
    assert client.get('/api/v1/heating', headers=OWNER).json()['alarms'] == []   # reset on the burner closes the alarm

    client.fake.down = True
    clock[0] += 30; poll(client)
    assert client.get('/api/v1/heating', headers=OWNER).json()['alarms'] == []   # short gaps are normal Wi-Fi
    clock[0] += 40; poll(client)
    clock[0] += 40; poll(client)
    alarms = client.get('/api/v1/heating', headers=OWNER).json()
    assert [a['kind'] for a in alarms['alarms']] == ['brak_kontaktu'] and 'pracuje sam' in alarms['alarms'][0]['message']
    assert alarms['online'] is False and alarms['summary'] == 'Brak kontaktu z palnikiem.'
    client.fake.down = False
    clock[0] += 10; poll(client)
    after = client.get('/api/v1/heating', headers=OWNER).json()
    assert after['alarms'] == [] and after['events'][0]['message'] == 'Kontakt z palnikiem wrócił'
    client.fake.state.update(st=6, stName='AWARIA', fault='STB rozwarty – przegrzanie')
    poll(client)
    assert client.post('/api/v1/heating/alarms/ack', headers=OWNER).json() == {'acknowledged': 1}
    with sqlite3.connect(client.path) as db:
        assert db.execute("SELECT COUNT(*) FROM audit WHERE event='burner.fault'").fetchone()[0] == 2


def test_history_is_stored_once_a_minute_and_trimmed(client):
    connect(client)
    monitor = client.app_ref.state.burner_monitor
    clock = [1_800_000_000.0]
    monitor.clock = lambda: clock[0]
    for step in range(5):
        client.fake.state['room'] = 14.0 + step
        poll(client)
        clock[0] += 30
    points = client.get('/api/v1/heating/history?hours=1', headers=OWNER).json()['points']
    assert [p['room'] for p in points] == [14.0, 16.0, 18.0]
    with sqlite3.connect(client.path) as db:
        db.row_factory = sqlite3.Row
        burner.store_point(db, burner.normalize(client.fake.state), now=clock[0] + 31 * 86400)
        assert db.execute('SELECT COUNT(*) FROM burner_history').fetchone()[0] == 1


def test_passed_entries_and_the_next_one():
    config = burner.BurnerConfig(enabled=True, token=TOKEN, schedule_enabled=True, schedule=[
        burner.ScheduleEntry(id='rano', days=['pn', 'wt', 'sr', 'cz', 'pt'], time='06:30', target=18.0, ramp=60),
        burner.ScheduleEntry(id='wieczor', days=['pt'], time='17:00', on=False)])
    at = lambda *when: datetime(2026, 12, *when, tzinfo=burner.TZ)  # noqa: E731
    ids = lambda since, now: [entry.id for _, entry in burner.passed_entries(config, since.timestamp(), now.timestamp())]  # noqa: E731
    assert ids(at(7, 6, 29), at(7, 6, 31)) == ['rano'] and ids(at(7, 6, 30), at(7, 6, 31)) == []
    assert ids(at(11, 6, 0), at(13, 12, 0)) == ['rano', 'wieczor']            # Friday, asked on Sunday
    friday = at(11, 16, 0)
    assert burner.next_entry(config, friday) == {'at': '2026-12-11T17:00:00+01:00', 'day': 'piątek', 'time': '17:00', 'on': False, 'target': None}
    assert burner.next_entry(config, at(11, 18, 0), at(16, 0, 0).timestamp())['at'].startswith('2026-12-16T06:30')
    with pytest.raises(ValueError):
        burner.ScheduleEntry(days=['nd', 'xx'], time='06:30')
    with pytest.raises(ValueError):
        burner.ScheduleEntry(days=['nd'], time='25:00')


WEEK = [{'id': 'rano', 'days': ['pn', 'wt', 'sr', 'cz', 'pt'], 'time': '06:30', 'target': 18.0},
        {'id': 'wieczor', 'days': ['pn', 'wt', 'sr', 'cz', 'pt'], 'time': '17:00', 'on': False}]


class Day:
    """The monitor driven by hand through a week of December 2026 (the 11th is a Friday)."""

    def __init__(self, client, **config):
        self.client, self.now = client, 0.0
        connect(client, schedule_enabled=True, schedule=WEEK, **config)
        self.fresh()

    def fresh(self):
        """A new monitor, like after a restart."""
        old = self.client.app_ref.state.burner_monitor
        old.state = old.last_ok = old.failed = None
        old.clock = lambda: self.now

    def at(self, day, hour, minute=0):
        monitor, config = self.client.app_ref.state.burner_monitor, self.client.app_ref.state.burner_config()
        self.now = datetime(2026, 12, day, hour, minute, 5, tzinfo=burner.TZ).timestamp()
        self.client.portal.call(monitor.poll_once, config)
        self.client.portal.call(monitor.run_schedule, config)
        sent, self.client.fake.commands = self.client.fake.commands, []
        return sent

    def heat(self, **body):
        response = self.client.post('/api/v1/heating/heat', headers=OWNER, json={'on': True, 'target': 20, **body})
        self.client.fake.commands = []
        return response

    def messages(self):
        return [e['message'] for e in self.client.get('/api/v1/heating', headers=OWNER).json()['events']]


OFF, WARM = {'on': False}, {'on': True, 'target': 18.0}


def test_a_missed_switch_off_is_repeated_until_it_works(client):
    day = Day(client)
    assert day.at(11, 6, 30) == [WARM] and day.at(11, 6, 31) == []
    client.fake.down = True
    assert day.at(11, 17) == [] and day.at(11, 17, 1) == [] and day.at(11, 18) == []
    assert sum('17:00 nie wykonany' in m for m in day.messages()) == 1   # told once
    client.fake.down = False
    assert day.at(11, 19) == [OFF] and 'z opóźnieniem' in day.messages()[0] and day.at(11, 19, 1) == []


def test_a_restart_over_the_weekend_does_not_leave_the_burner_on(client):
    day = Day(client)
    day.at(11, 6, 30)
    day.fresh()
    assert day.at(12, 9) == [OFF]
    day.fresh()
    assert day.at(12, 10) == []
    assert day.at(14, 9) == [] and any('06:30 pominięty' in m for m in day.messages())   # starts are never made up for


def test_a_person_overrules_what_the_schedule_missed(client):
    day = Day(client)
    day.at(11, 6, 30)
    client.fake.down = True
    day.at(11, 17)
    client.fake.down = False
    day.now += 60
    assert day.heat().status_code == 200
    assert day.at(11, 17, 5) == [] and day.at(11, 23) == []


def test_heating_for_a_while_ends_with_what_was_before(client):
    day = Day(client)
    day.at(12, 10)
    message = day.heat(minutes=120).json()['message']
    assert message == 'Ogrzewanie do 20,0 °C, do 12:00, potem wyłączę'
    assert client.get('/api/v1/heating', headers=OWNER).json()['timer']['after_target'] is None
    assert day.at(12, 11, 59) == []
    client.fake.down = True
    day.fresh()
    assert day.at(12, 12, 1) == []
    client.fake.down = False
    assert day.at(12, 13) == [OFF] and day.at(12, 13, 1) == [] and client.get('/api/v1/heating', headers=OWNER).json()['timer'] is None
    day.at(14, 6, 30)
    day.at(14, 10)
    assert day.heat(minutes=60).json()['message'].endswith('do 11:00, potem z powrotem 18,0 °C')
    day.now += 600
    day.heat(minutes=60, target=22)   # longer and warmer: still back to the first one
    assert day.at(14, 11, 9) == [] and day.at(14, 11, 11) == [WARM]


def test_the_schedule_waits_for_the_end_of_heating_for_a_while(client):
    day = Day(client)
    day.at(14, 6, 30)
    day.at(14, 16)
    day.heat(minutes=180)
    assert day.at(14, 17) == [] and day.at(14, 18, 59) == [] and day.at(14, 19) == [OFF]


def test_going_back_does_not_light_a_burner_switched_off_by_hand(client):
    day = Day(client)
    day.at(14, 6, 30)
    day.heat(minutes=60)
    client.fake.state.update(armed=False, st=0, stName='STOP', by='panel')
    assert day.at(14, 7, 31) == [] and 'już wyłączone' in day.messages()[0]


def test_an_unsure_command_keeps_its_end_and_a_refused_one_the_old_plan(client):
    day = Day(client)
    day.at(12, 10)
    answer = client.fake.__call__
    def lost(request):
        response = answer(request)
        if request.method == 'POST':
            raise httpx.ReadTimeout('x')
        return response
    monitor = client.app_ref.state.burner_monitor
    monitor.transport = httpx.MockTransport(lost)
    assert day.heat(minutes=60).status_code == 502
    monitor.transport = httpx.MockTransport(client.fake)
    assert client.fake.state['armed'] and day.at(12, 11, 1) == [OFF]
    day.heat(minutes=60)
    before = monitor.plan()
    client.fake.down = True
    assert day.heat(minutes=30).status_code == 502 and day.heat().status_code == 502 and monitor.plan() == before
    for minutes in (5, 1000, '60'):
        assert day.heat(minutes=minutes).status_code == 422
    client.fake.down = False
    monitor.clock_trusted = lambda: False
    assert day.heat(minutes=30).status_code == 503 and day.heat().status_code == 200


def test_a_switch_off_lost_on_friday_is_settled_on_monday(client):
    day = Day(client)
    day.at(11, 10)
    day.heat(target=22)
    client.fake.down = True
    day.at(11, 17)
    assert day.at(14, 9) == [] and not any('pominięty' in m for m in day.messages())   # its state is not known yet
    client.fake.down = False
    assert day.at(14, 9, 1) == [WARM] and 'grzał dalej' in day.messages()[0] and day.at(14, 9, 2) == []   # by now heat is wanted
    client.fake.down = True
    day.at(14, 17)
    client.fake.down = False
    client.fake.state.update(armed=False, st=0)   # switched off on the burner itself
    assert day.at(15, 9) == [] and any('06:30 pominięty' in m for m in day.messages())


def test_an_unsure_switch_off_is_repeated(client):
    day = Day(client)
    day.at(12, 10)
    day.heat(minutes=600)
    monitor = client.app_ref.state.burner_monitor
    def lost(request):
        if request.method == 'POST':
            raise httpx.WriteTimeout('x')
        return client.fake(request)
    monitor.transport = httpx.MockTransport(lost)
    assert day.heat(on=False, target=None).status_code == 502
    assert day.at(12, 10, 1) == [] and client.get('/api/v1/heating', headers=OWNER).json()['timer'] is None
    monitor.transport = httpx.MockTransport(client.fake)
    monitor.clock_trusted = lambda: False   # restarted without the network: "off" does not wait for the time
    assert day.at(12, 10, 2) == [OFF] and 'ponowione' in day.messages()[0] and day.at(12, 20, 1) == []


def test_a_restart_in_the_middle_of_switching_off(client):
    day = Day(client)
    day.at(12, 10)
    day.heat(minutes=600)
    monitor = client.app_ref.state.burner_monitor
    class Killed(BaseException):
        pass
    def die(request):
        raise Killed
    monitor.transport = httpx.MockTransport(die)
    async def switch_off():
        with pytest.raises(Killed):
            await monitor.command(client.app_ref.state.burner_config(), False)
    client.portal.call(switch_off)
    monitor.transport = httpx.MockTransport(client.fake)
    day.fresh()
    assert day.at(12, 10, 1) == [OFF] and day.at(12, 10, 2) == []
    assert day.heat(on=False, target=None).status_code == 200 and monitor.plan().until is None   # a confirmed one is not repeated


def test_a_pause_skips_starts_but_not_switching_off(client):
    day = Day(client)
    day.at(10, 6, 30)
    pause = lambda value: client.put('/api/v1/heating/pause', headers=OWNER, json={'resume_on': value})  # noqa: E731
    assert pause('2026-12-15').json()['message'] == 'Harmonogram nie włączy ogrzewania do 15.12, wyłączanie działa'
    assert client.get('/api/v1/heating', headers=OWNER).json()['next_schedule']['on'] is False
    assert day.at(10, 17) == [OFF] and day.at(11, 6, 30) == [] and day.at(14, 6, 30) == [] and day.at(15, 6, 30) == [WARM]
    assert pause('2026-12-16').status_code == 200 and pause(None).status_code == 200 and day.at(16, 6, 30) == [WARM]
    for bad in ('2026-12-16', '2027-06-01', 'jutro'):
        assert pause(bad).status_code == 422
    assert client.put('/api/v1/heating/pause', json={'resume_on': None}).status_code == 401


def test_a_new_schedule_starts_from_now(client):
    day = Day(client)
    day.at(12, 10)
    day.heat()
    connect(client, schedule_enabled=True, schedule=[{'id': 'nowy', 'days': ['so'], 'time': '08:00', 'on': False}])
    assert day.at(12, 10, 5) == []


def test_schedule_in_the_monitor_sends_the_command(client):
    connect(client, schedule_enabled=True, schedule=[{'id': 'rano', 'days': ['pn'], 'time': '06:30', 'target': 18.5}])
    monitor = client.app_ref.state.burner_monitor
    monitor.clock = lambda: datetime(2026, 12, 7, 6, 30, 20, tzinfo=burner.TZ).timestamp()
    config = client.app_ref.state.burner_config()
    client.portal.call(monitor.run_schedule, config)
    client.portal.call(monitor.run_schedule, config)
    assert client.fake.commands == [{'on': True, 'target': 18.5}]
    overview = client.get('/api/v1/heating', headers=OWNER).json()
    assert overview['events'][0]['message'] == 'Harmonogram 06:30: ogrzewanie do 18,5 °C' and overview['schedule']['entries'][0]['id'] == 'rano'


def test_schedule_waits_for_the_right_time_after_a_power_cut(client, monkeypatch):
    connect(client, schedule_enabled=True, schedule=[{'id': 'rano', 'days': ['pn'], 'time': '06:30', 'target': 18.5}])
    monitor, trusted = client.app_ref.state.burner_monitor, [False]
    monitor.clock = lambda: datetime(2026, 12, 7, 6, 30, 20, tzinfo=burner.TZ).timestamp()
    monitor.clock_trusted = lambda: trusted[0]
    config = client.app_ref.state.burner_config()
    messages = lambda: [e['message'] for e in client.get('/api/v1/heating', headers=OWNER).json()['events']]  # noqa: E731
    client.portal.call(monitor.run_schedule, config)
    assert client.fake.commands == [] and messages() == []      # a normal start: nothing to tell yet
    monkeypatch.setattr(burner, 'CLOCK_PATIENCE', -1)
    client.portal.call(monitor.run_schedule, config)
    client.portal.call(monitor.run_schedule, config)
    assert client.fake.commands == [] and len(messages()) == 1 and 'zegar' in messages()[0]
    trusted[0] = True
    client.portal.call(monitor.run_schedule, config)
    assert client.fake.commands == [{'on': True, 'target': 18.5}]


def test_operator_can_heat_but_not_configure(client):
    connect(client)
    assert client.post('/api/v1/security/users', headers=OWNER, json={'username': 'mechanik', 'password': 'Mechanik-haslo-123!', 'role': 'operator'}).status_code == 201
    login = client.post('/api/v1/auth/login', json={'username': 'mechanik', 'password': 'Mechanik-haslo-123!'}).json()
    worker = {'X-Jarvis-Key': login['token']}
    assert client.get('/api/v1/heating', headers=worker).status_code == 200
    assert client.post('/api/v1/heating/heat', headers=worker, json={'on': True, 'target': 17}).status_code == 200
    assert client.get('/api/v1/config/burner', headers=worker).status_code == 403
    assert client.post('/api/v1/config/burner/test', headers=worker).status_code == 403
    assert client.get('/api/v1/heating', headers=OWNER).json()['events'][0]['source'].startswith('panel:')


def test_voice_tool_through_the_siri_assistant(client):
    enable_live(client)
    configure(client)
    connect(client)
    auth = account_with_2fa(client)
    key = client.post('/api/v1/auth/device-keys', headers=auth, json={'name': 'iPhone', 'assistant': True}).json()['token']
    google = gemini(
        [{'functionCall': {'id': 'h1', 'name': 'ogrzewanie', 'args': {'akcja': 'ustaw', 'temperatura': 19, 'czas_dojscia_min': 30.0}}}],
        [{'text': 'Ustawione, 19 stopni w pół godziny.'}],
        [{'functionCall': {'id': 'h2', 'name': 'ogrzewanie', 'args': {'akcja': 'ustaw', 'temperatura': 40}}}],
        [{'text': 'Maksymalnie 28 stopni.'}])
    client.app_ref.state.text_agent_transport = httpx.MockTransport(google)
    answer = ask(client, key, 'ustaw warsztat na 19 stopni w pół godziny').json()
    assert answer['speech'] == 'Ustawione, 19 stopni w pół godziny.' and answer['tools'] == ['ogrzewanie']
    assert client.fake.commands == [{'on': True, 'target': 19.0, 'ramp': 30}]
    result = google.bodies[1]['contents'][-1]['parts'][0]['functionResponse']['response']
    assert result['wykonano'].startswith('Ogrzewanie do 19,0 °C, dojście 30 min') and 'zadana 19,0 °C' in result['stan']
    ask(client, key, 'daj 40 stopni')
    refused = google.bodies[3]['contents'][-1]['parts'][0]['functionResponse']['response']
    assert '5–28 °C' in refused['blad'] and len(client.fake.commands) == 1
    names = [f['name'] for f in google.bodies[0]['tools'][0]['functionDeclarations']]
    assert 'ogrzewanie' in names


def test_voice_heats_for_a_while_and_pauses_the_schedule(client):
    enable_live(client)
    configure(client)
    connect(client, schedule_enabled=True, schedule=WEEK)
    client.app_ref.state.burner_monitor.clock = lambda: datetime(2026, 12, 12, 10, tzinfo=burner.TZ).timestamp()
    key = client.post('/api/v1/auth/device-keys', headers=account_with_2fa(client), json={'name': 'iPhone', 'assistant': True}).json()['token']
    call = lambda ident, **args: [{'functionCall': {'id': ident, 'name': 'ogrzewanie', 'args': args}}]  # noqa: E731
    google = gemini(call('a', akcja='ustaw', temperatura=20, na_ile_min=120.0), [{'text': 'Dobrze.'}],
                    call('b', akcja='wstrzymaj_harmonogram', wznow_od='2026-12-21'), [{'text': 'Dobrze.'}],
                    call('c', akcja='wstrzymaj_harmonogram'), [{'text': 'Od kiedy?'}])
    client.app_ref.state.text_agent_transport = httpx.MockTransport(google)
    said = lambda n: google.bodies[n]['contents'][-1]['parts'][0]['functionResponse']['response']  # noqa: E731
    ask(client, key, 'grzej do 20 przez dwie godziny')
    assert 'do 12:00, potem wyłączę' in said(1)['wykonano'] and said(1)['grzanie_na_czas_do'] == '12.12 12:00'
    ask(client, key, 'mamy wolne do poniedziałku')
    assert said(3)['wykonano'].startswith('Harmonogram nie włączy ogrzewania do 21.12')
    ask(client, key, 'wstrzymaj harmonogram')
    assert 'od którego dnia' in said(5)['blad']


def test_heating_disabled_by_default_and_needs_auth(client):
    assert client.get('/api/v1/heating').status_code == 401
    data = client.get('/api/v1/heating', headers=OWNER).json()
    assert data['configured'] is False and data['state'] is None
    refused = client.post('/api/v1/heating/heat', headers=OWNER, json={'on': True, 'target': 18})
    assert refused.status_code == 503 and client.fake.commands == []
    assert client.get('/api/v1/heating', headers={'X-Jarvis-Key': KEY, **TAILSCALE}).status_code == 403   # owner key never works remotely


def test_migration_from_schema_18_keeps_data_and_makes_a_backup(tmp_path):
    path = tmp_path / 'old.db'
    with TestClient(create_app(path, KEY)) as c:
        c.post('/api/v1/tasks', headers=OWNER, json={'text': 'Wymienić dyszę palnika'})
    with sqlite3.connect(path) as db:   # a 0.24.0 database: schema 18, no heating tables
        db.execute('DROP TABLE burner_history'); db.execute('DROP TABLE burner_events')
        db.execute("DELETE FROM device_config WHERE id='burner'"); db.execute('PRAGMA user_version=18')
    app = create_app(path, KEY)
    app.state.burner_autostart = False
    with TestClient(app) as c:
        assert c.get('/api/v1/heating', headers=OWNER).json()['configured'] is False
        assert [t['text'] for t in c.get('/api/v1/tasks', headers=OWNER).json()['tasks']] == ['Wymienić dyszę palnika']
    with sqlite3.connect(path) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 19
        assert {'burner_history', 'burner_events'} <= {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    backups = list((tmp_path / 'backups').glob('before-schema19-*.sqlite3'))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 18
