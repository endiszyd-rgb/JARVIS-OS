"""Etap 3: call JARVIS on the phone — Twilio number → Media Streams → Gemini Live, the same JARVIS as in the panel.

Flow (owner's numbers only; everyone else is forwarded to the owner or hears a message — customer mode is Etap 6):

    caller ─ PSTN ─ Twilio number ─ POST /webhooks/twilio/call (signed) ─ TwiML
                                    ├─ owner number (+ optional PIN by keypad) → <Connect><Stream wss://…/webhooks/twilio/call/stream>
                                    └─ other number → <Dial> forward_to  (or <Say> message)
    stream: μ-law 8 kHz ⇄ PCM 16 kHz in / 24 kHz out ⇄ Gemini Live (tools, memory, tasks, learned rules)

Webhooks are verified with the Twilio auth token (X-Twilio-Signature over the configured public URL); the media
stream is accepted only with a one-time token issued in that signed answer (60 s, bound to the CallSid).
Caller ID can be spoofed: the gate over the phone works only when a PIN is set.
"""
import base64
import hmac
import json
import re
import secrets
import time
import warnings
from urllib.parse import parse_qsl
from xml.sax.saxutils import escape, quoteattr

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from twilio.request_validator import RequestValidator

with warnings.catch_warnings():
    warnings.simplefilter('ignore', DeprecationWarning)
    import audioop  # noqa: E402 - Python 3.12 (as Wyoming); μ-law and resampling for the phone line

SECRET_MASK = '••••••••'
NUMBER = re.compile(r'^\+[1-9]\d{6,14}$')
SID = re.compile(r'^CA[0-9a-f]{32}$')
ACCOUNT = re.compile(r'^AC[0-9a-f]{32}$')
CALL_PATH = '/webhooks/twilio/call'
PIN_PATH = '/webhooks/twilio/call/pin'
STREAM_PATH = '/webhooks/twilio/call/stream'
TOKEN_SECONDS = 60
MAX_PIN_TRIES = 3
TWILIO_RATE = 8000

CALL_STYLE = """Teraz rozmawiasz z właścicielem przez telefon (zadzwonił na numer JARVIS-a) — może prowadzić auto albo pracować.
- Mów krótko i naturalnie, jak przez telefon; liczby z jednostką. Na początku przywitaj się jednym zdaniem.
- Gdy właściciel kończy („dzięki, to wszystko”, „pa”), pożegnaj się krótko i wywołaj koniec_rozmowy — rozłączę połączenie."""


