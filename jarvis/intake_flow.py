"""CL-104: from a dictated draft to an intake really saved in AutoLogika.

``Intake`` belongs to one conversation. The model may only change the draft and pick from lists this module made; it has no
way to say "confirmed". ``confirm`` is called by the conversation code after the owner's own "tak" (CL-106) and signs exactly
the preview he was asked about. Rules:
- several matches, or data that disagrees with the database, are a question to the owner, never a guess;
- any change after the question cancels it, so an old "tak" cannot confirm new content;
- "saved" comes only from a receipt. While it is unknown whether an operation was saved, no other intake is started.
"""
import asyncio
from dataclasses import dataclass
from datetime import datetime
import re
import time
import unicodedata

from . import bridge
from .bridge import BridgeError
from .intake_draft import QUESTIONS, WARSAW, Draft

MIN_LEFT_SECONDS = 5       # a proof that would expire on its way is not worth sending
MAX_BAYS = 20
MAX_OPTIONS = 6
# The request got a real refusal (contract: nothing was written), so no delayed copy of it can still arrive. Everything else
# leaves the operation open, also a changed or restored database: there the owner has to check in AutoLogika (GPT-103).
ANSWERED = {'INVALID_INPUT', 'UNAUTHENTICATED', 'FORBIDDEN', 'RATE_LIMITED', 'AMBIGUOUS_MATCH', 'DUPLICATE_RECENT', 'IDENTITY_CONFLICT',
            'ACTIVE_ORDER_EXISTS', 'SLOT_CONFLICT', 'STALE_PREVIEW', 'CONFIRMATION_REQUIRED', 'CONFIRMATION_INVALID', 'IDEMPOTENCY_CONFLICT', 'BRIDGE_DISABLED'}
NEW = 'new'


@dataclass(frozen=True)
class Sent:
    """What is needed to ask about an operation later. Holds no customer data, so it may be written to disk."""
    operation_id: str
    plan_sha256: str
    generation: str


class Settled:
    """How closed entries ended: {operation: (why, result)}, for a conversation that still holds the draft of one closed
    elsewhere. ``why``: saved (with what to tell), expired, refused; or the owner
    checked in AutoLogika himself: found (the order is there) or owner (it is not). Memory is
    enough, because such a conversation does not outlive the program either."""

    def __init__(self):
        self.settled = {}

    def _close(self, operation_id, why, result):
        self.settled[operation_id] = (why, result)
        while len(self.settled) > 50:
            del self.settled[next(iter(self.settled))]


class Journal(Settled):
    """Operations sent but not settled. This one lives in memory; the application gives one that survives a restart."""

    def __init__(self):
        super().__init__()
        self.rows = {}

    def add(self, sent):
        self.rows[sent.operation_id] = sent

    def remove(self, operation_id, why='owner', result=None):
        self.rows.pop(operation_id, None)
        self._close(operation_id, why, result)

    def open(self):
        return list(self.rows.values())


def _fold(value):
    value = unicodedata.normalize('NFD', str(value or '').lower().replace('ł', 'l'))
    return re.sub(r'[^a-z0-9]', '', value)


def _car(row):
    name = ' '.join(filter(None, (row.make, row.model)))
    return name + (f', numer {row.plate}' if row.plate else f', końcówka VIN {row.vin_hint}' if row.vin_hint else '')


def _person(row):
    return row.name + (f', telefon {row.phone_hint}' if row.phone_hint else '')


class Question(Exception):
    """The next thing to ask the owner."""

    def __init__(self, stage, text, options=(), notes=()):
        super().__init__(text)
        self.stage, self.options, self.notes = stage, options, notes


