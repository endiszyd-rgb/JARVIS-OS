"""CL-303 part 2: when a sensor reading is worth a notification on the owner's phone. Off for every sensor until the owner sets it.

- told once, and again only after it was really over and not sooner than QUIET after the previous one;
- a temperature counts only while it is current. An open door or an alarm reports only changes, so its last word counts, and the message says how old it is;
- what is unknown neither starts nor ends anything, and time without a connection is not counted as time open;
- a sensor that went silent is told only when the owner asked for it, at most once in LOST_QUIET. A lost broker is one message, not one for every sensor;
  once it is back, every sensor has its usual time to report.
This is a convenience, not an alarm system: it needs JARVIS, the broker, the network and the phone to work.
"""
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ON_OFF = ('opening', 'motion', 'alarm')
CHECK_SECONDS = 10
QUIET = 15 * 60
LOST_QUIET = 6 * 3600   # a sensor that reports more rarely than its readings stay current must not send a message every time
LOST_AT_LEAST = 5       # minutes; restarting a broker or a router is not news
SLEPT = 120             # seconds without a check: the computer slept, so nothing is known about that time
MARGIN = {'temperature': 0.5, 'humidity': 2.0}   # how far back from the limit it has to come to be over


class Alert(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    enabled: bool = False
    low: float | None = Field(default=None, ge=-1e9, le=1e9)
    high: float | None = Field(default=None, ge=-1e9, le=1e9)
    minutes: int = Field(default=0, ge=0, le=1440)   # it has to last that long
    from_time: str = ''
    to_time: str = ''
    lost: bool = False

    @field_validator('from_time', 'to_time')
    @classmethod
    def _time(cls, value):
        if value and not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', value):
            raise ValueError('godzinę wpisz jako GG:MM')
        return value

    @model_validator(mode='after')
    def _whole(self):
        if bool(self.from_time) != bool(self.to_time) or self.from_time and self.from_time == self.to_time:
            raise ValueError('podaj obie godziny powiadomień, różne od siebie, albo żadnej')
        if self.low is not None and self.high is not None and self.low >= self.high:
            raise ValueError('dolna granica powiadomienia musi być niższa niż górna')
        return self

    def now(self, hour):
        text = f'{hour:%H:%M}'
        if not self.from_time:
            return True
        if self.from_time < self.to_time:
            return self.from_time <= text < self.to_time
        return text >= self.from_time or text < self.to_time


def _number(value):
    return f'{value:.2f}'.rstrip('0').rstrip('.').replace('.', ',')


class _State:
    def __init__(self, sensor, clock):
        self.sensor, self.well = sensor, clock
        self.since = self.told = self.told_at = None   # when it began; what was told; when
        self.lost, self.lost_at = None, None   # None, 'sensor' or 'broker': what was told about its silence; when


class Alerts:
    def __init__(self):
        self.states, self.last, self.broker_at = {}, None, None

    def check(self, sensors, connected, seen, clock, hour):
        """New notifications as (title, body, tag). ``seen(sensor)``: its view and its raw reading (value, arrived at, kept) or None."""
        if self.last is not None and clock - self.last > SLEPT:
            for state in self.states.values():
                state.since, state.well = None, clock
        self.last = clock
        before, self.states = self.states, {}
        news, silent = [], []
        for sensor in sensors:
            if not sensor.alert.enabled:
                continue
            state = before.get(sensor.id)
            if state is None or state.sensor != sensor:
                state = _State(sensor, clock)
            self.states[sensor.id] = state
            if connected and state.lost == 'broker':
                state.lost, state.well = None, clock
            view, reading = seen(sensor)
            text = self._limit(state, view, reading, clock, hour)
            if text:
                news.append((sensor.name, text, 'sensor-' + sensor.id))
            if self._silent(state, view, reading, clock):
                silent.append((state, view))
        if silent and not connected:
            if self.broker_at is None or clock - self.broker_at >= LOST_QUIET:
                self.broker_at = clock
                affected = [s for s in self.states.values() if s.sensor.alert.lost]   # also those whose own time has not run out yet
                for state in affected:
                    state.lost = 'broker'
                news.append(('Czujniki', 'Nie mam połączenia z brokerem. Nie wiem, co pokazują: ' + ', '.join(s.sensor.name for s in affected) + '.', 'sensors-broker'))
        else:
            for state, _ in silent:
                state.lost, state.lost_at = 'sensor', clock
            news += [(s.sensor.name, f"Brak aktualnego odczytu od {int((clock - s.well) // 60)} min: {view['text']}.", 'sensor-' + s.sensor.id) for s, view in silent]
        return news

    def _limit(self, state, view, reading, clock, hour):
        sensor, alert = state.sensor, state.sensor.alert
        if not alert.now(hour):
            state.since = state.told = None
            return None
        reason = self._reason(state, view, reading)
        if reason is None:   # unknown
            state.since = None
            return None
        if not reason:
            state.since = state.told = None
            return None
        if state.since is None:
            state.since = clock
        if state.told == reason or clock - state.since < alert.minutes * 60 or state.told_at is not None and clock - state.told_at < QUIET:
            return None
        state.told, state.told_at = reason, clock
        text = view['text'] if sensor.kind in ON_OFF else f"{view['text']}, {reason}"
        return text + '.' + (f' Trwa co najmniej {alert.minutes} min.' if alert.minutes and view['state'] == 'ok' else '')

    @staticmethod
    def _reason(state, view, reading):
        """Why to tell; '' when there is no reason; None when it is not known."""
        sensor, alert = state.sensor, state.sensor.alert
        if sensor.kind in ON_OFF:
            if view['state'] not in ('ok', 'old') or view['state'] == 'old' and reading[2] and sensor.kind == 'motion':
                return None
            return 'on' if view['value'] else ''
        if view['state'] != 'ok':
            return None
        value, unit, margin = view['value'], ' ' + (sensor.unit or {'temperature': '°C', 'humidity': '%'}.get(sensor.kind, '')), MARGIN.get(sensor.kind, 0)
        for limit, word, beyond in ((alert.low, 'poniżej', lambda a, b: a < b), (alert.high, 'powyżej', lambda a, b: a > b)):
            if limit is None:
                continue
            reason = f'{word} {_number(limit)}{unit}'.rstrip()
            slack = margin if state.told == reason else 0
            if beyond(value, limit + (slack if word == 'poniżej' else -slack)):
                return reason
        return ''

    @staticmethod
    def _silent(state, view, reading, clock):
        """True when the owner wants to know and there was no usable reading for longer than one stays current, and it was not told yet."""
        sensor = state.sensor
        if sensor.kind in ON_OFF:
            well = clock if view['state'] not in ('offline', 'error') else None
        else:
            well = reading[1] if view['state'] == 'ok' else None
        if well is not None:
            state.well, state.lost = max(state.well, well), None
            return False
        if not sensor.alert.lost or state.lost or state.lost_at is not None and clock - state.lost_at < LOST_QUIET:
            return False
        return clock - state.well >= max(LOST_AT_LEAST, sensor.max_age_minutes) * 60
