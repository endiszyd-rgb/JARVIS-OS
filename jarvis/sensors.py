"""CL-303: temperature, doors, motion and other sensors the owner picked from an MQTT broker (ESPHome, Zigbee2MQTT, Tasmota).

Read only: JARVIS subscribes and never publishes (see mqtt.py). Off until the owner turns it on. Rules:
- a reading is called current only when it arrived on this connection and is young enough. A door reports only changes, so its last
  word also holds while its own device says it is online;
- a message the broker had kept is of unknown age, and after a broken connection every earlier reading is forgotten;
- only the chosen topics count, and only a number in a sensible range or the agreed on/off word. Text from a device is never repeated.
The gate and the burner do not use these readings for anything. Notifications: sensor_alerts.py.
"""
import asyncio
from datetime import datetime
import ipaddress
import json
import logging
import math
import re
import time
from typing import Literal
import uuid
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from . import gate, mqtt, sensor_alerts, switches

log = logging.getLogger(__name__)

KEY = 'sensors'
TZ = ZoneInfo('Europe/Warsaw')
MAX_SENSORS = 60
RETRY_SECONDS = (2, 5, 15, 30, 60)
DISCOVER_SECONDS = 3
WORDS = {'opening': ('otwarte', 'zamknięte'), 'motion': ('wykryto ruch', 'brak ruchu'), 'alarm': ('alarm', 'bez alarmu')}
RANGE = {'temperature': (-60, 200), 'humidity': (0, 100), 'number': (-1e9, 1e9)}
KIND_WORDS = {'temperature': ('temperatura', 'stopni'), 'humidity': ('wilgotnosc',), 'opening': ('drzwi', 'okno'), 'motion': ('ruch',), 'alarm': ('alarm',), 'number': ()}
CLASSES = {'temperature': 'temperature', 'humidity': 'humidity', **dict.fromkeys(('door', 'window', 'garage_door', 'opening'), 'opening'),
           **dict.fromkeys(('motion', 'occupancy', 'presence'), 'motion'), **dict.fromkeys(('moisture', 'smoke', 'gas', 'carbon_monoxide', 'problem', 'safety', 'tamper'), 'alarm')}
PATH = r'^[A-Za-z0-9_\-]+(\.[A-Za-z0-9_\-]+){0,4}$'


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


def _topic(value):
    value = value.strip()
    if any(ch in value for ch in '#+\0') or any(ord(ch) < 32 for ch in value) or len(value.encode()) > 300:
        raise ValueError('temat MQTT nie może zawierać znaków # ani +')
    return value


class Sensor(Strict):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:8], pattern=r'^[a-z0-9]{4,16}$')
    name: str = Field(min_length=2, max_length=60)
    kind: Literal['temperature', 'humidity', 'opening', 'motion', 'alarm', 'number'] = 'temperature'
    topic: str = Field(min_length=1, max_length=300)
    field: str = Field(default='', max_length=120)   # where the value is when the message is JSON: "env.temperature"
    unit: str = Field(default='', max_length=12)
    on_value: str = Field(default='ON', min_length=1, max_length=40)
    off_value: str = Field(default='OFF', min_length=1, max_length=40)
    availability_topic: str = Field(default='', max_length=300)
    max_age_minutes: int = Field(default=30, ge=1, le=1440)
    alert: sensor_alerts.Alert = Field(default_factory=sensor_alerts.Alert)
    closing: bool = False   # a door, window or alarm named when the workshop is closed and in the evening report

    @field_validator('name')
    @classmethod
    def _name(cls, value):
        value = ' '.join(value.split())
        if not switches.words(value):
            raise ValueError('podaj nazwę')
        return value

    @field_validator('topic', 'availability_topic')
    @classmethod
    def _topics(cls, value):
        return _topic(value)

    @field_validator('field')
    @classmethod
    def _field(cls, value):
        if value and not re.fullmatch(PATH, value):
            raise ValueError('pole w JSON wpisz jako nazwę, np. temperature')
        return value

    @model_validator(mode='after')
    def _values(self):
        if not self.topic:
            raise ValueError('podaj temat MQTT')
        if self.on_value.strip().casefold() == self.off_value.strip().casefold():
            raise ValueError('oba stany czujnika mają tę samą wartość')
        if self.alert.enabled and self.kind not in WORDS and self.alert.low is None and self.alert.high is None:
            raise ValueError('podaj, przy jakiej wartości powiadomić')
        if self.alert.enabled and self.alert.lost and self.kind in WORDS and not self.availability_topic:   # it reports only changes: its silence is normal
            raise ValueError(f'{self.name}: wpisz temat dostępności albo wyłącz powiadomienie o braku odpowiedzi, bo bez niego JARVIS nie pozna, że czujnik zamilkł')
        return self


