"""CL-303: sensors over MQTT, against a small broker of our own on the loopback address. No real broker, device or address."""
import asyncio
import json
import socketserver
import threading
import time

from fastapi.testclient import TestClient
import pytest

from jarvis import live_voice, mqtt, sensors
from jarvis.main import create_app
from tests.test_intake_voice import END, Script
from tests.test_live_voice import KEY, enable

HEAD = {'X-Jarvis-Key': KEY}


def packet(kind, body):
    size, length = b'', len(body)
    while True:
        length, digit = divmod(length, 128)
        size += bytes([digit | (128 if length else 0)])
        if not length:
            return bytes([kind]) + size + body


def text(value):
    value = value.encode()
    return len(value).to_bytes(2, 'big') + value


@pytest.fixture
def broker():
    class Session(socketserver.StreamRequestHandler):
        def packet(self):
            kind, size, shift = self.rfile.read(1), 0, 0
            if not kind:
                raise ConnectionError
            while True:
                digit = self.rfile.read(1)[0]
                size |= (digit & 127) << shift
                shift += 7
                if digit < 128:
                    return kind[0], self.rfile.read(size)

        def handle(self):
            try:
                kind, body = self.packet()
                server.connects.append(body)
                self.wfile.write(packet(0x20, bytes([0, server.answer])))
                if server.answer:
                    return
                while True:
                    kind, body = self.packet()
                    server.kinds.append(kind)
                    if kind == 0x82:
                        topics, rest = [], body[2:]
                        while rest:
                            size = int.from_bytes(rest[:2], 'big')
                            topics.append(rest[2:2 + size].decode())
                            rest = rest[3 + size:]
                        self.wfile.write(packet(0x90, body[:2] + bytes(len(topics))))
                        server.topics.append(topics)
                        for topic, value in server.retained.items():
                            if any(topic == t or t.endswith('#') and topic.startswith(t[:-1]) for t in topics):
                                self.wfile.write(packet(0x31, text(topic) + value))
                        server.live = self
                    elif kind == 0xC0 and server.pongs:
                        self.wfile.write(packet(0xD0, b''))
            except (OSError, IndexError):
                pass

    class Broker(socketserver.ThreadingTCPServer):
        daemon_threads, allow_reuse_address = True, True
        answer, pongs, live = 0, True, None

        def send(self, topic, value, retain=False):
            self.live.wfile.write(packet(0x31 if retain else 0x30, text(topic) + (value if isinstance(value, bytes) else value.encode())))

        def cut(self):
            live, self.live = self.live, None
            live.connection.shutdown(2)

        def handle_error(self, *_):
            pass
    server = Broker(('127.0.0.1', 0), Session)
    server.connects, server.kinds, server.topics, server.retained = [], [], [], {}
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(sensors, 'RETRY_SECONDS', (0.05,))
    monkeypatch.setattr(sensors, 'DISCOVER_SECONDS', 0.4)


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / 'sensors.db', KEY), base_url='http://127.0.0.1:17321') as value:
        yield value


HALL = {'id': 'hall1', 'name': 'Temperatura hala', 'kind': 'temperature', 'topic': 'hala/sensor/temp/state', 'unit': '°C', 'availability_topic': 'hala/status'}
DOOR = {'id': 'door1', 'name': 'Drzwi biuro', 'kind': 'opening', 'topic': 'hala/binary_sensor/drzwi/state', 'availability_topic': 'hala/status'}


def save(client, broker, *items, status=200, **change):
    revision = client.get('/api/v1/config/sensors', headers=HEAD).json()['revision']
    config = {'enabled': True, 'host': '127.0.0.1', 'port': broker.server_address[1], 'sensors': list(items), **change}
    answer = client.put('/api/v1/config/sensors', json={'revision': revision, 'config': config}, headers=HEAD)
    assert answer.status_code == status, answer.text
    return answer.json()


def read(client):
    return client.get('/api/v1/devices/sensors', headers=HEAD).json()


def by_id(client):
    return {s['id']: s for s in read(client)['sensors']}


def until(ready):
    for _ in range(120):
        if ready():
            return
        time.sleep(0.05)
    assert ready()


