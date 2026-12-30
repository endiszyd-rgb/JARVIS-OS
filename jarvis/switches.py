"""CL-304: lights, sockets and computers the owner adds by name ("Jarvis, zgaś światło w biurze").

Every device has two states, on and off, and one of the gate's drivers underneath (Setti/Tuya on the LAN, a local HTTP
controller, Home Assistant), so there is one implementation of each protocol. Rules:
- the state said is the one the device answered; without a readable state JARVIS says only that the command was sent;
- one signal that toggles (a PC power button) is sent only after the state was read and is the opposite of the wanted one;
- the gate and the burner have their own rules, so their devices cannot be added here as plain switches.
"""
import asyncio
import re
import time
from typing import Literal
import unicodedata
import uuid

from fastapi import HTTPException
import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from . import gate, network

KEY = 'switches'
MAX_DEVICES = 40
KINDS = {'light': 'światło', 'plug': 'gniazdko', 'computer': 'komputer', 'other': 'urządzenie'}
KIND_WORDS = {'light': ('swiatlo', 'swiatla', 'lampa', 'oswietlenie'), 'plug': ('gniazdko', 'kontakt'), 'computer': ('komputer', 'pc'), 'other': ()}
LITTLE = {'w', 'we', 'na', 'przy', 'do', 'od', 'z', 'ze'}
SECRETS = {'http': 'password', 'tuya_local': 'local_key', 'home_assistant': 'token'}
TOGGLE_SETTLE_SECONDS = 20  # a PC needs time to start or shut down; a second press meanwhile would undo the first


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Http(Strict):
    on_url: str = Field(min_length=1, max_length=500)
    off_url: str = Field(default='', max_length=500)
    status_url: str = Field(default='', max_length=500)
    status_on_match: str = Field(default='', max_length=120)
    method: Literal['GET', 'POST'] = 'GET'
    username: str = Field(default='', max_length=120)
    password: str = Field(default='', max_length=200)

    @field_validator('on_url', 'off_url', 'status_url')
    @classmethod
    def _url(cls, value):
        if value:
            gate.split_url(value)
        return value

    @property
    def toggles(self):
        return bool(self.off_url) and _same_url(self.on_url) == _same_url(self.off_url)

    @model_validator(mode='after')
    def _toggle(self):
        if self.toggles and not (self.status_url and self.status_on_match):
            raise ValueError('ten sam adres włącza i wyłącza, więc potrzebny jest adres stanu i tekst oznaczający „włączone”')
        return self


class TuyaLocal(Strict):
    device_id: str = Field(min_length=1, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')
    local_key: str = Field(default='', max_length=64)
    address: str = Field(min_length=1, max_length=45)
    version: Literal['auto', '3.1', '3.3', '3.4', '3.5'] = 'auto'
    dp: int = Field(default=1, ge=1, le=255)

    @field_validator('address')
    @classmethod
    def _address(cls, value):
        return gate.private_lan_address(value)


class HomeAssistant(Strict):
    url: str = Field(default='', max_length=300)
    token: str = Field(default='', max_length=4096)
    entity_id: str = Field(max_length=120, pattern=r'^(light|switch|input_boolean)\.[a-z0-9_]+$')

    @field_validator('url')
    @classmethod
    def _url(cls, value):
        if value:
            network.validate_origin(value)
        return value.rstrip('/')


class Device(Strict):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:8], pattern=r'^[a-z0-9]{4,16}$')
    name: str = Field(min_length=2, max_length=60)
    kind: Literal['light', 'plug', 'computer', 'other'] = 'light'
    enabled: bool = True
    ask_on: bool = False
    ask_off: bool = False
    driver: Literal['http', 'tuya_local', 'home_assistant']
    http: Http | None = None
    tuya_local: TuyaLocal | None = None
    home_assistant: HomeAssistant | None = None

    @field_validator('name')
    @classmethod
    def _name(cls, value):
        value = ' '.join(value.split())
        if len(words(value)) == 0:
            raise ValueError('podaj nazwę')
        return value

    @model_validator(mode='after')
    def _section(self):
        if getattr(self, self.driver) is None:
            raise ValueError('uzupełnij dane połączenia')
        return self

    def asks(self, on):
        return self.ask_on if on else self.ask_off