class Intake:
    def __init__(self, client: bridge.BridgeClient, sign, *, draft=None, journal=None, clock=time.time):
        """``sign(preview, turn_id, channel, expires)`` returns the signed proof; keys and identities stay with the caller."""
        self.client, self.sign, self.clock = client, sign, clock
        self.draft = draft or Draft()
        self.journal = journal if journal is not None else Journal()
        self.lock = asyncio.Lock()
        self.customer = self.vehicle = None   # candidate from the database, NEW, or None: not settled
        self.options, self.counter = {}, 0
        self.parking = self.owner = None      # where an unfinished intake waits for the next conversation
        self.saving, self.closed = set(), False
        self.waiting, self.told = {}, False   # number said to the owner → parked draft
        self.preview = None
        self.mine = None                      # sent by this conversation, result not known here yet
        self.last = None                      # the last saved intake, to answer a repeated "zapisz"
        self.earlier = []                     # saved intakes the owner has not been told about yet

    # ------------------------------------------------------------------ what the model may call

    def attach(self, parking, owner):
        self.parking, self.owner = parking, owner
        return self

    async def close(self):
        """The conversation is over. A save in progress is finished first; an unfinished dictation waits for its owner."""
        self.closed = True  # at once: a "tak" that comes while we wait must not start another save
        if self.saving:
            await asyncio.wait(set(self.saving))
        async with self.lock:
            # one that was sent is not parked: its fate is settled through the journal, a copy could become a duplicate
            if self.parking is not None and self.mine is None:
                self.parking.park(self.owner, self.draft)

    def _offer(self, result):
        """Mention unfinished intakes of earlier conversations once, without mixing them with this one."""
        if self.parking is None or self.told or result.get('wymaga_potwierdzenia'):
            return result
        rows, self.told = self.parking.waiting(self.owner), True
        self.waiting = {str(number): row['id'] for number, row in enumerate(rows, 1)}
        return {**result, 'odlozone_przyjecia': {str(number): row['auto'] for number, row in enumerate(rows, 1)}} if rows else result

    async def resume(self, number):
        """Take over a parked intake. The one dictated now, if any, is parked in exchange."""
        async with self.lock:
            blocked = await self._unsettled()
            if blocked:
                return self._with_earlier(blocked)
            draft = self.parking.take(self.owner, self.waiting.pop(number, None)) if self.parking is not None else None
            if draft is None:
                self.told = False
                return self._with_earlier(self._offer(self._reply('wznow', 'Tego odłożonego przyjęcia już nie ma.')))
            self.parking.park(self.owner, self.draft)
            self._reset()
            self.draft, self.told = draft, False
            return self._with_earlier(await self._next())

    async def update(self, changes=None, *, choice=None, bay=None):
        """Apply dictated data or a choice, then look things up and return the next question or the summary to read."""
        return self._with_earlier(self._offer(await self._update(changes, choice, bay)))

    async def _update(self, changes, choice, bay):
        async with self.lock:
            blocked = await self._unsettled()
            if blocked:
                return blocked
            before = dict(self.draft.fields)
            result = self.draft.update(changes or {}, datetime.fromtimestamp(self.clock(), WARSAW))
            changed = {k for k in {*before, *self.draft.fields} if before.get(k) != self.draft.fields.get(k)}
            if changed & {'rejestracja', 'vin', 'marka', 'model'}:
                self.vehicle = self.customer = None
            if changed & {'klient', 'telefon'}:
                self.customer = None
            if changed & {'rejestracja', 'vin', 'marka', 'model', 'klient', 'telefon'}:
                self.options = {}  # the list answered a question about the old data
            if bay is not None:
                self.draft.bay = bay.strip() or None
            if changed or bay is not None or choice is not None:
                self.preview = None
            refused = {k: v for k, v in result.items() if v and k == 'odrzucono'}
            if choice is not None:
                picked = self.options.get(choice)
                if picked is None:
                    return self._reply('wybor', 'Tej pozycji nie ma już na liście. Zapytaj jeszcze raz.', **refused)
                setattr(self, picked[0], picked[1])
                if picked[0] == 'vehicle':
                    self.customer = None
            if refused:  # what was just said is wrong; asking about anything else would hide it
                return self._reply('dane', 'Popraw odrzucone dane.', **refused)
            return await self._next()

    async def repeat(self):
        """"Zapisz" without a "tak" to the open question: ask it (again). After a save whose answer got lost in an
        interruption, tell the result instead of starting anew."""
        async with self.lock:
            if self.last is not None and not self.draft.fields and self.mine is None:
                return self._with_earlier({**self.last, 'uwaga': 'To przyjęcie jest już zapisane. Nie zapisano go drugi raz.'})
        return await self.update()

    async def cancel(self, question=None):
        """``question``: the owner refused this one in the panel. None when it is no longer the open one, so a newer dictation stays;
        if it was saved while the refusal waited, the answer says so."""
        async with self.lock:
            if question is not None and self.question != question:
                why, result = self.journal.settled.get(question, (None, None))
                return result if why == 'saved' else None
            blocked = await self._unsettled()
            if not blocked:
                self._reset()
                self.last = None
        return self._with_earlier(blocked or {'etap': 'odwolane', 'zapisano_w_autologice': False})

    # ------------------------------------------------------------------ what only the conversation code may call

    @property
    def question(self):
        """Identity of the open "Zapisać?"; a "tak" counts only for the question it answered."""
        return self.preview.operation_id if self.preview is not None else None

    @property
    def voice(self):
        """Whether AutoLogika accepts a spoken "tak"; otherwise only the button in the panel saves."""
        return 'voice' in getattr(self.client, 'channels', ('panel', 'voice'))

    @property
    def open_text(self):
        """The open question word for word, or None when there is nothing to confirm (any more)."""
        return bridge.spoken(self.preview.display) if self.preview is not None and self._left() > MIN_LEFT_SECONDS else None

    async def finish(self):
        """The conversation is over, but a question that only the panel can answer stays there until its preview expires."""
        while not self.voice and self.open_text and not self.closed:
            await asyncio.sleep(0.5)
        await self.close()

    async def confirm(self, question, turn_id, channel):
        """The owner said "tak" to ``question``. A lost connection or a timeout of the caller does not stop the work half-way."""
        if self.closed:  # the draft already waits for another conversation
            return self._reply('blad', 'Ta rozmowa jest już zakończona.')
        work = asyncio.ensure_future(self._confirm(question, turn_id, channel))
        self.saving.add(work)
        work.add_done_callback(self.saving.discard)
        try:
            return self._with_earlier(await asyncio.shield(work))
        except asyncio.CancelledError:
            work.add_done_callback(self._unheard)
            raise

    # ------------------------------------------------------------------ inside

    def _reset(self):
        self.draft = Draft()
        self.customer = self.vehicle = self.preview = self.mine = None
        self.options = {}

    def _reply(self, stage, text, **more):
        return {'etap': stage, 'pytanie': text, 'dane': dict(self.draft.fields), 'zapisano_w_autologice': False, **more}

    def _unheard(self, work):
        """Saved after the caller had stopped waiting: told with the next answer."""
        if not work.cancelled() and work.exception() is None and work.result()['zapisano_w_autologice']:
            self.earlier.append(work.result())

    def _with_earlier(self, result):
        earlier, self.earlier = self.earlier, []
        return {**result, **({'poprzednie_przyjecia': earlier} if earlier else {})}

    def _options(self, kind, rows, label, *, new=None):
        self.options = {}
        for row in rows[:MAX_OPTIONS]:
            self.counter += 1
            self.options[str(self.counter)] = (kind, row, label(row))
        if new:
            self.counter += 1
            self.options[str(self.counter)] = (kind, NEW, new)
        return {key: text for key, (_, _, text) in self.options.items()}

    async def _unsettled(self, skip=None):
        """An operation whose fate is unknown blocks everything else, also in other conversations: a second intake could be
        a duplicate. One of another conversation that was saved is reported next to the answer, not instead of it."""
        rows = self.journal.open()
        if self.mine is not None and self.mine not in rows:  # closed elsewhere, but this conversation still holds its draft
            why, result = self.journal.settled.get(self.mine.operation_id, (None, None))
            if why == 'saved':
                self._reset()
                self.last = result
                return result
            if why == 'found':
                self._reset()  # this car is already in AutoLogika: its draft must not be saved again
            elif why is None:
                rows.append(self.mine)  # nobody knows how it ended: ask, and stay blocked until there is an answer
            else:
                self.mine = self.preview = None
        for sent in rows:
            if sent.operation_id == skip:
                continue
            outcome = await self.client.resolve(sent)
            if outcome.state == 'saved':
                own, result = sent == self.mine, self._saved(outcome.receipt)
                if own:
                    return result
                self.earlier.append(result)
                continue
            if outcome.state == 'expired':
                self.journal.remove(sent.operation_id, 'expired')
                if sent == self.mine:
                    self.mine = self.preview = None
                continue
            if outcome.state == 'not_saved' and self.question == sent.operation_id and self._left() > MIN_LEFT_SECONDS:
                return self._reply('potwierdz', 'Poprzednia próba jeszcze się nie zapisała. ' + bridge.spoken(self.preview.display), wymaga_potwierdzenia=True)
            return self._waiting(outcome.state)
        return None

    @staticmethod
    def _waiting(state):
        text = ('Poprzednie przyjęcie na razie się nie zapisało, ale mogło jeszcze nie dotrzeć. Spróbuj za kilka minut.' if state == 'not_saved'
                else 'Nie wiadomo, czy poprzednie przyjęcie się zapisało. Sprawdź w AutoLogice i zaznacz wynik w panelu, w widoku Warsztat. Potem dodasz następne.')
        return {'etap': 'nieznany_wynik', 'blad': text, 'zapisano_w_autologice': None}

    async def _next(self):
        self.options = {}  # a list is valid only for the answer that showed it
        try:
            await self._look_up()
        except Question as q:
            return self._reply(q.stage, str(q), **({'do_wyboru': q.options} if q.options else {}), **({'uwagi': q.notes} if q.notes else {}))
        except BridgeError as exc:
            return self._refused(exc)
        return self._reply('potwierdz', bridge.spoken(self.preview.display), wymaga_potwierdzenia=True, **({'uwagi': self.notes} if self.notes else {}))

    def _refused(self, exc):
        self.preview = None
        if exc.code in ('GENERATION_CHANGED', 'RECOVERY_REQUIRED', 'STALE_PREVIEW', 'IDENTITY_CONFLICT', 'AMBIGUOUS_MATCH'):
            self.vehicle = self.customer = None  # look everything up again; what was dictated stays
        more = {}
        if exc.existing_order is not None:
            more['istniejace_zlecenie'] = {'numer': exc.existing_order.order_number, 'opis': exc.existing_order.label}
        if exc.customers:
            more['pasujacy_klienci'] = [_person(row) for row in exc.customers[:MAX_OPTIONS]]
        if exc.vehicles:
            more['pasujace_auta'] = [_car(row) for row in exc.vehicles[:MAX_OPTIONS]]
        return {'etap': 'blad', 'blad': str(exc), 'dane': dict(self.draft.fields), 'zapisano_w_autologice': False, **more}

    async def _look_up(self):
        self.notes = []
        said = self.draft.fields
        capability = self.client.capability or await self.client.connect()
        if capability.mode == 'READ_ONLY' or 'intake:commit' not in capability.capabilities:
            raise BridgeError('NOT_ALLOWED')  # said at once, not after the whole dictation
        if self.vehicle is None and ('rejestracja' in said or 'vin' in said):
            self.vehicle = await self._find_vehicle(said)
        needed = [(name, text) for name, text in QUESTIONS if name not in said and not (name == 'rejestracja' and 'vin' in said)
                  and not (name == 'marka' and self.vehicle not in (None, NEW))]
        if needed:
            raise Question('dane', needed[0][1])
        if self.customer is None:
            self.customer = await self._find_customer(said)
        if 'termin_diagnostyki' not in said:
            raise Question('termin', 'Na kiedy umówić diagnostykę? Podaj dzień i godzinę.')
        if self.preview is not None and self._left() > MIN_LEFT_SECONDS:
            return
        self.preview = None
        plan = bridge.IntakePlan(customer=self._customer_part(said), vehicle=self._vehicle_part(said), diagnostic_slot=await self._slot(said),
                                 order=bridge.OrderInput(title=self._title(said['usterka']), complaint=said['usterka'], priority='NORMALNY', mileage=said.get('przebieg')))
        preview = await self.client.preview(plan)
        if abs(self.client.skew) > bridge.MAX_SKEW_SECONDS:
            raise BridgeError('CLOCK_SKEW')  # could never be confirmed, so do not ask
        self.preview = preview

    async def _find_vehicle(self, said):
        found, truncated = {}, False
        for field, name in (('plate', 'rejestracja'), ('vin', 'vin')):
            if name in said:
                result = await self.client.search_vehicles(field, said[name])
                truncated |= result.truncated
                found.update({row.ref: row for row in result.matches})
        rows = list(found.values())
        if truncated and len(rows) < 2:
            raise Question('auto', 'AutoLogika pokazała tylko część pasujących aut. Podaj pełny VIN.')
        if not rows:
            return NEW
        if len(rows) > 1:
            text = 'W bazie pasuje kilka aut. ' + ('Jest ich więcej niż na liście, podaj VIN albo pełny numer. ' if truncated or len(rows) > MAX_OPTIONS else '') + 'Które to auto?'
            raise Question('auto', text, self._options('vehicle', rows, _car))
        row = rows[0]
        differs = [name for name, theirs in (('marka', row.make), ('model', row.model), ('rejestracja', row.plate)) if name in said and theirs and not self._alike(said[name], theirs, name)]
        if 'vin' in said and row.vin_hint and not said['vin'].endswith(row.vin_hint.upper()):
            differs.append('VIN')
        if differs:
            raise Question('auto', f'W bazie pod tymi danymi jest {_car(row)}. Nie zgadza się: {", ".join(differs)}. Czy to to auto, czy poprawić dane?',
                           self._options('vehicle', [row], _car))
        return row

    @staticmethod
    def _alike(said, theirs, name):
        said, theirs = (_fold(value).replace('volkswagen', 'vw') for value in (said, theirs))
        return said == theirs or name != 'rejestracja' and bool(said and theirs) and (said in theirs or theirs in said)

    async def _find_customer(self, said):
        by_name = await self.client.search_customers('name', said['klient'])
        by_phone = await self.client.search_customers('phone', said['telefon']) if 'telefon' in said else None
        names = {row.ref: row for row in by_name.matches}
        phones = {row.ref: row for row in by_phone.matches} if by_phone else {}
        if self.vehicle is not NEW:
            owner = names.get(self.vehicle.customer_ref) or phones.get(self.vehicle.customer_ref)
            if owner is not None:
                return owner
            more = ' Podaj pełne imię i nazwisko albo telefon.' if by_name.truncated else ''
            raise Question('klient', f'{_car(self.vehicle)} jest w bazie przypisane do innego klienta niż {said["klient"]}.{more} '
                                     'Popraw klienta albo numer auta. Zmianę właściciela zrób w AutoLogice.')
        both = [row for ref, row in names.items() if ref in phones]
        if len(both) == 1 and len(phones) == 1 and not by_phone.truncated:
            return both[0]
        rows = list({**phones, **names}.values())
        cut = by_name.truncated or bool(by_phone and by_phone.truncated)
        if not rows and cut:
            raise Question('klient', 'AutoLogika pokazała tylko część pasujących klientów. Podaj pełne imię i nazwisko albo telefon.')
        if not rows:
            return NEW
        many = cut or len(rows) > MAX_OPTIONS
        raise Question('klient', ('Pasuje wielu klientów, najlepiej podaj telefon. ' if many else '') + 'Czy to ktoś z bazy, czy nowy klient?',
                       self._options('customer', rows, _person, new='nowy klient: ' + said['klient']))

    def _customer_part(self, said):
        if self.customer is NEW:
            return bridge.CustomerNew(mode='new', name=said['klient'], phone=said.get('telefon'))
        hint = re.sub(r'\D', '', self.customer.phone_hint or '')
        if 'telefon' in said and not (hint and said['telefon'].endswith(hint)):
            self.notes.append('Klient jest już w bazie. Podany telefon nie zostanie zapisany, zmień go w AutoLogice.')
        return bridge.CustomerExisting(mode='existing', ref=self.customer.ref, version=self.customer.version)

    def _vehicle_part(self, said):
        if self.vehicle is NEW:
            return bridge.VehicleNew(mode='new', make=said['marka'], model=said.get('model'), plate=said.get('rejestracja'), vin=said.get('vin'))
        return bridge.VehicleExisting(mode='existing', ref=self.vehicle.ref, version=self.vehicle.version)

    @staticmethod
    def _title(complaint):
        return complaint if len(complaint) <= 120 else complaint[:120].rsplit(' ', 1)[0] + '…'

    async def _slot(self, said):
        capability = self.client.capability or await self.client.connect()
        start = datetime.fromisoformat(said['termin_diagnostyki']).replace(tzinfo=WARSAW)
        if start.timestamp() <= self.clock():
            raise Question('termin', 'Ten termin już minął. Na kiedy umówić diagnostykę?')
        # real minutes, also across a clock change; each end gets the offset valid at that moment
        end = datetime.fromtimestamp(start.timestamp() + 60 * capability.default_diagnostic_minutes, WARSAW)
        bays = [row for row in await self.client.resources() if row.type == 'BAY']
        if not bays:
            raise Question('stanowisko', 'W AutoLogice nie ma czynnego stanowiska. Dodaj je tam i spróbuj ponownie.')
        if self.draft.bay:
            named = [row for row in bays if _fold(row.label) == _fold(self.draft.bay)] or [row for row in bays if _fold(self.draft.bay) and _fold(self.draft.bay) in _fold(row.label)]
            if len(named) != 1:
                raise Question('stanowisko', 'Które stanowisko? Są: ' + ', '.join(row.label for row in (named or bays)[:MAX_BAYS]) + '.')
            bays = named
        codes = set()
        for bay in bays[:MAX_BAYS]:
            slot = bridge.Slot(start_at=start.isoformat(), end_at=end.isoformat(), bay_ref=bay.ref)
            result = await self.client.check_slot(slot)
            if result.available:
                return slot
            codes |= {conflict.code for conflict in result.conflicts}
        why = 'jest poza godzinami pracy' if codes == {'OUTSIDE_CALENDAR'} else 'jest zajęty'
        raise Question('termin', f'Termin {start:%d.%m} o {start:%H:%M} {why}' + (f' na stanowisku {bays[0].label}' if self.draft.bay else '') + '. Podaj inny.')

    def _left(self):
        """Seconds in which the preview is valid by both clocks: AutoLogika's, which forgets it, and ours, which signs."""
        return datetime.fromisoformat(self.preview.expires_at).timestamp() - self.clock() - max(self.client.skew, 0)

    async def _confirm(self, question, turn_id, channel):
        async with self.lock:
            preview = self.preview
            if preview is None or question != preview.operation_id:
                return self._reply('blad', 'To pytanie jest już nieaktualne. Przeczytaj dane jeszcze raz.')
            blocked = await self._unsettled(skip=preview.operation_id)
            if blocked:
                return blocked
            if self.preview is not preview:  # closed elsewhere meanwhile: a fresh question is needed
                return await self._next()
            # Last checks: nothing is awaited from here until the operation is signed and written down.
            if self._left() <= MIN_LEFT_SECONDS:
                blocked = await self._unsettled()  # first: it may have been saved by an earlier attempt
                if blocked:
                    return blocked
                self.preview = None
                return await self._next()  # asks again, about a fresh preview
            if any(row.operation_id != preview.operation_id for row in self.journal.open()):
                return self._waiting('not_saved')  # another conversation has just sent its own
            sent = Sent(preview.operation_id, preview.plan_sha256, preview.generation)
            earlier = self.mine == sent
            try:
                proof = self.sign(preview, turn_id, channel, datetime.fromisoformat(preview.expires_at).timestamp())
            except BridgeError as exc:  # disconnected during the conversation: nothing is signed or sent
                return self._refused(exc)
            self.journal.add(sent)  # before anything is sent; if this fails, nothing is sent
            self.mine = sent
            try:
                outcome = await self.client.commit(preview, proof)
            except BridgeError as exc:  # refused on this side, nothing went out
                if not earlier:
                    self.journal.remove(sent.operation_id, 'refused')
                    self.mine = None
                return self._refused(exc)
            if outcome.state == 'saved':
                return self._saved(outcome.receipt)
            if outcome.state == 'expired':
                self.journal.remove(sent.operation_id, 'expired')
                self.mine = self.preview = None
                return await self._next()
            if not earlier and outcome.error is not None and outcome.error.code in ANSWERED:
                self.journal.remove(sent.operation_id, 'refused')
                self.mine = None
                return self._refused(outcome.error)
            if outcome.state == 'not_saved':
                return self._reply('potwierdz', 'Nie udało się zapisać. Spróbować jeszcze raz? ' + bridge.spoken(preview.display), wymaga_potwierdzenia=True)
            return {'etap': 'nieznany_wynik', 'zapisano_w_autologice': None,
                    'blad': 'Nie wiadomo, czy przyjęcie się zapisało. Nie dodawaj go drugi raz, zapytaj mnie o wynik za chwilę.'}

    def _saved(self, receipt):
        own = self.mine is not None and self.mine.operation_id == receipt.operation_id
        if own:
            self._reset()  # an intake left by an earlier conversation must not wipe what is being dictated now
        start = datetime.fromisoformat(receipt.appointment.start_at).astimezone(WARSAW)
        result = {'etap': 'zapisano', 'zapisano_w_autologice': True, 'numer_zlecenia': receipt.order.order_number, 'klient': receipt.customer.name,
                  'auto': _car(bridge.VehicleCandidate(ref=receipt.vehicle.ref, version=1, make=receipt.vehicle.make, model=receipt.vehicle.model,
                                                       plate=receipt.vehicle.plate, customer_ref=receipt.customer.ref)),
                  'usterka': receipt.order.complaint, 'termin_diagnostyki': f'{start:%Y-%m-%d %H:%M}'}
        self.journal.remove(receipt.operation_id, 'saved', result)
        if own:
            self.last = result
        return result