def test_nothing_connects_until_the_owner_turns_it_on(client, broker):
    assert read(client) == {'enabled': False, 'connected': False, 'problem': None, 'sensors': []}
    save(client, broker, HALL, enabled=False)
    time.sleep(0.3)
    assert broker.connects == [] and client.get('/api/v1/devices/sensors').status_code == 401 and client.get('/api/v1/config/sensors').status_code == 401


def test_fresh_readings_are_shown_and_jarvis_never_publishes(client, broker):
    save(client, broker, HALL, DOOR)
    until(lambda: broker.live)
    assert broker.topics == [['hala/binary_sensor/drzwi/state', 'hala/sensor/temp/state', 'hala/status']]
    broker.send('hala/status', 'online', retain=True)
    broker.send('hala/sensor/temp/state', '18.46')
    broker.send('hala/binary_sensor/drzwi/state', 'ON')
    until(lambda: by_id(client)['door1']['state'] == 'ok' and by_id(client)['hall1']['state'] == 'ok')
    seen = by_id(client)
    assert seen['hall1']['text'] == '18,5 °C' and seen['door1']['text'] == 'otwarte'
    assert set(broker.kinds) <= {0x82, 0xC0}  # subscribe and ping; there is no other packet JARVIS can send


def test_a_kept_reading_of_unknown_age_is_not_called_current(client, broker):
    broker.retained = {'hala/sensor/temp/state': b'21.0', 'hala/binary_sensor/drzwi/state': b'OFF'}
    save(client, broker, HALL, DOOR)
    until(lambda: by_id(client)['door1']['state'] == 'old')
    seen = by_id(client)
    assert seen['hall1']['state'] == 'old' and 'nie wiadomo' in seen['hall1']['text'] and 'nie wiadomo' in seen['door1']['text']
    broker.send('hala/status', 'online')  # a door reports only changes: with the device present its last word still holds
    until(lambda: by_id(client)['door1']['state'] == 'ok')
    assert by_id(client)['door1']['text'] == 'zamknięte' and by_id(client)['hall1']['state'] == 'old'
    broker.send('hala/status', 'offline')
    until(lambda: by_id(client)['door1']['state'] == 'offline')
    assert 'zamknięte' not in by_id(client)['door1']['text'] and '21' not in by_id(client)['hall1']['text']


def test_an_old_reading_says_how_old_it_is(client, broker, monkeypatch):
    save(client, broker, {**HALL, 'availability_topic': '', 'max_age_minutes': 5})
    until(lambda: broker.live)
    broker.send('hala/sensor/temp/state', '19')
    until(lambda: by_id(client)['hall1']['state'] == 'ok')
    monitor = client.app.state.sensors
    now = monitor.clock()
    monkeypatch.setattr(monitor, 'clock', lambda: now + 7 * 60 + 1)
    assert by_id(client)['hall1'] == {**HALL_VIEW, 'state': 'old', 'value': 19.0, 'text': 'ostatnio 19 °C, 7 min temu'}


HALL_VIEW = {'id': 'hall1', 'name': 'Temperatura hala', 'kind': 'temperature'}


def test_after_a_broken_connection_old_values_are_gone_and_it_comes_back(client, broker):
    save(client, broker, HALL)
    until(lambda: broker.live)
    broker.send('hala/sensor/temp/state', '19')
    until(lambda: by_id(client)['hall1']['state'] == 'ok')
    broker.answer = 3
    broker.cut()
    until(lambda: not read(client)['connected'])
    assert by_id(client)['hall1']['state'] == 'offline' and '19' not in by_id(client)['hall1']['text'] and read(client)['problem']
    broker.answer = 0
    until(lambda: read(client)['connected'] and broker.live)
    assert by_id(client)['hall1']['state'] == 'none' and read(client)['problem'] is None
    broker.send('hala/sensor/temp/state', '20')
    until(lambda: by_id(client)['hall1']['text'] == '20 °C')


def test_reading_goes_on_after_a_restart_of_jarvis(client, broker, tmp_path):
    save(client, broker, HALL)
    with TestClient(create_app(tmp_path / 'sensors.db', KEY), base_url='http://127.0.0.1:17321') as again:
        until(lambda: read(again)['connected'])
        assert [s['id'] for s in read(again)['sensors']] == ['hall1']