class Config(Strict):
    devices: list[Device] = Field(default_factory=list, max_length=MAX_DEVICES)

    @model_validator(mode='after')
    def _unique(self):
        names = [' '.join(words(d.name)) for d in self.devices]
        if len(set(names)) != len(names) or len({d.id for d in self.devices}) != len(self.devices):
            raise ValueError('dwa urządzenia mają tę samą nazwę')
        commands = [command for d in self.devices for command in _commands(d)]
        if len(set(commands)) != len(commands):
            raise ValueError('to samo urządzenie jest na liście dwa razy pod różnymi nazwami')
        if set(commands) & {_same_url(d.http.status_url) for d in self.devices if d.http is not None and d.http.status_url}:
            raise ValueError('adres stanu jest taki sam jak adres polecenia, więc samo sprawdzanie stanu przełączałoby urządzenie')
        return self

    def masked(self):
        data = self.model_dump()
        for device in data['devices']:
            for section, name in SECRETS.items():
                if device[section]:
                    device[section][name + '_set'] = bool(device[section][name])
                    device[section][name] = gate.SECRET_MASK if device[section][name] else ''
        return data


def _same_url(url):
    parsed = httpx.URL(url)
    return (*_origin(url), parsed.path, tuple(sorted(parsed.params.multi_items())))


def _commands(device):
    """What the device is physically reached by; each entry belongs to one device only."""
    if device.driver == 'http':
        return {_same_url(url) for url in (device.http.on_url, device.http.off_url) if url}
    if device.driver == 'tuya_local':
        return {('tuya', device.tuya_local.device_id, device.tuya_local.dp)}
    return {('ha', device.home_assistant.url, device.home_assistant.entity_id)}


def words(text):
    text = unicodedata.normalize('NFD', str(text).lower().replace('ł', 'l'))
    return re.sub(r'[^a-z0-9 ]', '', re.sub(r'\s+', ' ', text)).split()


# --------------------------------------------------------------------------- storage

def load(c):
    row = c.execute('SELECT value,revision FROM device_config WHERE id=?', (KEY,)).fetchone()
    if row is None:
        return Config(), 0
    try:
        return Config.model_validate_json(row[0]), row[1]
    except ValidationError:
        return Config(), row[1]


def _keep_secrets(previous: Config, incoming):
    """A masked or empty secret keeps the stored one, but only for the same device at the same place: a changed address
    must not receive a password saved for another one."""
    old = {d.id: d for d in previous.devices}
    for device in incoming.get('devices') or [] if isinstance(incoming.get('devices'), list) else []:
        if not isinstance(device, dict):
            continue
        for section, name in SECRETS.items():
            block = device.get(section)
            if not isinstance(block, dict):
                continue
            block.pop(name + '_set', None)
            if block.get(name, '') in ('', gate.SECRET_MASK):
                stored = getattr(old.get(device.get('id')), section, None) if isinstance(device.get('id'), str) else None
                block[name] = getattr(stored, name) if stored is not None and _place(section, stored.model_dump()) == _place(section, block) else ''
    return incoming


def _origins(block):
    found = set()
    for name in ('on_url', 'off_url', 'status_url', 'open_url', 'close_url', 'stop_url'):
        if block.get(name):
            try:
                found.add(_origin(block[name]))
            except (ValueError, TypeError):
                found.add(str(block[name]))
    return found


def _origin(url):
    parsed = httpx.URL(url)
    return parsed.scheme, parsed.host.lower().rstrip('.'), parsed.port or {'http': 80, 'https': 443}.get(parsed.scheme)


def _place(section, block):
    if section == 'http':
        return _origins(block), block.get('username', '')
    if section == 'tuya_local':
        return block.get('device_id')
    return str(block.get('url') or '').rstrip('/')


def _targets(block):
    """(origin, path) of every address that may move something: a relay is the same one whatever the query says (``turn=on``,
    ``turn=toggle``). The switch's own state address counts too, because reading it is also a request to that relay."""
    return {(*_origin(block[name]), httpx.URL(block[name]).path) for name in ('on_url', 'off_url', 'status_url', 'open_url', 'close_url', 'stop_url')
            if block.get(name) and (name != 'status_url' or 'on_url' in block)}