class Config(Strict):
    enabled: bool = False
    host: str = Field(default='', max_length=45)
    port: int = Field(default=1883, ge=1, le=65535)
    username: str = Field(default='', max_length=120)
    password: str = Field(default='', max_length=200)
    sensors: list[Sensor] = Field(default_factory=list, max_length=MAX_SENSORS)

    @field_validator('host')
    @classmethod
    def _host(cls, value):
        value = value.strip()
        if not value:
            return value
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            raise ValueError('wpisz adres IP brokera, np. 192.168.1.10') from None
        if not (address.is_loopback or address.is_private) or address.is_link_local or address.is_multicast or address.is_unspecified:
            raise ValueError('broker musi być w sieci warsztatu')
        return str(address)

    @model_validator(mode='after')
    def _whole(self):
        if self.enabled and not self.host:
            raise ValueError('podaj adres brokera')
        names = [' '.join(switches.words(s.name)) for s in self.sensors]
        if len(set(names)) != len(names) or len({s.id for s in self.sensors}) != len(self.sensors):
            raise ValueError('dwa czujniki mają tę samą nazwę')
        return self

    def masked(self):
        return {**self.model_dump(), 'password': gate.SECRET_MASK if self.password else '', 'password_set': bool(self.password)}


# --------------------------------------------------------------------------- storage

def load(c):
    row = c.execute('SELECT value,revision FROM device_config WHERE id=?', (KEY,)).fetchone()
    if row is None:
        return Config(), 0
    try:
        return Config.model_validate_json(row[0]), row[1]
    except ValidationError:
        return Config(), row[1]


def save(c, incoming, expected_revision):
    previous, revision = load(c)
    if expected_revision != revision:
        raise HTTPException(409, 'Configuration changed; reload and retry')
    incoming = {k: v for k, v in incoming.items() if k != 'password_set'}
    if incoming.get('password', '') in ('', gate.SECRET_MASK):  # kept only for the same user of the same broker
        same = all(incoming.get(k, default) == getattr(previous, k) for k, default in (('host', ''), ('port', 1883), ('username', '')))
        incoming['password'] = previous.password if same else ''
    try:
        config = Config.model_validate(incoming)
    except ValidationError as exc:
        raise HTTPException(422, '; '.join(e['msg'].removeprefix('Value error, ') for e in exc.errors()[:3])) from None
    c.execute('INSERT INTO device_config VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value,revision=revision+1,updated=excluded.updated',
              (KEY, config.model_dump_json(), time.time()))
    return config, revision + 1


# --------------------------------------------------------------------------- understanding a message

def _plain(payload, field=''):
    """The value as text, or None. JSON true and false are the words "true" and "false"."""
    try:
        text = payload.decode('utf-8').strip()
        if not field:
            return text
        value = json.loads(text)
        for name in field.split('.'):
            value = value[name]
    except (AttributeError, ValueError, KeyError, TypeError, RecursionError):
        return None
    return json.dumps(value) if isinstance(value, (bool, int, float)) else value.strip() if isinstance(value, str) else None