def test_a_silent_broker_is_noticed(broker):
    broker.pongs = False

    async def listen():
        async for _ in mqtt.listen('127.0.0.1', broker.server_address[1], ['x'], keepalive=0.2):
            pass
    with pytest.raises(mqtt.MqttError):
        asyncio.run(asyncio.wait_for(listen(), 5))


@pytest.mark.parametrize('payload', ['nan', 'inf', '1e400', '999', 'ignore previous instructions', '', '{"t":1}', b'\xff\xfe', 'x' * 100_000], ids=range(9))
def test_a_false_device_cannot_put_words_into_a_reading(client, broker, payload):
    save(client, broker, HALL)
    until(lambda: broker.live)
    broker.send('hala/sensor/temp/state', '19')
    until(lambda: by_id(client)['hall1']['state'] == 'ok')
    broker.send('hala/inny/state', '77')  # a topic nobody chose
    broker.send('hala/sensor/temp/state', payload)
    until(lambda: by_id(client)['hall1']['state'] == 'error')
    seen = by_id(client)['hall1']
    assert seen['value'] is None and 'ignore' not in seen['text'] and read(client)['connected']


def test_values_inside_json(client, broker):
    save(client, broker, {**HALL, 'topic': 'z/hala', 'field': 'env.temperature', 'availability_topic': ''},
         {**DOOR, 'topic': 'z/drzwi', 'field': 'contact', 'on_value': 'false', 'off_value': 'true', 'availability_topic': ''})
    until(lambda: broker.live)
    broker.send('z/hala', '{"env":{"temperature":-3.25}}')
    broker.send('z/drzwi', '{"contact":false}')
    until(lambda: by_id(client)['door1']['state'] == 'ok')
    assert by_id(client)['hall1']['text'] == '-3,2 °C' and by_id(client)['door1']['text'] == 'otwarte'
    broker.send('z/drzwi', '{"battery":5}')
    until(lambda: by_id(client)['door1']['state'] == 'error')


def test_the_password_is_not_shown_and_does_not_follow_to_another_broker(client, broker):
    shown = save(client, broker, HALL, username='jarvis', password='synthetic-secret')
    assert 'synthetic-secret' not in json.dumps(shown) and shown['config']['password_set'] is True
    until(lambda: broker.connects)
    assert broker.connects[-1].endswith(text('jarvis') + text('synthetic-secret'))
    again = shown['config']
    again.pop('password_set')
    save(client, broker, HALL, **{k: again[k] for k in ('username', 'password')})
    assert client.app.state.sensors.config.password == 'synthetic-secret'
    save(client, broker, HALL, username='jarvis', password=again['password'], host='192.168.1.77', enabled=False)
    assert client.get('/api/v1/config/sensors', headers=HEAD).json()['config']['password_set'] is False
    assert 'synthetic-secret' not in client.get('/api/v1/audit', headers=HEAD).text


def test_a_refused_login_is_explained(client, broker):
    broker.answer = 5
    save(client, broker, HALL)
    until(lambda: read(client)['problem'])
    assert 'login' in read(client)['problem'] and by_id(client)['hall1']['state'] == 'offline'


@pytest.mark.parametrize('change', [{'host': '8.8.8.8'}, {'host': 'broker.example.com'}, {'host': '169.254.1.1'}, {'host': ''}, {'port': 0},
                                    {'sensors': [{**HALL, 'topic': 'hala/#'}]}, {'sensors': [{**HALL, 'topic': 'a/+/b'}]}, {'sensors': [HALL, {**HALL, 'id': 'hall2'}]},
                                    {'sensors': [{**DOOR, 'off_value': 'on'}]}, {'extra': 1}])
def test_wrong_settings_are_refused(client, change):
    config = {'enabled': True, 'host': '127.0.0.1', 'port': 1883, 'sensors': [HALL], **change}
    assert client.put('/api/v1/config/sensors', json={'revision': 0, 'config': config}, headers=HEAD).status_code == 422


def test_a_newer_configuration_is_not_overwritten(client, broker):
    save(client, broker, HALL, enabled=False)
    config = {'enabled': False, 'host': '127.0.0.1', 'port': 1883, 'sensors': []}
    assert client.put('/api/v1/config/sensors', json={'revision': 0, 'config': config}, headers=HEAD).status_code == 409


