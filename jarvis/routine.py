"""CL-503: opening and closing the workshop in one command ("Jarvis, zamykamy warsztat").

Only things that already have their own rules are used, through those rules. The gate is never moved here: the answer says
how it stands, and moving it needs its own command and its own "tak". A device that asks before switching is left out and
named, and so is everything that failed: a list where something is missing would let the owner go home too early.
"""
import asyncio
import json
import time

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import burner

KEY = 'routines'
OPEN, CLOSE = 'otworz', 'zamknij'
PATIENCE = 18  # a voice tool has 25 s; what is still running then goes on and is named


class Opening(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    devices: list[str] | None = Field(default=None, max_length=40, description='None: every light')
    heat: bool = False
    target: float = Field(default=18.0, ge=burner.TARGET_MIN, le=burner.TARGET_MAX)


class Closing(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    devices: list[str] | None = Field(default=None, max_length=40, description='None: every light')
    heat_off: bool = True


class Config(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    otworz: Opening = Field(default_factory=Opening)
    zamknij: Closing = Field(default_factory=Closing)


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
        raise HTTPException(422, '; '.join(e['msg'] for e in exc.errors()[:3])) from None
    c.execute('INSERT INTO device_config VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value,revision=revision+1,updated=excluded.updated',
              (KEY, json.dumps(config.model_dump()), time.time()))
    return config


def chosen(part, devices):
    """Devices of this routine that still exist and are enabled."""
    active = [d for d in devices if d.enabled]
    return [d for d in active if (d.kind == 'light' if part.devices is None else d.id in part.devices)]


def gate_remark(closing, state):
    """What the owner should hear about the gate, or None when nothing is needed. ``state``: gate state name or None."""
    if state is None:
        return None
    if closing and state != 'closed':
        return {'open': 'Brama jest otwarta.', 'opening': 'Brama się otwiera.', 'closing': 'Brama się zamyka, sprawdź, czy się domknęła.',
                'stopped': 'Brama jest zatrzymana w połowie.'}.get(state, 'Nie wiem, czy brama jest zamknięta. Sprawdź ją.')
    return 'Brama jest zamknięta.' if state == 'closed' else None


async def gather(steps, running, patience=PATIENCE):
    """``steps``: [(name, coroutine)], each returns (text, ok). They run together and are never cut off half-way.
    Returns (done, problems) as texts in the order of ``steps``."""
    tasks = [(name, asyncio.ensure_future(step)) for name, step in steps]
    for _, task in tasks:
        running.add(task)
        task.add_done_callback(running.discard)
    if tasks:
        await asyncio.wait([task for _, task in tasks], timeout=patience)
    done, problems = [], []
    for name, task in tasks:
        if not task.done():
            problems.append(f'{name}: jeszcze nie odpowiada, sprawdź')
        elif task.cancelled() or task.exception() is not None:
            problems.append(f'{name}: nie udało się')
        else:
            text, ok = task.result()
            (done if ok else problems).append(text)
    return done, problems
