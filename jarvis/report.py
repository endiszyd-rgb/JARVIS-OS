"""CL-502: a short report in the morning (what waits today) and in the evening (what was left on or open).

It is stored among the notifications and sent to the owner's phone. Only what was really read is said: a device, a gate or
AutoLogika that did not answer is named as unknown, and "wszystko wyłączone" appears only when everything answered.
"""
import asyncio
from datetime import datetime, timedelta
import json
import logging
import time

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import burner, host

log = logging.getLogger('jarvis.report')
KEY, DONE = 'reports', 'reports_done'
MORNING, EVENING = 'poranny', 'wieczorny'
TITLES = {MORNING: 'Raport poranny', EVENING: 'Raport wieczorny'}
LATE = timedelta(hours=1)   # JARVIS was off at that time: an hour later the report is still useful, at night it is not
CHECK_SECONDS = 30
PUSH_LIMIT = 280


class Entry(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    enabled: bool = False
    time: str = Field(pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    days: list[str] = Field(default_factory=lambda: list(burner.DAYS[:5]), min_length=1, max_length=7)

    @field_validator('days')
    @classmethod
    def _days(cls, value):
        if any(day not in burner.DAYS for day in value):
            raise ValueError('dni: pn wt sr cz pt so nd')
        return [day for day in burner.DAYS if day in value]


class Config(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    poranny: Entry = Field(default_factory=lambda: Entry(time='07:30'))
    wieczorny: Entry = Field(default_factory=lambda: Entry(time='18:00'))


# --------------------------------------------------------------------------- storage

def _put(c, key, value):
    c.execute('INSERT INTO device_config VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value,revision=revision+1,updated=excluded.updated',
              (key, json.dumps(value), time.time()))


def load(c):
    row = c.execute('SELECT value,revision FROM device_config WHERE id=?', (KEY,)).fetchone()
    if row is None:
        return Config(), 0
    try:
        return Config.model_validate_json(row[0]), row[1]
    except ValidationError:
        return Config(), row[1]


def done(c):
    row = c.execute('SELECT value FROM device_config WHERE id=?', (DONE,)).fetchone()
    try:
        value = json.loads(row[0]) if row else {}
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}


def mark(c, kind, day):
    already = done(c)
    _put(c, DONE, {**already, kind: max(day, already.get(kind, ''))})  # never back: a new hour must not repeat today's report


def save(c, incoming, expected_revision, now):
    previous, revision = load(c)
    if expected_revision != revision:
        raise HTTPException(409, 'Configuration changed; reload and retry')
    try:
        config = Config.model_validate(incoming)
    except ValidationError as exc:
        raise HTTPException(422, '; '.join(e['msg'].removeprefix('Value error, ') for e in exc.errors()[:3])) from None
    _put(c, KEY, config.model_dump())
    local = now.astimezone(burner.TZ)
    for kind in (MORNING, EVENING):
        entry = getattr(config, kind)
        if entry != getattr(previous, kind):  # an hour that has just passed starts with its next day, not at this very moment
            mark(c, kind, f'{local if _moment(entry, local) <= local else local - timedelta(days=1):%Y-%m-%d}')
    return config


# --------------------------------------------------------------------------- when

def _moment(entry, local):
    hour, minute = map(int, entry.time.split(':'))
    return local.replace(hour=hour, minute=minute, second=0, microsecond=0)


def due(config: Config, already, now):
    """[(kind, day)]; ``day`` is the one the report belongs to, also when it is caught up after midnight."""
    local, found = now.astimezone(burner.TZ), []
    for kind in (MORNING, EVENING):
        entry = getattr(config, kind)
        for date in (local - timedelta(days=1), local):
            moment, day = _moment(entry, date), f'{date:%Y-%m-%d}'
            if entry.enabled and burner.DAYS[date.weekday()] in entry.days and already.get(kind, '') < day and moment <= local < moment + LATE:
                found.append((kind, day))
    return found


# --------------------------------------------------------------------------- what

def number(count, one, few, many):
    if count == 1:
        return f'1 {one}'
    return f'{count} {few if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14) else many}'


def _tasks(tasks, today):
    waiting = [t['text'] for t in tasks if t['due'] and t['due'] <= today]
    return [f"Zadania na dziś: {', '.join(waiting[:5])}{f' i {len(waiting) - 5} więcej' if len(waiting) > 5 else ''}."] if waiting else []


def morning(*, workshop, tasks, today, problems):
    """``workshop``: the AutoLogika brief, None when not connected, False when it did not answer."""
    lines = []
    if workshop is False:
        lines.append('AutoLogika nie odpowiada, nie znam dzisiejszych zleceń.')
    elif workshop:
        cars = lambda n: number(n, 'auto', 'auta', 'aut')  # noqa: E731
        parts = [f'{text}: {cars(len(workshop[key]))}' for key, text in (('due_today', 'na dziś'), ('overdue', 'po terminie'), ('ready', 'do odbioru'), ('waiting_customer', 'czeka na klienta')) if workshop[key]]
        if workshop['to_order']:
            parts.append('do zamówienia: ' + number(len(workshop['to_order']), 'część', 'części', 'części'))
        lines.append('AutoLogika: ' + (', '.join(parts) or 'nic pilnego') + '.' + (' Lista może być niepełna.' if workshop.get('partial') else ''))
    lines += _tasks(tasks, today) + list(problems)
    return ' '.join(lines) or 'Nic nie czeka na dziś.'


def evening(*, devices, heating, gate, tasks, today, problems, sensors=None):
    """``devices``: {name: True/False/None}; ``heating``: None when there is no burner, else {'online', 'on', 'target'};
    ``gate``: its state or None when there is no gate; ``sensors``: sensors.Closing or None."""
    on, unknown = [n for n, state in devices.items() if state], [n for n, state in devices.items() if state is None]
    left, unsure = [], []
    if gate is not None and gate != 'closed':
        text = {'open': 'Brama jest otwarta.', 'opening': 'Brama się otwiera.', 'closing': 'Brama się zamyka.', 'stopped': 'Brama stoi w połowie.'}.get(gate)
        (left if text else unsure).append(text or 'Nie wiem, czy brama jest zamknięta.')
    if on:
        left.append('Włączone: ' + ', '.join(on) + '.')
    if heating and heating['online'] and heating['on']:
        left.append('Ogrzewanie włączone' + (f", do {heating['target']:.1f} °C".replace('.', ',') if heating['target'] is not None else '') + '.')
    if heating and not heating['online']:
        unsure.append('Nie wiem, czy ogrzewanie jest wyłączone.')
    if unknown:
        unsure.append('Nie znam stanu: ' + ', '.join(unknown) + '.')
    known = [text for text, there in (('urządzenia i światła wyłączone', devices), ('ogrzewanie wyłączone', heating), ('brama zamknięta', gate)) if there]
    known += sensors.clear() if sensors else []
    lines = (sensors.lines() if sensors else []) + left + unsure
    if not lines:
        lines = [('Sprawdzone: ' + ', '.join(known) + '.') if known else 'Nie mam podłączonych urządzeń do sprawdzenia.']
    return ' '.join(lines + _tasks(tasks, today) + list(problems))


def short(text):
    """For the phone; the whole text is in the panel."""
    return text if len(text) <= PUSH_LIMIT else text[:PUSH_LIMIT].rsplit(' ', 1)[0] + '… Reszta w panelu.'


# --------------------------------------------------------------------------- runner

class Reporter:
    def __init__(self, c_factory, make, store, send, clock=time.time, sleep=asyncio.sleep, clock_trusted=host.clock_trusted, available=lambda: True):
        """``available()``: the database file is there; opening a missing one would create an empty database and hide the loss.
        ``make(kind)`` → text; ``store(c, kind, text)`` saves it in the transaction that marks the day as done; ``send(kind, text)``
        then passes it to the phone and does not wait for it."""
        self.db, self.make, self.store, self.send = c_factory, make, store, send
        self.clock, self.sleep, self.clock_trusted, self.available, self.task = clock, sleep, clock_trusted, available, None

    async def tick(self):
        if not self.clock_trusted() or not self.available():
            return
        now = datetime.fromtimestamp(self.clock(), burner.TZ)
        def read():
            with self.db() as c:
                return due(load(c)[0], done(c), now)
        for kind, day in await asyncio.to_thread(read):
            text = await self.make(kind)
            def finish():
                with self.db() as c:
                    c.execute('BEGIN IMMEDIATE')
                    if (kind, day) not in due(load(c)[0], done(c), now):
                        return False  # switched off or already sent meanwhile
                    mark(c, kind, day)
                    self.store(c, kind, text)
                    return True
            if await asyncio.to_thread(finish):
                self.send(kind, text)

    async def loop(self):
        while True:
            await self.sleep(CHECK_SECONDS)  # first: right after the start the database, network and devices may not be there yet
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001 - one failed report must not end the next ones
                log.warning('Report failed: %s', type(exc).__name__)

    def start(self):
        self.task = asyncio.get_running_loop().create_task(self.loop())

    async def stop(self):
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