class PhoneConfig(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    enabled: bool = False
    account_sid: str = Field(default='', max_length=34)
    auth_token: str = Field(default='', max_length=64)
    public_url: str = Field(default='', max_length=200, description='HTTPS address of JARVIS seen by Twilio (tunnel), no path')
    owner_numbers: list[str] = Field(default_factory=list, max_length=3)
    pin: str = Field(default='', max_length=8)
    forward_to: str = Field(default='', max_length=16)
    message: str = Field(default='Dzień dobry, tu warsztat. Właściciel oddzwoni najszybciej, jak to możliwe. Dziękujemy.', max_length=300)

    @field_validator('account_sid')
    @classmethod
    def _account(cls, value):
        if value and not ACCOUNT.fullmatch(value):
            raise ValueError('expected a Twilio Account SID (AC + 32 hex)')
        return value

    @field_validator('auth_token')
    @classmethod
    def _token(cls, value):
        if value and not re.fullmatch(r'[0-9a-f]{32}', value):
            raise ValueError('expected a Twilio Auth Token (32 hex characters)')
        return value

    @field_validator('public_url')
    @classmethod
    def _url(cls, value):
        value = value.strip().rstrip('/')
        if value and not re.fullmatch(r'https://[a-z0-9.-]+\.[a-z]{2,}(:\d{2,5})?', value, re.I):
            raise ValueError('expected https://name.domain (the tunnel address, without a path)')
        return value

    @field_validator('owner_numbers')
    @classmethod
    def _owners(cls, value):
        cleaned = []
        for number in value:
            number = number.replace(' ', '')
            if not NUMBER.fullmatch(number):
                raise ValueError('owner numbers in the +48… format')
            if number not in cleaned:
                cleaned.append(number)
        return cleaned

    @field_validator('pin')
    @classmethod
    def _pin(cls, value):
        if value and not re.fullmatch(r'\d{4,8}', value):
            raise ValueError('PIN: 4–8 digits')
        return value

    @field_validator('forward_to')
    @classmethod
    def _forward(cls, value):
        value = value.replace(' ', '')
        if value and not NUMBER.fullmatch(value):
            raise ValueError('forward number in the +48… format')
        return value

    def ready(self):
        """Missing pieces, in Polish, for the panel; empty when calls can be answered."""
        missing = []
        if not self.account_sid: missing.append('Account SID')
        if not self.auth_token: missing.append('Auth Token')
        if not self.public_url: missing.append('adres publiczny (https)')
        if not self.owner_numbers: missing.append('Twój numer')
        return missing

    def masked(self):
        data = self.model_dump()
        for field in ('auth_token', 'pin'):
            data[field + '_set'] = bool(data[field])
            data[field] = SECRET_MASK if data[field] else ''
        return data


def install(c):
    c.execute('INSERT OR IGNORE INTO device_config VALUES(?,?,?,?)', ('phone', PhoneConfig().model_dump_json(), 0, time.time()))


def load(c):
    row = c.execute("SELECT value,revision FROM device_config WHERE id='phone'").fetchone()
    if row is None:
        return PhoneConfig(), 0
    try:
        return PhoneConfig.model_validate(json.loads(row[0])), row[1]
    except (ValidationError, ValueError):
        return PhoneConfig(), row[1]


def save(c, incoming, expected_revision):
    stored, revision = load(c)
    if expected_revision != revision:
        raise HTTPException(409, 'Configuration changed; reload and retry')
    if not isinstance(incoming, dict):
        raise HTTPException(422, 'Invalid configuration')
    incoming = {key: value for key, value in incoming.items() if not key.endswith('_set')}
    for field in ('auth_token', 'pin'):
        if incoming.get(field) in (SECRET_MASK, None):
            incoming[field] = getattr(stored, field)
        elif isinstance(incoming.get(field), str):
            incoming[field] = incoming[field].strip()
    try:
        config = PhoneConfig.model_validate(incoming)
    except ValidationError as exc:
        detail = '; '.join('.'.join(str(x) for x in e['loc']) + ': ' + e['msg'] for e in exc.errors()[:4])
        raise HTTPException(422, 'Invalid configuration: ' + detail) from None
    if config.enabled and config.ready():
        raise HTTPException(422, 'Uzupełnij przed włączeniem: ' + ', '.join(config.ready()))
    if config.forward_to and config.forward_to in config.owner_numbers:
        raise HTTPException(422, 'Numer przekierowania nie może być Twoim numerem dzwoniącym do JARVIS-a (pętla)')
    revision += 1
    c.execute("UPDATE device_config SET value=?,revision=?,updated=? WHERE id='phone'", (config.model_dump_json(), revision, time.time()))
    return config, revision


# --------------------------------------------------------------------------------------------- webhook security

def verify(config: PhoneConfig, path, body: bytes, signature, query=b''):
    """Twilio form webhook → params. Raises HTTPException(403/400/503)."""
    if not config.enabled or config.ready():
        raise HTTPException(503, 'Phone calls are not configured')
    if query:
        raise HTTPException(400, 'Unexpected query parameters')
    try:
        pairs = parse_qsl(body.decode('utf-8'), keep_blank_values=True, strict_parsing=True, max_num_fields=100)
    except (UnicodeDecodeError, ValueError):
        raise HTTPException(400, 'Invalid form body') from None
    if len({k for k, _ in pairs}) != len(pairs):
        raise HTTPException(400, 'Duplicate form parameters')
    params = dict(pairs)
    if not signature or not RequestValidator(config.auth_token).validate(config.public_url + path, params, signature):
        raise HTTPException(403, 'Invalid Twilio signature')
    if params.get('AccountSid') != config.account_sid or not SID.fullmatch(params.get('CallSid', '')):
        raise HTTPException(403, 'Unexpected Twilio account or call')
    return params


class Tokens:
    """One-time stream tokens issued in a signed TwiML answer."""

    def __init__(self):
        self.items = {}

    def issue(self, call_sid, caller, now=None):
        now = now or time.time()
        self.items = {k: v for k, v in self.items.items() if v['expires'] > now}
        token = secrets.token_urlsafe(24)
        self.items[token] = {'call_sid': call_sid, 'caller': caller, 'expires': now + TOKEN_SECONDS}
        return token

    def take(self, token, call_sid, now=None):
        item = self.items.pop(token, None) if isinstance(token, str) else None
        if item is None or item['expires'] < (now or time.time()) or not hmac.compare_digest(item['call_sid'], str(call_sid)):
            return None
        return item


class PinTries:
    def __init__(self):
        self.items = {}

    def fail(self, call_sid, now=None):
        now = now or time.time()
        self.items = {k: v for k, v in self.items.items() if v[1] > now}
        count = self.items.get(call_sid, (0, 0))[0] + 1
        self.items[call_sid] = (count, now + 600)
        return count


def pin_ok(config, digits):
    return bool(config.pin) and isinstance(digits, str) and hmac.compare_digest(digits.strip().rstrip('#'), config.pin)


# --------------------------------------------------------------------------------------------- TwiML

def twiml(*verbs):
    return '<?xml version="1.0" encoding="UTF-8"?><Response>' + ''.join(verbs) + '</Response>'


def say(text):
    return f'<Say language="pl-PL">{escape(text)}</Say>'


def connect(config, token, caller):
    url = 'wss://' + config.public_url.split('://', 1)[1] + STREAM_PATH
    return twiml(f'<Connect><Stream url={quoteattr(url)}><Parameter name="token" value={quoteattr(token)}/>'
                 f'<Parameter name="caller" value={quoteattr(caller)}/></Stream></Connect>')


def ask_pin(config, again=False):
    return twiml(f'<Gather input="dtmf" finishOnKey="#" timeout="8" numDigits="{len(config.pin)}" action={quoteattr(config.public_url + PIN_PATH)} method="POST">'
                 + say('Zły PIN. Spróbuj jeszcze raz.' if again else 'Tu JARVIS. Podaj PIN.') + '</Gather>' + say('Nie podano PIN-u. Do usłyszenia.') + '<Hangup/>')


def other_caller(config):
    if config.forward_to:
        return twiml(f'<Dial timeout="25">{escape(config.forward_to)}</Dial>')
    return twiml(say(config.message), '<Hangup/>')


def unavailable(config, reason):
    tail = f'<Dial timeout="25">{escape(config.forward_to)}</Dial>' if config.forward_to else '<Hangup/>'
    return twiml(say(reason), tail)


# --------------------------------------------------------------------------------------------- audio

class LineAudio:
    """μ-law 8 kHz (Twilio) ⇄ PCM16 16 kHz to Gemini / 24 kHz from Gemini, with resampler state per direction."""

    def __init__(self):
        self.up = None
        self.down = None
        self.pending = b''

    def from_line(self, payload_b64):
        """Twilio media payload → PCM16 16 kHz; returns bytes in ~100 ms batches (or b'' while collecting)."""
        try:
            ulaw = base64.b64decode(payload_b64, validate=True)
        except (ValueError, TypeError):
            return b''
        pcm8 = audioop.ulaw2lin(ulaw, 2)
        pcm16, self.up = audioop.ratecv(pcm8, 2, 1, TWILIO_RATE, 16000, self.up)
        self.pending += pcm16
        cut = len(self.pending) // 3200 * 3200
        out, self.pending = self.pending[:cut], self.pending[cut:]
        return out

    def to_line(self, pcm24):
        """PCM16 24 kHz from Gemini → base64 μ-law 8 kHz for a Twilio media message."""
        pcm8, self.down = audioop.ratecv(pcm24[:len(pcm24) // 2 * 2], 2, 1, 24000, TWILIO_RATE, self.down)
        return base64.b64encode(audioop.lin2ulaw(pcm8, 2)).decode('ascii')


def media(stream_sid, payload):
    return {'event': 'media', 'streamSid': stream_sid, 'media': {'payload': payload}}


def clear(stream_sid):
    return {'event': 'clear', 'streamSid': stream_sid}