def understand(sensor, payload):
    """A number, True or False; None when this is not a reading of that kind."""
    text = _plain(payload, sensor.field)
    if text is None or len(text) > 60:
        return None
    if sensor.kind in WORDS:
        return {sensor.on_value.strip().casefold(): True, sensor.off_value.strip().casefold(): False}.get(text.casefold())
    try:
        value = float(text)
    except ValueError:
        return None
    low, high = RANGE[sensor.kind]
    if sensor.kind == 'temperature' and sensor.unit in ('°F', 'F', 'K'):
        low, high = -80, 500
    return value if math.isfinite(value) and low <= value <= high else None


def _online(payload):
    text = _plain(payload or b'')
    if text and text.startswith('{'):
        text = _plain(payload, 'state')
    return {'online': True, 'offline': False}.get((text or '').casefold())


def said(sensor, value):
    if sensor.kind in WORDS:
        return WORDS[sensor.kind][0 if value else 1]
    number = f'{value:.1f}'.removesuffix('.0')
    return (('0' if number == '-0' else number).replace('.', ',') + ' ' + (sensor.unit or {'temperature': '°C', 'humidity': '%'}.get(sensor.kind, ''))).strip()


def _ago(seconds):
    minutes = int(seconds // 60)
    return f'{minutes} min temu' if minutes < 120 else f'{minutes // 60} godz. temu'


class Closing:
    """Doors, windows and alarms on the way home, from their views. What is not current is never called closed."""
    def __init__(self, views):
        self.kinds = {v['kind'] for v in views}
        now = [v for v in views if v['state'] == 'ok']
        self.alarms, self.open = ([v['name'] for v in now if v['kind'] == kind and v['value']] for kind in ('alarm', 'opening'))
        self.unsure = {}   # what is known instead -> names
        for v in views:
            if v['state'] != 'ok':
                self.unsure.setdefault(v['text'], []).append(v['name'])

    def lines(self):
        said = [f"{title}: {', '.join(names)}." for title, names in (('Alarm', self.alarms), ('Otwarte', self.open)) if names]
        if self.unsure:
            said.append('Czujniki do sprawdzenia: ' + ', '.join(f"{', '.join(names)} ({text})" for text, names in self.unsure.items()) + '.')
        return said

    def clear(self):
        """What may be called checked when lines() is empty."""
        return [text for kind, text in (('opening', 'drzwi i okna zamknięte'), ('alarm', 'czujniki bez alarmu')) if kind in self.kinds]


# --------------------------------------------------------------------------- listening

class Monitor:
    def __init__(self, db, clock=time.monotonic, hour=lambda: datetime.now(TZ)):
        """``db()``: context manager with a connection."""
        self.db, self.clock, self.hour = db, clock, hour
        self.alerts, self.on_alert = sensor_alerts.Alerts(), None   # (title, body, tag) -> notification; must return at once
        self.config, self.connected, self.problem = Config(), False, None
        self.readings, self.available = {}, {}   # id -> (value or None, arrived at, kept by the broker); topic -> True, False or None
        self.task, self.watching, self.changed, self.saving = None, None, None, asyncio.Lock()

    async def start(self):
        """The settings are read before JARVIS is ready, not in the background: later nothing here touches the database."""
        self.changed = asyncio.Event()
        try:
            self.config = await asyncio.to_thread(self._load)
        except Exception:  # a broken database is reported elsewhere; JARVIS starts anyway
            self.problem = 'Nie udało się odczytać ustawień czujników.'
        self.task, self.watching = asyncio.create_task(self._run()), asyncio.create_task(self._watch())

    async def stop(self):
        if self.task is not None:
            self.task.cancel()
            self.watching.cancel()
            await asyncio.gather(self.task, self.watching, return_exceptions=True)

    def apply(self, config):
        """New settings: connect anew. Called in the event loop."""
        self.config, self.problem = config, None
        self._forget()
        if self.changed is not None:
            self.changed.set()

    def _forget(self):
        self.connected, self.readings, self.available = False, {}, {}

    def _load(self):
        with self.db() as c:
            return load(c)[0]

    async def _watch(self):
        """Time passes without messages too: a door stays open, a sensor goes silent."""
        while True:
            await asyncio.sleep(sensor_alerts.CHECK_SECONDS)
            self.check()

    def check(self):
        """Tell the owner what is worth it. A problem here must not stop the reading."""
        try:
            sensors = self.config.sensors if self.config.enabled else []
            for title, body, tag in self.alerts.check(sensors, self.connected, lambda s: (self.view(s), self.readings.get(s.id)), self.clock(), self.hour()):
                if self.on_alert is not None:
                    self.on_alert(title, body, tag)
        except Exception as exc:  # noqa: BLE001
            log.warning('Sensor notification failed: %s', type(exc).__name__)

    async def _run(self):
        failures = 0
        while True:
            self.changed.clear()
            config = self.config
            if not config.enabled or not config.sensors:
                await self.changed.wait()
                failures = 0
                continue
            session, changed = asyncio.create_task(self._session(config)), asyncio.create_task(self.changed.wait())
            try:
                await asyncio.wait((session, changed), return_when=asyncio.FIRST_COMPLETED)
            finally:
                worked = config is self.config and self.connected
                for task in (session, changed):
                    task.cancel()
                ended, _ = await asyncio.gather(session, changed, return_exceptions=True)
            if self.changed.is_set():
                failures = 0
                continue
            self._forget()
            self.problem = str(ended) if isinstance(ended, mqtt.MqttError) else 'Odczyt czujników został przerwany.'
            failures = 0 if worked else failures + 1
            try:
                await asyncio.wait_for(self.changed.wait(), RETRY_SECONDS[min(failures, len(RETRY_SECONDS) - 1)])
            except TimeoutError:
                pass

    async def _session(self, config):
        topics = sorted({t for s in config.sensors for t in (s.topic, s.availability_topic) if t})
        async for message in mqtt.listen(config.host, config.port, topics, username=config.username, password=config.password):
            if config is not self.config:
                return
            if message is None:
                self.connected, self.problem = True, None
                continue
            topic, payload, kept = message
            for sensor in config.sensors:
                if sensor.topic == topic:
                    self.readings[sensor.id] = (None if payload is None else understand(sensor, payload), self.clock(), kept)
                if sensor.availability_topic == topic:
                    self.available[topic] = _online(payload)
            self.check()

    # ------------------------------------------------------------------ what may be said

    def view(self, sensor):
        value, state, text = None, 'offline', 'brak połączenia z brokerem'
        online = self.available.get(sensor.availability_topic) if sensor.availability_topic else None
        reading = self.readings.get(sensor.id)
        if self.connected and online is False:
            text = 'czujnik nie odpowiada'
        elif self.connected and reading is None:
            state, text = 'none', 'brak odczytu'
        elif self.connected and reading[0] is None:
            state, text = 'error', 'czujnik podaje nieprawidłową wartość'
        elif self.connected:
            value, at, kept = reading
            age = self.clock() - at
            current = not kept and age <= sensor.max_age_minutes * 60 or sensor.kind in WORDS and online is True
            state = 'ok' if current else 'old'
            text = said(sensor, value) if current else f'ostatnio {said(sensor, value)}, ' + ('nie wiadomo kiedy' if kept else _ago(age))
        return {'id': sensor.id, 'name': sensor.name, 'kind': sensor.kind, 'state': state, 'value': value, 'text': text}

    def at_closing(self):
        """None when the owner picked no sensor for it."""
        views = [self.view(s) for s in self.config.sensors if s.closing and s.kind in ('opening', 'alarm')] if self.config.enabled else []
        return Closing(views) if views else None

    def snapshot(self):
        return {'enabled': self.config.enabled, 'connected': self.connected, 'problem': self.problem,
                'sensors': [self.view(s) for s in self.config.sensors] if self.config.enabled else []}


# --------------------------------------------------------------------------- finding sensors

SHORT = {'stat_t': 'state_topic', 'avty_t': 'availability_topic', 'avty': 'availability', 'dev_cla': 'device_class', 'unit_of_meas': 'unit_of_measurement', 'val_tpl': 'value_template',
         'pl_on': 'payload_on', 'pl_off': 'payload_off', 'pl_avail': 'payload_available', 'pl_not_avail': 'payload_not_available', 'dev': 'device', 'stat_cla': 'state_class'}
TEMPLATE = re.compile(r'\{\{\s*value_json((?:\.\w+|\[[\'"][\w-]+[\'"]\])+)\s*\}\}')


def announced(topic, payload):
    """The sensor a device described for Home Assistant, or None when JARVIS would not read it correctly."""
    try:
        data = json.loads(payload)
        data = {SHORT.get(key, key): value for key, value in data.items()}
        base = data.get('~') or ''
        whole = lambda t: base + t[1:] if t.startswith('~') else t[:-1] + base if t.endswith('~') else t
        binary = topic.split('/')[1] == 'binary_sensor'
        kind = CLASSES.get(data.get('device_class')) or (None if binary or not data.get('unit_of_measurement') else 'number')
        if kind is None or (kind in WORDS) is not binary:
            return None
        template, field = (data.get('value_template') or '').strip(), ''
        if template.replace(' ', '') not in ('', '{{value}}'):
            found = TEMPLATE.fullmatch(template)
            if not found:  # the device's number has to be recalculated; read as it is, it would be wrong
                return None
            field = '.'.join(re.findall(r'[\w-]+', found[1]))
        available = [a for a in ([data['availability_topic']] if data.get('availability_topic') else [a.get('topic', a.get('t')) for a in data.get('availability') or []])
                     if not a.endswith('/bridge/state')]  # the radio's own state says nothing about one sensor
        usual = str(data.get('payload_available', 'online')).casefold() == 'online' and str(data.get('payload_not_available', 'offline')).casefold() == 'offline'
        word = lambda value: json.dumps(value) if isinstance(value, bool) else str(value)
        device, own = (data.get('device') or {}).get('name') or '', data.get('name') or ''
        name = own if own.casefold().startswith(device.casefold()) else f'{device} {own}'
        return Sensor(name=' '.join(name.split())[:60], kind=kind, topic=whole(data['state_topic']), field=field, unit=data.get('unit_of_measurement') or '',
                      on_value=word(data.get('payload_on', 'ON')), off_value=word(data.get('payload_off', 'OFF')),
                      availability_topic=whole(available[0]) if len(available) == 1 and usual else '')
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError):
        return None


