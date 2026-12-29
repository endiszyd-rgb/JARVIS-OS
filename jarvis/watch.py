"""CL-504: JARVIS speaks up by himself: the gate stands open, something is on after hours, the Raspberry has a problem.

Every rule is off until the owner turns it on. JARVIS only tells, it never switches or closes anything. One lasting thing is
told once; it can be told again only after it was seen to be over. A reading that failed is neither "open" nor "closed": it
does not start, end or prolong anything. Durations use a clock that no time correction moves.
"""
import asyncio
from collections import namedtuple
from datetime import datetime
import json
import logging
import time

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import burner, host

log = logging.getLogger('jarvis.watch')
KEY = 'watch'
CHECK_SECONDS = 300          # a cloud gate has a monthly limit of queries
LATE_MINUTES = 10            # after hours: enough to lock up and leave
HOST_MINUTES = 10            # a short peak of temperature is not a problem
GAP_SECONDS = 3 * CHECK_SECONDS  # unknown for longer: what is seen next counts as new
GATE, LATE, HOST = 'brama', 'po_godzinach', 'komputer'
TITLES = {GATE: 'Brama', LATE: 'Po godzinach', HOST: 'Komputer JARVIS-a'}
HOUR = r'^([01]\d|2[0-3]):[0-5]\d$'

Fact = namedtuple('Fact', 'group true minutes text')  # true: True, False, or None when it could not be read


class Gate(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    enabled: bool = False
    minutes: int = Field(default=30, ge=10, le=600)


class Late(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    enabled: bool = False
    od: str = Field(default='20:00', pattern=HOUR)
    do: str = Field(default='06:00', pattern=HOUR)
    devices: list[str] | None = Field(default=None, max_length=40, description='None: every light')
    heating: bool = True

    @model_validator(mode='after')
    def _hours(self):
        if self.od == self.do:
            raise ValueError('początek i koniec muszą się różnić')
        return self

    def now(self, local):
        clock = f'{local:%H:%M}'
        return self.od <= clock < self.do if self.od < self.do else clock >= self.od or clock < self.do


class Host(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    enabled: bool = False


class Config(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    brama: Gate = Field(default_factory=Gate)
    po_godzinach: Late = Field(default_factory=Late)
    komputer: Host = Field(default_factory=Host)


def load(c):
    row = c.execute('SELECT value,revision FROM device_config WHERE id=?', (KEY,)).fetchone()
    if row is None:
        return Config(), 0
    try:
        return Config.model_validate_json(row[0]), row[1]
    except ValidationError:
        return Config(), row[1]


def save(c, incoming, expected_revision):
    if expected_revision != load(c)[1]:
        raise HTTPException(409, 'Configuration changed; reload and retry')
    try:
        config = Config.model_validate(incoming)
    except ValidationError as exc:
        raise HTTPException(422, '; '.join(e['msg'].removeprefix('Value error, ') for e in exc.errors()[:3])) from None
    c.execute('INSERT INTO device_config VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value,revision=revision+1,updated=excluded.updated',
              (KEY, json.dumps(config.model_dump()), time.time()))
    return config


def facts(config: Config, *, late, gate=None, devices=(), heating=None, problems=()):
    """{key: Fact}. ``late``: it is after hours now. ``gate``: its state, None when there is none or it is not watched.
    ``devices``: [(id, name, True/False/None)]; ``heating``: None or {'on': True/False/None, 'timer': bool}."""
    found = {}
    if config.brama.enabled and gate is not None:
        there = {'closed': False, 'open': True, 'opening': True, 'closing': True, 'stopped': True}.get(gate)
        minutes = min(config.brama.minutes, LATE_MINUTES) if late else config.brama.minutes
        warm = ' Ogrzewanie działa.' if heating and heating['on'] else ''
        # a gate open since the morning is told again after hours, when nobody should be there
        found['gate:late' if late else 'gate'] = Fact(GATE, there, minutes, ('Brama stoi w połowie.' if gate == 'stopped' else 'Brama jest otwarta.') + warm)
    if late:
        for ident, name, on in devices:
            found['device:' + ident] = Fact(LATE, on, LATE_MINUTES, name)
        if heating and config.po_godzinach.heating:  # heating for a while ends by itself
            found['heating'] = Fact(LATE, False if heating['timer'] else heating['on'], LATE_MINUTES, 'Ogrzewanie')
    if config.komputer.enabled:
        for text in problems:  # the same problem with a new number in it is not a new problem
            found['host:' + ''.join(ch for ch in text if not ch.isdigit())] = Fact(HOST, True, HOST_MINUTES, text)
    return found


class Track:
    def __init__(self, now):
        self.since = self.seen = now
        self.told = False


class Memory:
    """What lasts and since when. Kept only in memory: after a restart a thing that still lasts is told once more."""

    def __init__(self):
        self.tracks = {}

    def update(self, found, now):
        """→ [(group, text, keys)] to tell now. The text names everything of that group that lasts, not only the new thing,
        because on the phone it replaces the earlier message."""
        self.tracks = {key: track for key, track in self.tracks.items() if key in found and found[key].true is not False}
        ripe = {}
        for key, fact in found.items():
            if not fact.true:
                continue
            track = self.tracks.get(key)
            if track is None or now - track.seen > GAP_SECONDS and not track.told:
                track = self.tracks[key] = Track(now)
            track.seen = now
            if track.told or now - track.since >= fact.minutes * 60:
                ripe.setdefault(fact.group, []).append(key)
        return [(group, self._text(group, [found[key].text for key in keys]), keys) for group, keys in ripe.items()
                if not all(self.tracks[key].told for key in keys)]

    @staticmethod
    def _text(group, texts):
        return 'Nadal włączone: ' + ', '.join(texts) + '.' if group == LATE else ' '.join(texts)

    def told(self, keys):
        for key in keys:
            self.tracks[key].told = True


class Watcher:
    def __init__(self, look, store, send, sleep=asyncio.sleep, clock=time.time, steady=time.monotonic, clock_trusted=host.clock_trusted, available=lambda: True):
        """``look(late_now)`` → facts now, where ``late_now(config)`` says whether it is after hours; ``store(group, text)`` saves
        the notification, ``send(group, text)`` passes it to the phone and does not wait."""
        self.look, self.store, self.send, self.sleep, self.clock, self.steady = look, store, send, sleep, clock, steady
        self.clock_trusted, self.available, self.memory, self.task = clock_trusted, available, Memory(), None

    def late(self, config):
        """Without a set clock nobody knows whether it is evening."""
        return config.po_godzinach.enabled and self.clock_trusted() and config.po_godzinach.now(datetime.fromtimestamp(self.clock(), burner.TZ))

    async def tick(self):
        if not self.available():
            return
        found = await self.look(self.late)
        for group, text, keys in self.memory.update(found, self.steady()):
            await asyncio.to_thread(self.store, group, text)  # when it fails, it is tried again next time
            self.memory.told(keys)
            self.send(group, text)

    async def loop(self):
        while True:
            await self.sleep(CHECK_SECONDS)
            try:
                await self.tick()
            except Exception as exc:  # noqa: BLE001 - one failed look must not end the next ones
                log.warning('Watch failed: %s', type(exc).__name__)

    def start(self):
        self.task = asyncio.get_running_loop().create_task(self.loop())

    async def stop(self):
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
