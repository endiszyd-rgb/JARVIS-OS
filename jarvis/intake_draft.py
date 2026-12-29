"""CL-104: a car intake dictated over several sentences ("Jeep Kowalskiego… numer PO 1234A… nie, 1235A… stuka z przodu").

A draft only collects and checks what the owner said. It writes nothing to AutoLogika and is NOT yet offered to the
voice model: that needs the Bridge 2.0 contract (GPT-103) and confirmations (CL-106). ``digest`` identifies the exact
content, so a confirmation given for one version cannot be used after a correction.

Each conversation works on its own draft. When a conversation ends early the draft is parked and may be taken over,
once and only on request, by a later conversation. Customer data stays in memory: nothing is written to disk or logs.
"""
from datetime import datetime, timedelta
import hashlib
import json
import re
import threading
import time
import uuid
from zoneinfo import ZoneInfo

WARSAW = ZoneInfo('Europe/Warsaw')
TTL_SECONDS = 2 * 3600
MAX_PARKED = 5


def _string(value):
    """Lists, objects, numbers and booleans from the model are mistakes, not text to be printed into the order."""
    if not isinstance(value, str):
        raise ValueError('oczekiwano tekstu')
    return value


def _text(limit):
    def check(value):
        text = ' '.join(_string(value).split())
        if not text:
            raise ValueError('pusta wartość')
        if len(text) > limit:
            raise ValueError(f'za długie, najwyżej {limit} znaków')
        return text
    return check


def _plate(value):
    text = re.sub(r'[\s.-]', '', _string(value)).upper()
    if not re.fullmatch(r'[A-Z0-9]{3,10}', text) or not re.search(r'\d', text):
        raise ValueError('to nie wygląda na numer rejestracyjny, powtórz znak po znaku')
    return text


def _vin(value):
    # the same rule as AutoLogika (electron/record-editing.cjs): 17 characters without I, O and Q
    text = re.sub(r'\s', '', _string(value)).upper()
    if not re.fullmatch(r'[A-HJ-NPR-Z0-9]{17}', text):
        raise ValueError(f'VIN musi mieć 17 znaków bez I, O i Q (jest {len(text)})')
    return text


def _phone(value):
    text = re.sub(r'[\s().-]', '', _string(value))
    if not re.fullmatch(r'\+?\d{9,15}', text):
        raise ValueError('numer telefonu musi mieć co najmniej 9 cyfr')
    return text


def _mileage(value):
    if isinstance(value, bool):
        raise ValueError('przebieg musi być liczbą')
    if isinstance(value, str):
        value = re.sub(r'\s|km$', '', value.strip().lower())
        if not value.isdecimal():
            raise ValueError('przebieg musi być liczbą')
    number = float(value)
    if not number.is_integer() or not 0 <= number <= 2_000_000:
        raise ValueError('przebieg poza zakresem 0–2 000 000 km')
    return int(number)


def _appointment(value, now):
    """Local Warsaw time 'RRRR-MM-DD GG:MM'; a day without an hour is not a booking."""
    match = re.fullmatch(r'(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(?::00)?', _string(value).strip())
    if not match:
        raise ValueError('podaj dzień i godzinę')
    try:
        moment = datetime.fromisoformat(match[1] + 'T' + match[2]).replace(tzinfo=WARSAW)
    except ValueError:
        raise ValueError('nie ma takiej daty') from None
    if moment.astimezone(ZoneInfo('UTC')).astimezone(WARSAW).replace(tzinfo=None) != moment.replace(tzinfo=None):
        raise ValueError('ta godzina nie istnieje (zmiana czasu)')
    if moment.utcoffset() != moment.replace(fold=1).utcoffset():
        raise ValueError('ta godzina wypada tej nocy dwa razy (zmiana czasu), podaj inną')
    if moment <= now:
        raise ValueError('ten termin już minął')
    if moment > now + timedelta(days=366):
        raise ValueError('termin jest za ponad rok')
    return moment.strftime('%Y-%m-%dT%H:%M')


CHECKS = {'klient': _text(120), 'telefon': _phone, 'marka': _text(60), 'model': _text(60), 'rejestracja': _plate, 'vin': _vin,
          'przebieg': _mileage, 'usterka': _text(2000), 'termin_diagnostyki': _appointment}
QUESTIONS = (('klient', 'Kto jest klientem?'), ('marka', 'Jaka marka, i model, jeśli go znasz?'),
             ('rejestracja', 'Jaki numer rejestracyjny?'), ('usterka', 'Co się dzieje z autem?'))