def reserved(device: Device, gate_config, burner_config):
    """Which device with its own safety rules this one really is, or None."""
    if device.driver == 'http':
        if gate_config.http is not None and _targets(gate_config.http.model_dump()) & _targets(device.http.model_dump()):
            return 'brama'
        if burner_config.url and _origin(burner_config.url)[1] in {target[1] for target in _targets(device.http.model_dump())}:
            return 'palnik'
    if device.driver == 'tuya_local':
        ids = {s.device_id for s in (gate_config.tuya, gate_config.tuya_local) if s is not None}
        if device.tuya_local.device_id in ids or gate_config.tuya_local is not None and device.tuya_local.address == gate_config.tuya_local.address:
            return 'brama'
    if device.driver == 'home_assistant' and gate_config.home_assistant is not None and device.home_assistant.entity_id == gate_config.home_assistant.entity_id:
        return 'brama'
    return None


def check(config: Config, gate_config, burner_config):
    """Called when saving and again before every command and state reading: the gate may have been moved to this device later."""
    for device in config.devices:
        what = reserved(device, gate_config, burner_config)
        if what:
            raise HTTPException(422, f'„{device.name}” to {what}, a to urządzenie ma własne ustawienia i zabezpieczenia. Nie można go używać jako zwykłego włącznika.')


def save(c, incoming, expected_revision, gate_config, burner_config):
    previous, revision = load(c)
    if expected_revision != revision:
        raise HTTPException(409, 'Configuration changed; reload and retry')
    try:
        config = Config.model_validate(_keep_secrets(previous, incoming))
    except ValidationError as exc:
        raise HTTPException(422, '; '.join(e['msg'].removeprefix('Value error, ') for e in exc.errors()[:3])) from None
    check(config, gate_config, burner_config)
    c.execute('INSERT INTO device_config VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value,revision=revision+1,updated=excluded.updated',
              (KEY, config.model_dump_json(), time.time()))
    return config, c.execute('SELECT revision FROM device_config WHERE id=?', (KEY,)).fetchone()[0]


# --------------------------------------------------------------------------- finding by name

def find(config: Config, phrase):
    return find_named([d for d in config.devices if d.enabled], phrase, KIND_WORDS)


def find_named(active, phrase, kind_words):
    """Devices the phrase can mean: the exact name, otherwise every word of the phrase in the name. Never a guess."""
    wanted = words(phrase)
    exact = [d for d in active if words(d.name) == wanted]
    wanted = [w for w in wanted if w not in LITTLE]
    if exact or not wanted:
        return exact
    for kinds in (False, True):  # "komputer" is first the one called so, only then any computer
        for same in (str.__eq__, _same_word):  # "biuro" is Biuro even when there is also Biurko
            found = [d for d in active if all(any(same(w, own) for own in words(d.name) + list(kind_words[d.kind] if kinds else ())) for w in wanted)]
            if found:
                return found
    return []


def _same_word(said, own):
    """Polish endings differ ("lampę", "lampa"; "biurze", "biuro"): a common beginning is enough."""
    if said == own:
        return True
    common = 0
    for a, b in zip(said, own):
        if a != b:
            break
        common += 1
    return common >= 3 and common >= max(len(said), len(own)) - 3 and common >= min(len(said), len(own)) - 1


# --------------------------------------------------------------------------- commands

