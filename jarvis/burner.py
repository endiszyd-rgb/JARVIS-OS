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
import logging
import re
import time
import uuid

import httpx
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from . import host

log = logging.getLogger('jarvis.burner')

SECRET_MASK = '••••••••'
TZ = ZoneInfo('Europe/Warsaw')
TARGET_MIN, TARGET_MAX = 5.0, 28.0      # firmware limits for the workshop air setpoint
MISSING = -999                          # firmware sends -999 for a missing/broken sensor
HISTORY_EVERY = 60                      # seconds between stored history points
HISTORY_DAYS = 30
EVENTS_KEEP = 500
WINDOW = 180                            # seconds in which a scheduled start may still happen; switching off has no limit
TIMER_MIN, TIMER_MAX = 15, 720          # minutes of heating "for a while"
PAUSE_DAYS = 60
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


class Plan(BaseModel):
    """What JARVIS still has to do with the burner; survives a restart."""
    model_config = ConfigDict(extra='forbid')
    settled: float | None = None        # the schedule is done up to this moment
    until: float | None = None          # heating for a while ends here…; 0: a person switched off and it is not known to have worked
    after_on: bool = False              # …and then: off, or back to after_target
    after_target: float | None = None
    paused_until: float | None = None   # no scheduled start before this moment


class BurnerSilent(HTTPException):
    """No answer. ``unsure``: the command may have arrived all the same."""

    def __init__(self, detail, unsure):
        super().__init__(502, detail)
        self.unsure = unsure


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


def load_plan(c):
    row = c.execute("SELECT value FROM device_config WHERE id='burner_plan'").fetchone()
    try:
        return Plan.model_validate(json.loads(row[0])) if row else Plan()
    except (ValidationError, ValueError):
        return Plan()


def store_plan(c, plan):
    c.execute('INSERT INTO device_config VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value,revision=revision+1,updated=excluded.updated',
              ('burner_plan', plan.model_dump_json(), time.time()))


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
    if (config.enabled, config.schedule_enabled, config.schedule) != (stored.enabled, stored.schedule_enabled, stored.schedule):
        plan = load_plan(c)  # a new schedule starts from now; nothing of the old one is made up for
        store_plan(c, plan.model_copy(update={'settled': None}) if config.enabled else Plan(paused_until=plan.paused_until))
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
        raise BurnerSilent(f'Palnik nie odpowiada ({config.url}): {type(exc).__name__}', not isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))) from None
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

def passed_entries(config: BurnerConfig, since: float, now: float):
    """Schedule entries with since < moment <= now, oldest first: [(moment, entry)]. Looks back a week."""
    if not config.enabled or not config.schedule_enabled:
        return []
    local, found = datetime.fromtimestamp(now, TZ), []
    for offset in range(8):
        day = local - timedelta(days=offset)
        for entry in config.schedule:
            if DAYS[day.weekday()] in entry.days:
                hour, minute = map(int, entry.time.split(':'))
                moment = day.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()
                if since < moment <= now:
                    found.append((moment, entry))
    return sorted(found, key=lambda pair: (pair[0], not pair[1].on))  # at the same minute "off" is the last word


