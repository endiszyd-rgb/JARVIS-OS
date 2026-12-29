"""Workshop heating: the oil burner controller (ESP32) as a JARVIS device.

Split of responsibilities (owner decision 2026-12-01):

    ESP32 (palnik.local) — the burner automat, stays local and works without JARVIS:
        ignition sequence, flame supervision, temperature limits, pump/fan control, regulation to the
        workshop temperature with a ramp, hardware STB + pressure-switch loop. Faults are reset only on
        the burner's own panel. When JARVIS is gone it keeps the last setpoint.
    JARVIS (Raspberry Pi) — the brain and the panel:
        one heating panel for tablet/phone/PC, history and charts, schedule, voice ("Jarvis, ustaw
        warsztat na 19 stopni"), alarms (fault, lost contact) in the panel and in conversations.

Burner API used (firmware "API dla JARVIS-a"):
    GET  /api/state                         read-only, no token: state, temperatures, power, fault
    POST /api/heat  {"target","ramp","on"}  Bearer token; target 5–28 °C (workshop air), ramp minutes, on/off → 202
JARVIS cannot reset faults, change burner settings, Wi-Fi or run the pump test — the firmware refuses it too.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import asyncio
import ipaddress
import json
import re
import time
import uuid

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from . import host

SECRET_MASK = '••••••••'
TZ = ZoneInfo('Europe/Warsaw')
TARGET_MIN, TARGET_MAX = 5.0, 28.0      # firmware limits for the workshop air setpoint
MISSING = -999                          # firmware sends -999 for a missing/broken sensor
HISTORY_EVERY = 60                      # seconds between stored history points
HISTORY_DAYS = 30
EVENTS_KEEP = 500
CLOCK_PATIENCE = 120                    # every start waits a moment for the network time; longer is worth telling
DAYS = ('pn', 'wt', 'sr', 'cz', 'pt', 'so', 'nd')
DAY_NAMES = {'pn': 'poniedziałek', 'wt': 'wtorek', 'sr': 'środa', 'cz': 'czwartek', 'pt': 'piątek', 'so': 'sobota', 'nd': 'niedziela'}
# firmware state numbers (STATE_NAMES in main.cpp); the burner's own stName wins when present
STATES = {0: 'Zatrzymany', 1: 'Przedmuch', 2: 'Nagrzewanie misy', 3: 'Zapłon', 4: 'Praca', 5: 'Wygaszanie', 6: 'Awaria'}
FAULT_STATE = 6
RUNNING_STATES = (1, 2, 3, 4)


class ScheduleEntry(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:8], pattern=r'^[a-z0-9]{4,16}$')
    days: list[str] = Field(min_length=1, max_length=7)
    time: str = Field(pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    on: bool = True
    target: float = Field(default=18.0, ge=TARGET_MIN, le=TARGET_MAX)
    ramp: int | None = Field(default=None, ge=0, le=600, description='minutes to reach the target; None = burner setting')

    @field_validator('days')
    @classmethod
    def _days(cls, value):
        if any(day not in DAYS for day in value):
            raise ValueError('days: pn wt sr cz pt so nd')
        return [day for day in DAYS if day in value]


class BurnerConfig(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    enabled: bool = False
    name: str = Field(default='Palnik warsztatu', min_length=1, max_length=40)
    url: str = Field(default='http://palnik.local', max_length=120, description='Address of the burner controller in the workshop network')
    token: str = Field(default='', max_length=64, description='Token from the burner panel: Ustawienia → JARVIS i dostęp')
    poll_seconds: int = Field(default=10, ge=3, le=120)
    offline_alarm_seconds: int = Field(default=120, ge=30, le=3600)
    default_ramp: int | None = Field(default=None, ge=0, le=600)
    schedule_enabled: bool = False
    schedule: list[ScheduleEntry] = Field(default_factory=list, max_length=24)

    @field_validator('url')
    @classmethod
    def _url(cls, value):
        value = value.strip().rstrip('/')
        if not re.fullmatch(r'https?://[A-Za-z0-9.-]{1,100}(:\d{2,5})?', value):
            raise ValueError('expected http://palnik.local or http://192.168.x.x (no path, no login)')
        host = value.split('://', 1)[1].split(':')[0].lower()
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and not (address.is_private or address.is_loopback or address.is_link_local):
            raise ValueError('the burner must be in the workshop network (private address or .local name)')
        return value

    @field_validator('token')
    @classmethod
    def _token(cls, value):
        value = value.strip()
        if value and not re.fullmatch(r'[\x21-\x7e]{8,64}', value):
            raise ValueError('token: 8–64 visible characters, copied from the burner panel')
        return value

    @model_validator(mode='after')
    def _unique_ids(self):
        ids = [entry.id for entry in self.schedule]
        if len(ids) != len(set(ids)):
            raise ValueError('schedule entries need unique ids')
        return self

    def ready(self):
        missing = []
        if not self.url:
            missing.append('adres palnika')
        if not self.token:
            missing.append('token z panelu palnika (Ustawienia → JARVIS i dostęp)')
        return missing

    def masked(self):
        data = self.model_dump()
        data['token_set'] = bool(self.token)
        data['token'] = SECRET_MASK if self.token else ''
        return data


# ------------------------------------------------------------------------------------------------ storage

def install(c):
    c.execute('INSERT OR IGNORE INTO device_config VALUES(?,?,?,?)', ('burner', BurnerConfig().model_dump_json(), 0, time.time()))
    c.executescript('''
    CREATE TABLE IF NOT EXISTS burner_history(ts REAL PRIMARY KEY, room REAL, setpoint REAL, target REAL, bowl REAL, chamber REAL,
        power REAL, state INTEGER, flame INTEGER);
    CREATE TABLE IF NOT EXISTS burner_events(id TEXT PRIMARY KEY, ts REAL NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL,
        source TEXT NOT NULL DEFAULT '', acknowledged INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX IF NOT EXISTS burner_events_ts ON burner_events(ts);
    ''')


def load(c):
    row = c.execute("SELECT value,revision FROM device_config WHERE id='burner'").fetchone()
    if row is None:
        return BurnerConfig(), 0
    try:
        return BurnerConfig.model_validate(json.loads(row[0])), row[1]
    except (ValidationError, ValueError):
        return BurnerConfig(), row[1]


def save(c, incoming, expected_revision):
    stored, revision = load(c)
    if expected_revision != revision:
        raise HTTPException(409, 'Configuration changed; reload and retry')
    if not isinstance(incoming, dict):
        raise HTTPException(422, 'Invalid configuration')
    incoming = {key: value for key, value in incoming.items() if key != 'token_set'}
    if incoming.get('token') in (SECRET_MASK, None):
        incoming['token'] = stored.token
    try:
        config = BurnerConfig.model_validate(incoming)
    except ValidationError as exc:
        detail = '; '.join('.'.join(str(x) for x in e['loc']) + ': ' + e['msg'] for e in exc.errors()[:4])
        raise HTTPException(422, 'Invalid configuration: ' + detail) from None
    if config.enabled and config.ready():
        raise HTTPException(422, 'Uzupełnij przed włączeniem: ' + ', '.join(config.ready()))
    revision += 1
    c.execute("UPDATE device_config SET value=?,revision=?,updated=? WHERE id='burner'", (config.model_dump_json(), revision, time.time()))
    return config, revision


def add_event(c, kind, message, source='', now=None):
    now = now or time.time()
    event = {'id': uuid.uuid4().hex, 'ts': now, 'kind': kind, 'message': message[:300], 'source': source[:40], 'acknowledged': 0}
    c.execute('INSERT INTO burner_events VALUES(:id,:ts,:kind,:message,:source,:acknowledged)', event)
    c.execute('DELETE FROM burner_events WHERE id NOT IN (SELECT id FROM burner_events ORDER BY ts DESC LIMIT ?)', (EVENTS_KEEP,))
    return event


def events(c, limit=50):
    return [dict(r) for r in c.execute('SELECT * FROM burner_events ORDER BY ts DESC LIMIT ?', (limit,))]


def open_alarms(c):
    return [dict(r) for r in c.execute("SELECT * FROM burner_events WHERE kind IN ('awaria','brak_kontaktu') AND acknowledged=0 ORDER BY ts DESC LIMIT 5")]


ALARM_KINDS = ('awaria', 'brak_kontaktu')


def acknowledge(c, ident=None):
    """Hide alarms from the banner (the burner fault itself is reset only on the burner)."""
    if ident:
        return c.execute("UPDATE burner_events SET acknowledged=1 WHERE id=? AND kind IN ('awaria','brak_kontaktu')", (ident,)).rowcount
    return c.execute("UPDATE burner_events SET acknowledged=1 WHERE acknowledged=0 AND kind IN ('awaria','brak_kontaktu')").rowcount


def store_point(c, state, now=None):
    now = now or time.time()
    c.execute('INSERT OR REPLACE INTO burner_history VALUES(?,?,?,?,?,?,?,?,?)',
              (round(now), state['room'], state['setpoint'], state['target'], state['bowl'], state['chamber'],
               state['power'], state['state'], 1 if state['flame_on'] else 0))
    c.execute('DELETE FROM burner_history WHERE ts<?', (now - HISTORY_DAYS * 86400,))


def history(c, hours=24, now=None):
    now = now or time.time()
    rows = c.execute('SELECT * FROM burner_history WHERE ts>=? ORDER BY ts', (now - hours * 3600,)).fetchall()
    step = max(1, len(rows) // 720)          # at most ~720 points for the chart
    return [dict(r) for r in rows[::step]]


# ------------------------------------------------------------------------------------------------ the burner

def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return None if value <= MISSING + 0.5 else round(float(value), 1)


def normalize(raw):
    """Burner /api/state JSON → stable JARVIS fields (missing sensors as None)."""
    if not isinstance(raw, dict):
        raise ValueError('not an object')
    if 'st' not in raw:
        for key in ('state', 's'):
            if isinstance(raw.get(key), dict) and 'st' in raw[key]:
                raw = raw[key]
                break
    code = raw.get('st')
    if not isinstance(code, int) or isinstance(code, bool):
        raise ValueError('no burner state')
    fault = str(raw.get('fault') or '')[:160] if code == FAULT_STATE else ''
    return {
        'state': code,
        'state_name': str(raw.get('stName') or STATES.get(code, f'stan {code}'))[:40],
        'state_seconds': raw.get('stSec') if isinstance(raw.get('stSec'), int) else None,
        'running': code in RUNNING_STATES,
        'armed': bool(raw.get('armed')),
        'fault': fault or ('Awaria' if code == FAULT_STATE else ''),
        'room': _num(raw.get('room')),
        'room_external': bool(raw.get('roomExt')),
        'target': _num(raw.get('target')),
        'setpoint': _num(raw.get('sp')),
        'ramp_left': raw.get('rampLeft') if isinstance(raw.get('rampLeft'), (int, float)) and not isinstance(raw.get('rampLeft'), bool) else None,
        'set_by': str(raw.get('by') or '')[:16],
        'bowl': _num(raw.get('misa')),
        'chamber': _num(raw.get('kom')),
        'water': _num(raw.get('water')),
        'oil': _num(raw.get('oil')),
        'power': _num(raw.get('power')),
        'fan': _num(raw.get('fan')),
        'flow': _num(raw.get('flow')),
        'flame': raw.get('flame') if isinstance(raw.get('flame'), int) else None,
        'flame_on': bool(raw.get('flameOn')),
        'air_ok': bool(raw.get('press')),
        'stb_ok': bool(raw.get('stb')),
        'auto': bool(raw.get('auto')),
    }


async def read_state(config: BurnerConfig, transport=None):
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(4.0), transport=transport, follow_redirects=False) as client:
            response = await client.get(config.url + '/api/state')
    except httpx.HTTPError as exc:
        raise HTTPException(502, f'Palnik nie odpowiada ({config.url}): {type(exc).__name__}') from None
    if response.status_code != 200 or len(response.content) > 32768:
        raise HTTPException(502, f'Palnik odpowiedział błędem {response.status_code}')
    try:
        return normalize(response.json())
    except ValueError:
        raise HTTPException(502, 'Palnik zwrócił nieznany format stanu') from None


def check_target(target):
    if isinstance(target, bool) or not isinstance(target, (int, float)):
        raise HTTPException(422, 'Temperatura musi być liczbą')
    if not TARGET_MIN <= float(target) <= TARGET_MAX:
        raise HTTPException(422, f'Temperatura warsztatu: {TARGET_MIN:.0f}–{TARGET_MAX:.0f} °C')
    return round(float(target) * 2) / 2      # 0.5 °C steps


async def send_heat(config: BurnerConfig, on: bool, target=None, ramp=None, transport=None):
    """POST /api/heat. target in °C (workshop air), ramp in minutes; on=False switches heating off."""
    if not config.enabled or config.ready():
        raise HTTPException(503, 'Palnik nie jest skonfigurowany w JARVIS-ie')
    body = {'on': bool(on)}
    if on and target is not None:
        body['target'] = check_target(target)
    ramp = config.default_ramp if ramp is None else ramp
    if on and ramp is not None:
        if isinstance(ramp, bool) or not isinstance(ramp, int) or not 0 <= ramp <= 600:
            raise HTTPException(422, 'Czas dojścia: 0–600 minut')
        body['ramp'] = ramp
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(5.0), transport=transport, follow_redirects=False) as client:
            response = await client.post(config.url + '/api/heat', json=body, headers={'Authorization': 'Bearer ' + config.token})
    except httpx.HTTPError as exc:
        raise HTTPException(502, f'Palnik nie odpowiada ({config.url}): {type(exc).__name__}') from None
    if response.status_code in (401, 403):
        raise HTTPException(502, 'Palnik odrzucił token — wygeneruj go w panelu palnika (Ustawienia → JARVIS i dostęp) i wklej w JARVIS-ie')
    if response.status_code == 503:
        raise HTTPException(502, 'Palnik jest zajęty — spróbuj za chwilę')
    if response.status_code not in (200, 202):
        raise HTTPException(502, f'Palnik odpowiedział błędem {response.status_code}')
    return body


def describe(state):
    """One Polish sentence for voice and Siri."""
    if state is None:
        return 'Brak kontaktu z palnikiem.'
    parts = [f"Palnik: {state['state_name'].lower()}"]
    if state['fault']:
        parts[0] += f" — {state['fault']}. Awarię kasuje się na panelu palnika po ostygnięciu misy"
    if state['room'] is not None:
        parts.append(f"w warsztacie {state['room']:.1f} °C".replace('.', ','))
    if state['fault']:
        pass   # during a fault the setpoint and ramp do not matter
    elif state['target'] is not None and (state['armed'] or state['running']):
        target = f"zadana {state['target']:.1f} °C".replace('.', ',')
        if state['ramp_left']:
            target += f", dojście jeszcze ok. {round(state['ramp_left'])} min"
        parts.append(target)
    elif not state['armed'] and not state['running'] and not state['fault']:
        parts.append('ogrzewanie wyłączone')
    if state['running'] and state['power'] is not None:
        parts.append(f"moc {state['power']:.0f}%")
    return ', '.join(parts) + '.'


# ------------------------------------------------------------------------------------------------ schedule

def due_entries(config: BurnerConfig, now: datetime, applied: set, window=timedelta(minutes=3)):
    """Schedule entries whose time passed within `window` today and were not applied yet (key: date+id)."""
    if not config.enabled or not config.schedule_enabled:
        return []
    local = now.astimezone(TZ)
    today = DAYS[local.weekday()]
    found = []
    for entry in config.schedule:
        if today not in entry.days:
            continue
        hour, minute = map(int, entry.time.split(':'))
        moment = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        key = f'{local:%Y-%m-%d}:{entry.id}:{entry.time}'
        if moment <= local < moment + window and key not in applied:
            found.append((key, entry))
    return found


def next_entry(config: BurnerConfig, now: datetime):
    if not config.schedule_enabled or not config.schedule:
        return None
    local = now.astimezone(TZ)
    best = None
    for offset in range(8):
        day = local + timedelta(days=offset)
        for entry in config.schedule:
            if DAYS[day.weekday()] not in entry.days:
                continue
            hour, minute = map(int, entry.time.split(':'))
            moment = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if moment > local and (best is None or moment < best[0]):
                best = (moment, entry)
        if best:
            break
    if best is None:
        return None
    moment, entry = best
    return {'at': moment.isoformat(), 'day': DAY_NAMES[DAYS[moment.weekday()]], 'time': entry.time, 'on': entry.on,
            'target': entry.target if entry.on else None}


# ------------------------------------------------------------------------------------------------ monitor

class Monitor:
    """Polls the burner, keeps the latest state, stores history, raises alarms and runs the schedule.

    The burner works on its own: JARVIS being down or slow never stops heating or its safety logic.
    """

    def __init__(self, c_factory, audit, transport=None, clock=time.time, sleep=asyncio.sleep, clock_trusted=host.clock_trusted):
        self.db = c_factory
        self.audit = audit
        self.transport = transport
        self.clock = clock
        self.clock_trusted = clock_trusted
        self.clock_told = False
        self.clock_waiting = None  # since when, by a clock that never jumps
        self.sleep = sleep
        self.state = None
        self.last_ok = None
        self.last_error = ''
        self.offline_alarm = False
        self.last_point = 0.0
        self.applied = set()
        self.task = None
        self.wake = asyncio.Event()

    def snapshot(self, config: BurnerConfig):
        now = self.clock()
        stale = self.last_ok is None or now - self.last_ok > max(3 * config.poll_seconds, 30)
        with self.db() as c:
            alarms = open_alarms(c)
        return {'configured': config.enabled and not config.ready(), 'name': config.name, 'online': not stale and self.state is not None,
                'last_seen': self.last_ok, 'error': self.last_error, 'state': self.state, 'alarms': alarms,
                'summary': describe(self.state if not stale else None),
                'next_schedule': next_entry(config, datetime.fromtimestamp(now, TZ))}

    async def poll_once(self, config: BurnerConfig):
        now = self.clock()
        try:
            state = await read_state(config, self.transport)
        except HTTPException as exc:
            self.last_error = str(exc.detail)
            if not self.offline_alarm and self.last_ok is not None and now - self.last_ok >= config.offline_alarm_seconds:
                self.offline_alarm = True
                with self.db() as c:
                    add_event(c, 'brak_kontaktu', f'Brak kontaktu z palnikiem od {round((now - self.last_ok) / 60)} min '
                              '(palnik dalej pracuje sam według ostatniej nastawy)', now=now)
            return None
        previous = self.state
        self.state, self.last_ok, self.last_error = state, now, ''
        with self.db() as c:
            if self.offline_alarm:
                self.offline_alarm = False
                add_event(c, 'kontakt', 'Kontakt z palnikiem wrócił', now=now)
                c.execute("UPDATE burner_events SET acknowledged=1 WHERE kind='brak_kontaktu' AND acknowledged=0")
            if state['state'] == FAULT_STATE and (previous is None or previous['state'] != FAULT_STATE):
                add_event(c, 'awaria', 'Awaria palnika: ' + state['fault'], now=now)
                self.audit(c, 'burner.fault', {'fault': state['fault']})
            elif previous is not None and previous['state'] == FAULT_STATE and state['state'] != FAULT_STATE:
                add_event(c, 'awaria_skasowana', 'Awaria skasowana na panelu palnika', now=now)
                c.execute("UPDATE burner_events SET acknowledged=1 WHERE kind='awaria' AND acknowledged=0")
            if now - self.last_point >= HISTORY_EVERY:
                store_point(c, state, now)
                self.last_point = now
        return state

    async def run_schedule(self, config: BurnerConfig):
        if not self.clock_trusted():  # after a power cut the hour may be wrong by days: do not light a burner by it
            self.clock_waiting = self.clock_waiting or time.monotonic()
            if config.schedule_enabled and config.schedule and not self.clock_told and time.monotonic() - self.clock_waiting > CLOCK_PATIENCE:
                self.clock_told = True
                with self.db() as c:
                    add_event(c, 'zegar', 'Harmonogram czeka: zegar JARVIS-a nie jest jeszcze ustawiony z sieci', 'harmonogram')
            return
        self.clock_waiting = None
        if self.clock_told:
            self.clock_told = False
            with self.db() as c:
                add_event(c, 'zegar', 'Zegar ustawiony, harmonogram działa', 'harmonogram')
        now = datetime.fromtimestamp(self.clock(), TZ)
        for key, entry in due_entries(config, now, self.applied):
            self.applied.add(key)
            try:
                await send_heat(config, entry.on, entry.target if entry.on else None, entry.ramp, self.transport)
                message = (f'Harmonogram {entry.time}: ogrzewanie do {entry.target:.1f} °C'.replace('.', ',') if entry.on
                           else f'Harmonogram {entry.time}: ogrzewanie wyłączone')
                kind = 'harmonogram'
            except HTTPException as exc:
                message, kind = f'Harmonogram {entry.time} nie wykonany: {exc.detail}', 'blad'
            with self.db() as c:
                add_event(c, kind, message, 'harmonogram')
                self.audit(c, 'burner.schedule', {'entry': entry.id, 'on': entry.on, 'ok': kind == 'harmonogram'})
        today = f'{now:%Y-%m-%d}'
        self.applied = {key for key in self.applied if key.startswith(today)}

    async def loop(self, load_config):
        while True:
            config = load_config()
            if config.enabled and not config.ready():
                try:
                    await self.poll_once(config)
                    await self.run_schedule(config)
                except Exception as exc:  # noqa: BLE001 - the monitor must survive any single failure
                    self.last_error = f'{type(exc).__name__}'
                delay = config.poll_seconds
            else:
                self.state, self.last_ok = None, None
                delay = 30
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), delay)
            except asyncio.TimeoutError:
                pass

    def start(self, load_config):
        if self.task is None or self.task.done():
            self.task = asyncio.get_running_loop().create_task(self.loop(load_config))

    async def stop(self):
        if self.task is not None:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self.task = None