def driver(device: Device):
    """The gate's implementation of the protocol: "open" is on, "close" is off."""
    if device.driver == 'http':
        h = device.http
        section = gate.HttpDriver(open_url=h.on_url, close_url=h.off_url, status_url=h.status_url, status_open_match=h.status_on_match,
                                  method=h.method, username=h.username, password=h.password)
        engine = gate.Http(gate.GateConfig(driver='http', http=section))
        engine.networks = network.LAN
        return engine
    if device.driver == 'tuya_local':
        t = device.tuya_local
        section = gate.TuyaLocalDriver(device_id=t.device_id, local_key=t.local_key, address=t.address, version=t.version,
                                       open_dp=t.dp, open_value=True, close_dp=t.dp, close_value=False, status_dp=t.dp)
        return gate.TuyaLocal(gate.GateConfig(driver='tuya_local', tuya_local=section))
    h = device.home_assistant
    section = gate.HomeAssistantDriver.model_construct(url=h.url, token=h.token, entity_id=h.entity_id, open_service='homeassistant.turn_on',
                                                       close_service='homeassistant.turn_off', stop_service='')
    engine = gate.HomeAssistant(gate.GateConfig.model_construct(driver='home_assistant', pulse=False, home_assistant=section))
    engine.networks = network.LAN if h.url else None
    return engine


class Controller:
    def __init__(self, make=driver, clock=time.monotonic):
        self.make, self.clock = make, clock
        self.locks, self.toggled = {}, {}

    async def _read(self, engine):
        state = (await engine.status({'state': 'unknown'})).get('state')
        return {'open': True, 'closed': False}.get(state)

    @staticmethod
    def _error(device, exc):
        if isinstance(exc, HTTPException):
            detail = str(exc.detail).replace('Gate controller answered HTTP', 'Urządzenie odpowiedziało błędem').replace('Gate controller is unreachable', 'brak odpowiedzi').replace('Gate controller', 'Urządzenie').replace('for this gate', '')
            return HTTPException(exc.status_code if exc.status_code in (501, 503) else 502, f'{device.name}: {detail[:200]}')
        if isinstance(exc, network.NetworkDenied):
            return HTTPException(502, f'{device.name}: adres jest poza siecią warsztatu')
        return HTTPException(502, f'{device.name}: brak odpowiedzi')

    async def state(self, device):
        """True, False, or None when the device does not report its state."""
        try:
            return await self._read(self.make(device))
        except (HTTPException, httpx.HTTPError, OSError, TimeoutError, ValueError) as exc:
            raise self._error(device, exc) from None

    async def set(self, device, on):
        """What really happened: {'wyslano': bool, 'stan': True/False/None}. ``stan`` is read after the command."""
        place = frozenset(_commands(device))  # not the id: the device may be removed and added again meanwhile
        lock = self.locks.setdefault(place, asyncio.Lock())
        async with lock:
            try:
                engine = self.make(device)
                toggles = device.driver == 'http' and device.http.toggles
                if toggles:
                    if self.clock() - self.toggled.get(place, -TOGGLE_SETTLE_SECONDS) < TOGGLE_SETTLE_SECONDS:
                        raise HTTPException(409, 'sygnał poszedł przed chwilą, odczekaj, aż urządzenie skończy')
                    before = await self._read(engine)
                    if before is None:
                        raise HTTPException(502, 'nie znam stanu, a ten sam sygnał włącza i wyłącza')
                    if before is on:
                        return {'wyslano': False, 'stan': on}
                    self.toggled[place] = self.clock()  # before sending: a lost answer does not mean a lost signal
                await engine.command('open' if on else 'close', {})
            except (HTTPException, httpx.HTTPError, OSError, TimeoutError, ValueError) as exc:
                if isinstance(exc, HTTPException) and exc.status_code == 409:
                    raise HTTPException(409, f'{device.name}: {exc.detail}') from None
                raise self._error(device, exc) from None
            if toggles:
                return {'wyslano': True, 'stan': None}  # still starting or shutting down
            try:
                return {'wyslano': True, 'stan': await self._read(engine)}
            except (HTTPException, httpx.HTTPError, OSError, TimeoutError, ValueError):
                return {'wyslano': True, 'stan': None}


def spoken(device, on, result):
    wanted = 'włączone' if on else 'wyłączone'
    if not result['wyslano']:
        return f'{device.name}: już było {wanted}.'
    if result['stan'] is None:
        return f'{device.name}: polecenie wysłane, urządzenie nie podało stanu.'
    if result['stan'] is not on:
        return f'{device.name}: polecenie wysłane, ale urządzenie nadal podaje stan {"włączone" if result["stan"] else "wyłączone"}.'
    return f'{device.name}: {wanted}.'
