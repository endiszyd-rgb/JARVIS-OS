"""CL-103: client of AutoLogika Bridge 2.0, contract v1 (docs/contracts/bridge-v1.openapi.json, agreed at 06d6182).

Used through bridge_link.py, once the owner has paired both programs. Rules this module keeps:
- "saved" is said only after a receipt that matches the operation, content, workshop and generation was read;
- after a lost answer the operation is looked up, never repeated under a new number;
- the text read to the owner is built from ``display``, the part covered by the hash he confirms;
- the device key and the proof never appear in errors, results or logs.
"""
import asyncio
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
import hashlib
import json
import re
import time
from typing import Annotated, Literal
import unicodedata
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

CONTRACT = '1.0-draft'
WARSAW = ZoneInfo('Europe/Warsaw')
MAX_RESPONSE_BYTES = 512 * 1024
DEADLINE_SECONDS = 12
MAX_SKEW_SECONDS = 25  # the server refuses proofs issued more than 30 s "in the future" or already expired


# --------------------------------------------------------------------------- contract types

def _moment(value):
    if not re.search(r'(?:Z|[+-]\d{2}:\d{2})$', value):
        raise ValueError('offset required')
    datetime.fromisoformat(value)
    return value


def _email(value):
    if not re.fullmatch(r'[^@\s]+@[^@\s]+', value):
        raise ValueError('email required')
    return value


def text(limit):
    return Annotated[str, Field(min_length=1, max_length=limit)]