class Draft:
    def __init__(self):
        self.id = str(uuid.uuid4())
        self.fields = {}
        self.bay = None  # the bay the owner asked for by name; found in AutoLogika only later
        self.revision = 0
        self.touched = time.monotonic()
        self.moved = False  # parked: this object is dead, only the parked copy lives on
        self.lock = threading.Lock()  # an update finishes before parking or is refused, never lands in the parked copy

    def update(self, changes, now=None):
        """Apply every valid field; report each refused one. A refused correction removes the old value, because the
        owner has just said it is wrong. ``None`` clears a field."""
        with self.lock:
            if self.moved:
                raise ValueError('ten szkic jest już odłożony')
            return self._update(changes, now or datetime.now(WARSAW))

    def _update(self, changes, now):
        accepted, refused = {}, {}
        before = dict(self.fields)
        for name, value in (changes if isinstance(changes, dict) else {}).items():
            if name not in CHECKS:
                refused[str(name)[:40]] = 'nieznane pole'
                continue
            if value is None:
                self.fields.pop(name, None)
                continue
            try:
                self.fields[name] = accepted[name] = CHECKS[name](value, now) if name == 'termin_diagnostyki' else CHECKS[name](value)
            except (ValueError, TypeError, OverflowError) as exc:
                self.fields.pop(name, None)
                refused[name] = str(exc) if isinstance(exc, ValueError) else 'nieprawidłowa wartość'
        if self.fields != before:
            self.revision += 1
        self.touched = time.monotonic()
        return {'przyjeto': accepted, 'odrzucono': refused}

    def missing(self):
        return [name for name, _ in QUESTIONS if name not in self.fields and not (name == 'rejestracja' and 'vin' in self.fields)]

    def status(self):
        missing = self.missing()
        return {'dane': dict(self.fields), 'brakuje': missing, 'zapisano_w_autologice': False,
                **({'pytanie': dict(QUESTIONS)[missing[0]]} if missing else {})}

    def digest(self):
        """Fingerprint of this exact content; refuses an incomplete draft so it can never be confirmed."""
        if self.moved:
            raise ValueError('ten szkic jest już odłożony')
        if self.missing():
            raise ValueError('szkic niekompletny')
        body = json.dumps({'id': self.id, 'revision': self.revision, 'fields': self.fields}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(body.encode('utf-8')).hexdigest()


class Parking:
    """Unfinished drafts of ended conversations, separate for each owner account."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.drafts = {}
        self.timer = None

    def _fresh(self, owner):
        now = self.clock()
        for name in list(self.drafts):
            self.drafts[name] = [row for row in self.drafts[name] if now - row[0] <= TTL_SECONDS]
            if not self.drafts[name]:
                del self.drafts[name]
        return self.drafts.get(owner, [])

    def purge(self):
        """Drop expired customer data of every account; also runs by itself, so it does not wait for the next call."""
        with self.lock:
            self._fresh(None)
            self._schedule()

    def _schedule(self):
        if self.timer is not None:
            self.timer.cancel()
            self.timer = None
        if self.drafts:
            oldest = min(row[0] for rows in self.drafts.values() for row in rows)
            self.timer = threading.Timer(max(1, oldest + TTL_SECONDS - self.clock() + 1), self.purge)
            self.timer.daemon = True
            self.timer.start()

    def park(self, owner, draft):
        """End the conversation's hold on the draft: a copy is kept, the caller's object can no longer change it."""
        with self.lock, draft.lock:
            if not draft.fields or draft.moved:
                return False
            kept = Draft()
            kept.id, kept.fields, kept.revision, kept.touched = draft.id, dict(draft.fields), draft.revision, draft.touched
            kept.bay = draft.bay
            draft.moved = True
            others = [row for row in self._fresh(owner) if row[1].id != draft.id]
            self.drafts[owner] = (others + [(self.clock(), kept)])[-MAX_PARKED:]
            self._schedule()
        return True

    def waiting(self, owner):
        with self.lock:
            return [{'id': draft.id, 'auto': ' '.join(str(draft.fields[k]) for k in ('marka', 'model', 'rejestracja') if k in draft.fields) or 'auto bez danych',
                     'brakuje': draft.missing()} for _, draft in self._fresh(owner)]

    def take(self, owner, draft_id):
        """Hand a draft to exactly one conversation; None when it is gone, expired or belongs to someone else."""
        with self.lock:
            rows = self._fresh(owner)
            found = next((row for row in rows if row[1].id == draft_id), None)
            if found is None:
                return None
            self.drafts[owner] = [row for row in rows if row is not found]
            self._fresh(owner)
            self._schedule()
            return found[1]