def next_entry(config: BurnerConfig, now: datetime, paused_until=None):
    if not config.schedule_enabled or not config.schedule:
        return None
    local = now.astimezone(TZ)
    best = None
    for offset in range(8 + (PAUSE_DAYS if paused_until is not None else 0)):
        day = local + timedelta(days=offset)
        for entry in config.schedule:
            if DAYS[day.weekday()] not in entry.days:
                continue
            hour, minute = map(int, entry.time.split(':'))
            moment = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if entry.on and paused_until is not None and moment.timestamp() < paused_until:
                continue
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
        self.failed = None         # the last thing that did not work, to tell about it once
        self.lock = asyncio.Lock()  # one command at a time, together with its plan
        self.on_alarm = None  # (title, message) → notification; must return at once
        self.task = None
        self.wake = asyncio.Event()

    def snapshot(self, config: BurnerConfig):
        now = self.clock()
        stale = self.last_ok is None or now - self.last_ok > max(3 * config.poll_seconds, 30)
        with self.db() as c:
            alarms, plan = open_alarms(c), load_plan(c)
        paused = plan.paused_until if plan.paused_until is not None and plan.paused_until > now else None
        return {'configured': config.enabled and not config.ready(), 'name': config.name, 'online': not stale and self.state is not None,
                'last_seen': self.last_ok, 'error': self.last_error, 'state': self.state, 'alarms': alarms,
                'summary': describe(self.state if not stale else None),
                'next_schedule': next_entry(config, datetime.fromtimestamp(now, TZ), paused), 'paused_until': paused,
                'timer': {'until': plan.until, 'after_target': plan.after_target if plan.after_on else None} if plan.until else None}

    def _alarm(self, title, message):
        if self.on_alarm is not None:
            try:
                self.on_alarm(title, message)
            except Exception as exc:  # noqa: BLE001 - a notification problem must not stop the monitor
                log.warning('Burner notification failed: %s', type(exc).__name__)

    async def poll_once(self, config: BurnerConfig):
        now = self.clock()
        try:
            state = await read_state(config, self.transport)
        except HTTPException as exc:
            self.last_error = str(exc.detail)
            if not self.offline_alarm and self.last_ok is not None and now - self.last_ok >= config.offline_alarm_seconds:
                self.offline_alarm = True
                message = (f'Brak kontaktu z palnikiem od {round((now - self.last_ok) / 60)} min '
                           '(palnik dalej pracuje sam według ostatniej nastawy)')
                with self.db() as c:
                    add_event(c, 'brak_kontaktu', message, now=now)
                self._alarm('Ogrzewanie: brak kontaktu', message)
            return None
        previous, fault = self.state, None
        self.state, self.last_ok, self.last_error = state, now, ''
        with self.db() as c:
            if self.offline_alarm:
                self.offline_alarm = False
                add_event(c, 'kontakt', 'Kontakt z palnikiem wrócił', now=now)
                c.execute("UPDATE burner_events SET acknowledged=1 WHERE kind='brak_kontaktu' AND acknowledged=0")
            if state['state'] == FAULT_STATE and (previous is None or previous['state'] != FAULT_STATE):
                add_event(c, 'awaria', 'Awaria palnika: ' + state['fault'], now=now)
                self.audit(c, 'burner.fault', {'fault': state['fault']})
                fault = 'Awaria palnika: ' + state['fault'] + '. Kasowanie tylko na panelu palnika.'
            elif previous is not None and previous['state'] == FAULT_STATE and state['state'] != FAULT_STATE:
                add_event(c, 'awaria_skasowana', 'Awaria skasowana na panelu palnika', now=now)
                c.execute("UPDATE burner_events SET acknowledged=1 WHERE kind='awaria' AND acknowledged=0")
            if now - self.last_point >= HISTORY_EVERY:
                store_point(c, state, now)
                self.last_point = now
        if fault:
            self._alarm('Awaria palnika', fault)
        return state

    def online(self, config, now):
        return self.state is not None and self.last_ok is not None and now - self.last_ok <= max(3 * config.poll_seconds, 30)

    def _store(self, plan):
        with self.db() as c:
            store_plan(c, plan)

    def plan(self):
        with self.db() as c:
            return load_plan(c)

    async def command(self, config: BurnerConfig, on, target=None, ramp=None, minutes=None, insist=False):
        """A command of a person. It replaces whatever the schedule has not done yet. With ``minutes`` the burner goes back
        afterwards to what it did before: off, or the earlier temperature. ``insist``: nobody stays to try again, so "off" is
        repeated also after a clear failure."""
        async with self.lock:
            if not config.enabled or config.ready():
                raise HTTPException(503, 'Palnik nie jest skonfigurowany w JARVIS-ie')
            now, trusted, old = self.clock(), self.clock_trusted(), self.plan()
            plan = Plan(settled=now if trusted else None, paused_until=old.paused_until)
            if on and minutes is not None:
                if isinstance(minutes, bool) or not isinstance(minutes, int) or not TIMER_MIN <= minutes <= TIMER_MAX:
                    raise HTTPException(422, f'Czas grzania: od {TIMER_MIN} minut do {TIMER_MAX // 60} godzin')
                if not trusted:
                    raise HTTPException(503, 'Zegar JARVIS-a nie jest jeszcze ustawiony z sieci, więc nie odmierzę czasu. Spróbuj za chwilę')
                if old.until is not None and now < old.until:
                    plan.after_on, plan.after_target = old.after_on, old.after_target
                else:
                    state = await read_state(config, self.transport)
                    plan.after_on = state['armed'] and not state['fault'] and state['target'] is not None
                    plan.after_target = check_target(min(TARGET_MAX, max(TARGET_MIN, state['target']))) if plan.after_on else None
                plan.until = now + minutes * 60
            # First: heating without the end written down could go on for days, and so could "off" lost by a restart half-way.
            self._store(plan if on else plan.model_copy(update={'until': 0.0}))
            try:
                sent = await send_heat(config, on, target, ramp, self.transport)
            except HTTPException as exc:
                if not getattr(exc, 'unsure', False) and (on or not insist):
                    self._store(old)
                raise  # otherwise nobody knows whether it arrived: what was written down stays
            if not on:
                self._store(plan)
            return sent, plan

    def pause(self, until):
        """No heating from the schedule before ``until`` (None: works again). Switching off still works."""
        plan = self.plan()
        plan.paused_until = until
        self._store(plan)

    async def run_schedule(self, config: BurnerConfig):
        if not self.clock_trusted():  # after a power cut the hour may be wrong by days: do not light a burner by it
            async with self.lock:
                if (plan := self.plan()).until == 0:  # "off" said by a person needs no clock
                    await self._timer(config, plan, self.clock())
            self.clock_waiting = self.clock_waiting or time.monotonic()
            waiting = config.schedule_enabled and config.schedule or self.plan().until is not None
            if waiting and not self.clock_told and time.monotonic() - self.clock_waiting > CLOCK_PATIENCE:
                self.clock_told = True
                with self.db() as c:
                    add_event(c, 'zegar', 'Harmonogram czeka: zegar JARVIS-a nie jest jeszcze ustawiony z sieci', 'harmonogram')
            return
        self.clock_waiting = None
        if self.clock_told:
            self.clock_told = False
            with self.db() as c:
                add_event(c, 'zegar', 'Zegar ustawiony, harmonogram działa', 'harmonogram')
        async with self.lock:
            now, plan = self.clock(), self.plan()
            if plan.settled is None or plan.settled > now:  # new schedule, or a time written down by a wrong clock
                plan.settled = now - WINDOW
                self._store(plan)
            if not await self._entry(config, plan, now):
                await self._timer(config, plan, now)

    def _tell(self, kind, message, now, audit=None):
        with self.db() as c:
            add_event(c, kind, message, 'harmonogram', now=now)
            if audit:
                self.audit(c, 'burner.schedule', audit)
        if kind == 'blad':
            self._alarm('Harmonogram ogrzewania', message)

    async def _entry(self, config, plan, now):
        """Do what the schedule asks for. True: something was due, also when it did not work and will be repeated."""
        passed = passed_entries(config, plan.settled, now)
        if not passed:
            return False
        due = [(moment, entry) for moment, entry in passed if not (entry.on and plan.paused_until is not None and moment < plan.paused_until)]
        if not due:
            plan.settled = passed[-1][0]
            self._store(plan)
            return False
        moment, entry = due[-1]  # the earlier ones no longer matter
        late = now - moment
        if plan.until is not None and now < plan.until:  # somebody asked for heat until an hour: his wish first
            plan.settled, plan.after_on, plan.after_target = moment, entry.on, entry.target if entry.on else None
            self._store(plan)
            self._tell('harmonogram', f'Harmonogram {entry.time} poczeka do końca grzania na czas', now)
            return True
        if entry.on and late >= WINDOW and any(not e.on for _, e in due):  # an earlier "off" never got through
            if not self.online(config, now):
                return False  # only with its state known can it be told whether the burner still heats since then
            if self.state['armed']:  # it does, and by now the schedule wants heat: correct it, nothing gets lit
                return await self._send_entry(config, plan, now, moment, entry, ' (palnik grzał dalej, bo wcześniejsze wyłączenie nie doszło)')
        if entry.on and late >= WINDOW:  # nobody expects a burner to light up at some other hour
            plan.settled = moment
            self._store(plan)
            self._tell('blad', f'Harmonogram {entry.time} pominięty: nie udało się włączyć ogrzewania o tej porze', now)
            return False
        return await self._send_entry(config, plan, now, moment, entry, ' z opóźnieniem' if late >= WINDOW else '')

    async def _send_entry(self, config, plan, now, moment, entry, remark):
        audit, late = {'entry': entry.id, 'on': entry.on}, now - moment
        if not (not entry.on and late >= WINDOW and self.online(config, now) and not self.state['armed'] and not self.state['running']):
            try:
                await send_heat(config, entry.on, entry.target if entry.on else None, entry.ramp, self.transport)
            except HTTPException as exc:
                if (moment, entry.id) != self.failed:  # told once, repeated with every poll
                    self.failed = (moment, entry.id)
                    self._tell('blad', f'Harmonogram {entry.time} nie wykonany: {exc.detail}. ' + ('Próbuję dalej.' if entry.on else 'Będę wyłączać do skutku.'),
                               now, {**audit, 'ok': False})
                return True
            message = f'Harmonogram {entry.time}: ogrzewanie do {entry.target:.1f} °C'.replace('.', ',') if entry.on else f'Harmonogram {entry.time}: ogrzewanie wyłączone'
            self._tell('harmonogram', message + remark, now, {**audit, 'ok': True})
        self._store(Plan(settled=moment, paused_until=plan.paused_until))
        return True

    async def _timer(self, config, plan, now):
        if plan.until is None or now < plan.until:
            return
        message = 'Koniec grzania na czas: ' + (f'z powrotem {plan.after_target:.1f} °C'.replace('.', ',') if plan.after_on else 'ogrzewanie wyłączone')
        if plan.until == 0:
            message = 'Ogrzewanie wyłączone (ponowione polecenie)'
        try:
            if plan.after_on:
                state = await read_state(config, self.transport)
                if state['armed']:
                    await send_heat(config, True, plan.after_target, None, self.transport)
                else:  # switched off on the burner meanwhile: going back must not light it again
                    message = 'Koniec grzania na czas: ogrzewanie było już wyłączone'
            else:
                await send_heat(config, False, transport=self.transport)
        except HTTPException as exc:
            if plan.until != self.failed:
                self.failed = plan.until
                self._tell('blad', f"{'Wyłączenie' if plan.until == 0 else 'Koniec grzania na czas'}: palnik nie przyjął polecenia. {exc.detail}. Próbuję do skutku.", now)
            return
        self._store(Plan(settled=plan.settled, paused_until=plan.paused_until))
        self._tell('harmonogram', message, now)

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