Ref = Annotated[str, Field(min_length=1, max_length=128, pattern=r'^[A-Za-z0-9_-]+$')]
Uuid = Annotated[str, Field(pattern=r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')]
Sha = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]
Moment = Annotated[str, AfterValidator(_moment)]
Version = Annotated[int, Field(ge=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class CustomerExisting(Strict):
    mode: Literal['existing']
    ref: Ref
    version: Version


class CustomerNew(Strict):
    mode: Literal['new']
    name: text(160)
    phone: text(40) | None = None
    email: Annotated[str, Field(min_length=1, max_length=254), AfterValidator(_email)] | None = None


class VehicleExisting(Strict):
    mode: Literal['existing']
    ref: Ref
    version: Version


class VehicleNew(Strict):
    mode: Literal['new']
    make: text(80)
    model: text(80) | None = None
    plate: text(20) | None = None
    vin: Annotated[str, Field(pattern=r'^[A-HJ-NPR-Z0-9]{17}$')] | None = None


class CustomerCandidate(Strict):
    ref: Ref
    version: Version
    name: text(160)
    phone_hint: text(16) | None = None


class VehicleCandidate(Strict):
    ref: Ref
    version: Version
    make: text(80)
    model: text(80) | None = None
    plate: text(20) | None = None
    vin_hint: text(8) | None = None
    customer_ref: Ref


class Resource(Strict):
    ref: Ref
    label: text(100)
    type: Literal['BAY', 'LIFT', 'MECHANIC']


class Slot(Strict):
    start_at: Moment
    end_at: Moment
    bay_ref: Ref
    resource_refs: Annotated[list[Ref], Field(max_length=8)] | None = None


class OrderInput(Strict):
    title: text(180)
    complaint: text(2000)
    intake_notes: text(2000) | None = None
    priority: Literal['NORMALNY', 'PILNY']
    mileage: Annotated[int, Field(ge=0, le=2_000_000)] | None = None


class IntakePlan(Strict):
    customer: Annotated[CustomerExisting | CustomerNew, Field(discriminator='mode')]
    vehicle: Annotated[VehicleExisting | VehicleNew, Field(discriminator='mode')]
    order: OrderInput
    diagnostic_slot: Slot


class Capability(Strict):
    contract_version: Literal['1.0-draft']
    provider_id: Ref
    workshop_id: Ref
    generation: Ref
    mode: Literal['LAB', 'READ_ONLY']
    capabilities: Annotated[list[Literal['customers:read', 'vehicles:read', 'calendar:read', 'intake:commit', 'operations:read']], Field(max_length=10)]
    timezone: Literal['Europe/Warsaw']
    default_diagnostic_minutes: Annotated[int, Field(ge=1, le=480)]


class CustomerSearchResult(Strict):
    matches: Annotated[list[CustomerCandidate], Field(max_length=20)]
    truncated: bool


class VehicleSearchResult(Strict):
    matches: Annotated[list[VehicleCandidate], Field(max_length=20)]
    truncated: bool


class ResourcesResult(Strict):
    resources: Annotated[list[Resource], Field(max_length=100)]


class SlotConflict(Strict):
    code: Literal['OCCUPIED', 'UNAVAILABLE', 'OUTSIDE_CALENDAR']
    resource_ref: Ref


class SlotResult(Strict):
    available: bool
    conflicts: Annotated[list[SlotConflict], Field(max_length=30)]


class Display(Strict):
    customer: text(160)
    vehicle: text(160)
    plate: text(20) | None = None
    vin_hint: text(8) | None = None
    complaint: text(2000)
    start_at: Moment
    end_at: Moment
    bay: text(100)
    mileage_warning: text(200) | None = None


class Preview(Strict):
    operation_id: Uuid
    plan_sha256: Sha
    expires_at: Moment
    plan: IntakePlan
    display: Display
    confirmation_level: Literal['OWNER_EXPLICIT']
    summary: text(3000)
    generation: Ref
    policy_revision: Ref


class ReceiptCustomer(Strict):
    ref: Ref
    name: text(160)


class ReceiptVehicle(Strict):
    ref: Ref
    make: text(80)
    model: text(80) | None = None
    plate: text(20) | None = None


class ReceiptOrder(Strict):
    ref: Ref
    order_number: Version
    title: text(180)
    complaint: text(2000)
    status: Literal['PRZYJETE']


class ReceiptAppointment(Strict):
    ref: Ref
    start_at: Moment
    end_at: Moment
    bay_ref: Ref
    status: Literal['PLAN']


class Receipt(Strict):
    operation_id: Uuid
    replayed: bool
    plan_sha256: Sha
    committed_at: Moment
    provider_id: Ref
    workshop_id: Ref
    generation: Ref
    customer: ReceiptCustomer
    vehicle: ReceiptVehicle
    order: ReceiptOrder
    appointment: ReceiptAppointment
    cloud_sync: Literal['PENDING', 'NOT_CONFIGURED']


class Committed(Strict):
    state: Literal['COMMITTED']
    receipt: Receipt


class Previewed(Strict):
    state: Literal['PREVIEWED']
    operation_id: Uuid
    preview: Preview


class Expired(Strict):
    state: Literal['EXPIRED']
    operation_id: Uuid


Operation = TypeAdapter(Annotated[Committed | Previewed | Expired, Field(discriminator='state')])


class ExistingOrder(Strict):
    ref: Ref
    order_number: Version
    label: text(180)


class ErrorBody(Strict):
    code: Literal['INVALID_INPUT', 'UNAUTHENTICATED', 'FORBIDDEN', 'RATE_LIMITED', 'NOT_FOUND', 'AMBIGUOUS_MATCH', 'DUPLICATE_RECENT',
                  'IDENTITY_CONFLICT', 'ACTIVE_ORDER_EXISTS', 'SLOT_CONFLICT', 'STALE_PREVIEW', 'GENERATION_CHANGED', 'CONFIRMATION_REQUIRED',
                  'CONFIRMATION_INVALID', 'IDEMPOTENCY_CONFLICT', 'OPERATION_UNKNOWN', 'BRIDGE_DISABLED', 'RECOVERY_REQUIRED', 'UNAVAILABLE',
                  'INTERNAL_ERROR']
    message: text(500)
    request_id: Uuid
    retryable: bool
    customer_candidates: Annotated[list[CustomerCandidate], Field(max_length=20)] | None = None
    vehicle_candidates: Annotated[list[VehicleCandidate], Field(max_length=20)] | None = None
    existing_order: ExistingOrder | None = None


# --------------------------------------------------------------------------- errors

MESSAGES = {
    'INVALID_INPUT': 'AutoLogika nie przyjęła danych', 'UNAUTHENTICATED': 'AutoLogika nie zna klucza JARVIS-a',
    'FORBIDDEN': 'JARVIS nie ma uprawnienia do tej operacji', 'RATE_LIMITED': 'Za dużo zapytań, odczekaj chwilę',
    'NOT_FOUND': 'Nie znaleziono', 'AMBIGUOUS_MATCH': 'Pasuje kilku klientów albo aut, wskaż właściwe',
    'DUPLICATE_RECENT': 'To przyjęcie zostało już przed chwilą zapisane', 'IDENTITY_CONFLICT': 'Dane klienta i auta się nie zgadzają',
    'ACTIVE_ORDER_EXISTS': 'To auto ma już otwarte zlecenie', 'SLOT_CONFLICT': 'Ten termin jest zajęty',
    'STALE_PREVIEW': 'Dane zmieniły się w międzyczasie, trzeba sprawdzić jeszcze raz',
    'GENERATION_CHANGED': 'Baza AutoLogiki została zmieniona, trzeba zacząć od nowa', 'CONFIRMATION_REQUIRED': 'Brakuje potwierdzenia właściciela',
    'CONFIRMATION_INVALID': 'Potwierdzenie jest nieważne lub wygasło', 'IDEMPOTENCY_CONFLICT': 'Ta operacja ma już inną treść',
    'OPERATION_UNKNOWN': 'AutoLogika nie zna tej operacji', 'BRIDGE_DISABLED': 'Połączenie z JARVIS-em jest wyłączone w AutoLogice',
    'RECOVERY_REQUIRED': 'AutoLogika wymaga uzgodnienia danych po odtworzeniu', 'UNAVAILABLE': 'AutoLogika jest niedostępna',
    'INTERNAL_ERROR': 'Błąd AutoLogiki',
    # found on this side
    'UNREACHABLE': 'Brak połączenia z AutoLogiką', 'INVALID_RESPONSE': 'AutoLogika odpowiedziała niezgodnie z umową',
    'WRONG_WORKSHOP': 'Pod tym adresem jest inna AutoLogika', 'PREVIEW_MISMATCH': 'AutoLogika zwróciła inne dane niż podane',
    'CLOCK_SKEW': 'Zegary JARVIS-a i AutoLogiki się rozjechały', 'NOT_ALLOWED': 'AutoLogika nie pozwala teraz na zapis',
}


class BridgeError(Exception):
    """``str()`` is safe to show and to say; the server's own text is kept apart in ``detail`` as data."""

    def __init__(self, code, *, status=None, body=None):
        super().__init__(MESSAGES[code])
        self.code, self.status = code, status
        self.detail = body.message if body else ''
        self.retryable = body.retryable if body else code == 'UNREACHABLE'
        self.customers = (body.customer_candidates if body else None) or []
        self.vehicles = (body.vehicle_candidates if body else None) or []
        self.existing_order = body.existing_order if body else None


@dataclass(frozen=True)
class Outcome:
    """``saved``: the receipt was read. ``not_saved``: not saved when asked; only the same operation may be confirmed again,
    because a delayed request could still arrive. ``expired``: final, a new preview is safe. ``unknown``: say so and create nothing new."""
    state: Literal['saved', 'not_saved', 'expired', 'unknown']
    receipt: Receipt | None = None
    error: BridgeError | None = None


# --------------------------------------------------------------------------- helpers

def canonical_hash(plan, display):
    """SHA-256 of {plan, display} as received (contract: UTF-8, sorted keys, no spaces, no escaping)."""
    return hashlib.sha256(json.dumps({'plan': plan, 'display': display}, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()


def dump(model):
    return model.model_dump(exclude_none=True)


def _instant(value):
    return datetime.fromisoformat(value).timestamp()


def _tidy(value, key=''):
    """The server may tidy up spaces, Unicode form and, in identifiers, separators and letter case. Nothing else."""
    if isinstance(value, dict):
        return {k: _tidy(v, k) for k, v in value.items() if v not in (None, [])}
    if isinstance(value, list):
        return sorted(value)
    if key in ('start_at', 'end_at'):
        return _instant(value)
    if not isinstance(value, str):
        return value
    value = unicodedata.normalize('NFC', value)
    if key in ('plate', 'vin', 'phone', 'email'):
        return re.sub(r'[\s().-]', '', value).casefold() if key != 'email' else value.strip().casefold()
    return ' '.join(value.split())


def _faithful(preview, plan):
    """The plan came back as sent, and what the owner will hear says the same as the plan."""
    sent, shown = dump(plan), preview.display
    pairs = [(dump(preview.plan), sent, ''), (shown.complaint, plan.order.complaint, ''),
             (shown.start_at, plan.diagnostic_slot.start_at, 'start_at'), (shown.end_at, plan.diagnostic_slot.end_at, 'end_at')]
    if isinstance(plan.customer, CustomerNew):
        pairs.append((shown.customer, plan.customer.name, ''))
    if isinstance(plan.vehicle, VehicleNew):
        name = ' '.join(filter(None, (plan.vehicle.make, plan.vehicle.model)))
        pairs.append((shown.vehicle.casefold(), name.casefold(), ''))
        pairs += [(shown.plate, plan.vehicle.plate, 'plate')] if plan.vehicle.plate else []
        hint = re.sub(r'[^A-Za-z0-9]', '', shown.vin_hint or '').upper()
        if plan.vehicle.vin and hint and not plan.vehicle.vin.endswith(hint):
            return False
    return all(_tidy(a, key) == _tidy(b, key) for a, b, key in pairs)


MONTHS = ('stycznia', 'lutego', 'marca', 'kwietnia', 'maja', 'czerwca', 'lipca', 'sierpnia', 'września', 'października', 'listopada', 'grudnia')
DAYS = ('poniedziałek', 'wtorek', 'środa', 'czwartek', 'piątek', 'sobota', 'niedziela')


def spoken(display: Display):
    """The question read to the owner; always the same for the same ``display``."""
    start, end = (datetime.fromisoformat(value).astimezone(WARSAW) for value in (display.start_at, display.end_at))
    car = display.vehicle + (f', numer {display.plate}' if display.plate else f', końcówka VIN {display.vin_hint}' if display.vin_hint else '')
    finish = f'{end:%H:%M}' if end.date() == start.date() else f'{end.day} {MONTHS[end.month - 1]} {end:%H:%M}'
    return (f'Klient: {display.customer}. Auto: {car}. Usterka: {display.complaint.rstrip(".")}. '
            f'Termin: {DAYS[start.weekday()]}, {start.day} {MONTHS[start.month - 1]} {start.year}, od {start:%H:%M} do {finish}, {display.bay}. '
            + (f'Uwaga: {display.mileage_warning.rstrip(".")}. ' if display.mileage_warning else '') + 'Zapisać?')


# --------------------------------------------------------------------------- client

class BridgeClient:
    def __init__(self, base_url, device_key, *, workshop_id=None, provider_id=None, lab=False, transport=None, verify=True, clock=time.time):
        """``workshop_id``/``provider_id``: identity stored at pairing. ``lab``: allow plain http beyond this computer.
        ``verify``: SSL context that trusts only the certificate seen at pairing."""
        url = urlsplit(base_url)
        if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password or url.query or url.fragment or url.path not in ('', '/'):
            raise ValueError('Bridge address must be an http(s) origin')
        if url.scheme == 'http' and not lab and url.hostname not in ('127.0.0.1', 'localhost', '::1'):
            raise ValueError('Bridge outside this computer needs https')
        if not isinstance(device_key, str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,256}', device_key):
            raise ValueError('Invalid device key')
        self.url, self._key, self.transport, self.verify, self.clock = base_url.rstrip('/') + '/bridge/v1', device_key, transport, verify, clock
        self.workshop_id, self.provider_id = workshop_id, provider_id
        self.capability = None
        self.skew = 0.0  # server clock minus ours

    def __repr__(self):
        return f'BridgeClient({self.url!r})'

    async def _send(self, method, path, body=None, headers=None):
        """(status, parsed JSON, Python objects with the original numbers and texts)."""
        try:
            async with asyncio.timeout(DEADLINE_SECONDS):
                async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False, transport=self.transport, verify=self.verify) as client:
                    async with client.stream(method, self.url + path, json=body, headers={'Authorization': 'Bearer ' + self._key, **(headers or {})}) as response:
                        data = bytearray()
                        async for chunk in response.aiter_bytes():
                            data.extend(chunk)
                            if len(data) > MAX_RESPONSE_BYTES:
                                raise BridgeError('INVALID_RESPONSE', status=response.status_code)
        except (httpx.HTTPError, TimeoutError, OSError):
            raise BridgeError('UNREACHABLE') from None
        try:
            self.skew = parsedate_to_datetime(response.headers['date']).timestamp() - self.clock()
        except (KeyError, ValueError, TypeError):
            pass
        try:
            return response.status_code, json.loads(data)
        except (ValueError, RecursionError):
            raise BridgeError('INVALID_RESPONSE', status=response.status_code) from None

    async def _call(self, method, path, model, body=None, *, ok=(200,), headers=None, bound=True):
        if bound:
            headers = {'X-Bridge-Generation': (self.capability or await self.connect()).generation, **(headers or {})}
        status, data = await self._send(method, path, body, headers)
        try:
            if status in ok:
                return (model.validate_python(data) if isinstance(model, TypeAdapter) else model.model_validate(data)), data
            if status < 400:
                raise BridgeError('INVALID_RESPONSE', status=status)
            error = ErrorBody.model_validate(data)
        except ValidationError:
            raise BridgeError('INVALID_RESPONSE', status=status) from None
        if error.code in ('GENERATION_CHANGED', 'RECOVERY_REQUIRED'):
            self.capability = None
        raise BridgeError(error.code, status=status, body=error)

    async def connect(self):
        """Read and check who answers. Called again after the database behind the Bridge changed."""
        self.capability = None
        capability, _ = await self._call('GET', '/capabilities', Capability, bound=False)
        for own, theirs in ((self.workshop_id, capability.workshop_id), (self.provider_id, capability.provider_id)):
            if own is not None and own != theirs:
                raise BridgeError('WRONG_WORKSHOP')
        self.capability = capability
        return capability

    async def search_customers(self, field, query):
        return (await self._call('POST', '/customers/search', CustomerSearchResult, {'field': field, 'query': query}))[0]

    async def search_vehicles(self, field, query):
        return (await self._call('POST', '/vehicles/search', VehicleSearchResult, {'field': field, 'query': query}))[0]

    async def resources(self):
        return (await self._call('GET', '/calendar/resources', ResourcesResult))[0].resources

    async def check_slot(self, slot: Slot):
        return (await self._call('POST', '/calendar/check', SlotResult, dump(slot)))[0]

    async def preview(self, plan: IntakePlan):
        capability = self.capability or await self.connect()
        if capability.mode == 'READ_ONLY' or 'intake:commit' not in capability.capabilities:
            raise BridgeError('NOT_ALLOWED')
        preview, raw = await self._call('POST', '/intake/preview', Preview, dump(plan))
        if canonical_hash(raw['plan'], raw['display']) != preview.plan_sha256 or preview.generation != capability.generation:
            raise BridgeError('INVALID_RESPONSE')
        if not _faithful(preview, plan):
            raise BridgeError('PREVIEW_MISMATCH')
        return preview

    def _check(self, receipt, preview, capability):
        same = (receipt.operation_id == preview.operation_id and receipt.plan_sha256 == preview.plan_sha256 and receipt.generation == preview.generation
                and receipt.workshop_id == capability.workshop_id and receipt.provider_id == capability.provider_id)
        if not same:
            raise BridgeError('INVALID_RESPONSE')
        return Outcome('saved', receipt)

    async def commit(self, preview: Preview, proof: str):
        """Send the owner's confirmation once and return what really happened. Raises only before anything was sent."""
        capability = self.capability
        if capability is None or capability.generation != preview.generation:
            raise BridgeError('GENERATION_CHANGED')
        if abs(self.skew) > MAX_SKEW_SECONDS:
            raise BridgeError('CLOCK_SKEW')
        try:
            receipt, _ = await self._call('POST', '/intake/commit', Receipt, {'operation_id': preview.operation_id, 'plan_sha256': preview.plan_sha256},
                                          ok=(200, 201), headers={'X-Bridge-Confirmation': proof})
            return self._check(receipt, preview, capability)
        except BridgeError as exc:
            # A clear refusal still goes through the look-up: an earlier attempt of the same operation may have been saved.
            return await self.resolve(preview, capability, exc)

    async def resolve(self, preview: Preview, capability: Capability | None = None, error: BridgeError | None = None):
        """Ask what became of an operation, e.g. after a lost answer or a restart of JARVIS."""
        try:
            capability = capability or self.capability or await self.connect()
        except BridgeError as exc:
            return Outcome('unknown', error=error or exc)
        if capability.generation != preview.generation:
            return Outcome('unknown', error=error or BridgeError('GENERATION_CHANGED'))
        try:
            operation, _ = await self._call('GET', '/operations/' + preview.operation_id, Operation, headers={'X-Bridge-Generation': preview.generation}, bound=False)
            if isinstance(operation, Committed):
                return self._check(operation.receipt, preview, capability)
            if operation.operation_id != preview.operation_id:
                raise BridgeError('INVALID_RESPONSE')
        except BridgeError as exc:
            return Outcome('unknown', error=error or exc)
        return Outcome('expired' if isinstance(operation, Expired) else 'not_saved', error=error)
