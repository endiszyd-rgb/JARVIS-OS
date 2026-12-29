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


def test_schedule_runs_each_entry_once_in_its_window():
    config = burner.BurnerConfig(enabled=True, token=TOKEN, schedule_enabled=True, schedule=[
        burner.ScheduleEntry(id='rano', days=['pn', 'wt', 'sr', 'cz', 'pt'], time='06:30', target=18.0, ramp=60),
        burner.ScheduleEntry(id='wieczor', days=['pt'], time='17:00', on=False)])
    monday = datetime(2026, 12, 7, 6, 31, tzinfo=burner.TZ)
    applied = set()
    due = burner.due_entries(config, monday, applied)
    assert [entry.id for _, entry in due] == ['rano']
    applied.add(due[0][0])
    assert burner.due_entries(config, monday, applied) == []
    assert burner.due_entries(config, monday.replace(hour=6, minute=40), set()) == []          # outside the window: no late replay after a restart
    assert burner.due_entries(config, datetime(2026, 12, 6, 6, 31, tzinfo=burner.TZ), set()) == []   # Sunday
    friday = datetime(2026, 12, 11, 16, 0, tzinfo=burner.TZ)
    assert burner.next_entry(config, friday) == {'at': '2026-12-11T17:00:00+01:00', 'day': 'piątek', 'time': '17:00', 'on': False, 'target': None}
    with pytest.raises(ValueError):
        burner.ScheduleEntry(days=['nd', 'xx'], time='06:30')
    with pytest.raises(ValueError):
        burner.ScheduleEntry(days=['nd'], time='25:00')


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