async def discover(config):
    """What announced itself on the broker. Nothing is saved: the owner picks."""
    if not config.host:
        raise HTTPException(409, 'Najpierw zapisz adres brokera.')
    found, skipped, ready = {}, set(), []

    async def collect():
        async for message in mqtt.listen(config.host, config.port, ['homeassistant/binary_sensor/#', 'homeassistant/sensor/#'], username=config.username, password=config.password):
            if message is None:
                limit.reschedule(asyncio.get_running_loop().time() + DISCOVER_SECONDS)  # counted from the subscription, not from connecting
                ready.append(True)
                continue
            if not message[0].endswith('/config') or message[1] == b'' or len(found) + len(skipped) >= 500:
                continue
            sensor = announced(message[0], message[1]) if message[1] else None
            if sensor is None:
                skipped.add(message[0])
            else:
                found[message[0]] = sensor
    try:
        async with asyncio.timeout(2 * mqtt.STEP_SECONDS) as limit:
            await collect()
    except TimeoutError:
        if not ready:
            raise HTTPException(502, 'Broker nie odpowiedział.') from None
    except mqtt.MqttError as exc:
        raise HTTPException(502, str(exc)) from None
    return {'sensors': [s.model_dump() for s in sorted(found.values(), key=lambda s: s.name.casefold())], 'skipped': len(skipped)}