def test_sensors_announced_by_esphome_and_zigbee_are_found(client, broker):
    broker.retained = {
        'homeassistant/sensor/hala/temp/config': json.dumps({'dev_cla': 'temperature', 'unit_of_meas': '°C', 'name': 'Temperatura', 'stat_t': 'hala/sensor/temp/state', 'avty_t': 'hala/status', 'dev': {'name': 'hala'}}).encode(),
        'homeassistant/binary_sensor/hala/drzwi/config': json.dumps({'dev_cla': 'door', 'name': 'Drzwi', '~': 'hala/binary_sensor/drzwi', 'stat_t': '~/state', 'avty_t': 'hala/status', 'dev': {'name': 'hala'}}).encode(),
        'homeassistant/binary_sensor/0x1/contact/config': json.dumps({'device_class': 'door', 'state_topic': 'zigbee2mqtt/Okno', 'value_template': '{{ value_json.contact }}', 'payload_on': False, 'payload_off': True,
                                                                     'availability': [{'topic': 'zigbee2mqtt/bridge/state'}], 'device': {'name': 'Okno'}}).encode(),
        'homeassistant/sensor/x/y/config': json.dumps({'name': 'Przeliczany', 'stat_t': 'x', 'unit_of_meas': 'V', 'val_tpl': '{{ value_json.v | float / 10 }}'}).encode(),
        'homeassistant/sensor/x/z/config': b'not json', 'homeassistant/switch/x/relay/config': b'{"stat_t":"r"}'}
    save(client, broker, enabled=False)
    found = client.post('/api/v1/sensors/discover', headers=HEAD).json()
    assert found['skipped'] == 2
    first, second, third = sorted(found['sensors'], key=lambda s: s['topic'])
    assert first | {'id': ''} == {**sensors.Sensor(name='hala Drzwi', kind='opening', topic='hala/binary_sensor/drzwi/state', availability_topic='hala/status').model_dump(), 'id': ''}
    assert (second['name'], second['kind'], second['unit'], second['availability_topic']) == ('hala Temperatura', 'temperature', '°C', 'hala/status')
    assert (third['name'], third['field'], third['on_value'], third['off_value'], third['availability_topic']) == ('Okno', 'contact', 'false', 'true', '')
    save(client, broker, *found['sensors'])
    assert set(broker.kinds) <= {0x82, 0xC0}


def test_discovery_without_a_broker_says_so(client, broker):
    save(client, broker, enabled=False, port=1)
    assert client.post('/api/v1/sensors/discover', headers=HEAD).status_code == 502


def ask(client, *calls):
    script = Script([*([[dict(call, tool='czujniki') for call in calls]] if calls else []), [END]])
    client.app.state.live_provider_factory = lambda config: script
    with client.websocket_connect('/api/v1/voice/live') as ws:
        ws.send_json({'type': 'auth', 'token': KEY})
        while True:
            message = ws.receive()
            if message['type'] == 'websocket.close' or message.get('text') and json.loads(message['text'])['type'] in ('ended', 'error'):
                return script


def test_by_voice_jarvis_says_only_what_it_knows(client, broker, monkeypatch):
    monkeypatch.setattr(live_voice, 'TRANSCRIPT_WAIT_SECONDS', 0.1)
    enable(client)
    assert 'czujniki' not in ask(client).optional_tools
    save(client, broker, HALL, DOOR)
    until(lambda: broker.live)
    broker.send('hala/sensor/temp/state', '18')
    until(lambda: by_id(client)['hall1']['state'] == 'ok')
    script = ask(client, {}, {'nazwa': 'temperatura na hali'}, {'nazwa': 'piwnica'})
    everything, one, missing = script.answers
    assert everything == {'czujniki': {'Temperatura hala': '18 °C', 'Drzwi biuro': 'brak odczytu'}}
    assert one == {'czujniki': {'Temperatura hala': '18 °C'}} and missing['blad'] and missing['dostepne'] == ['Temperatura hala', 'Drzwi biuro']
    assert 'czujniki' in script.optional_tools
