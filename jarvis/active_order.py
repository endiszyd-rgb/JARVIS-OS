"""The AutoLogika order JARVIS and the owner are currently talking about ("to auto", "to zlecenie").

Every conversation has its own pointer (``Pointer``), so two devices never redirect each other. The last pointer is
also stored, only as a starting point for the next conversation, and is then reported as coming from the previous one.
A pointer is an order number, car label and plate, bound to one revision of the AutoLogika connection, with an expiry.
Status, notes and parts are always read again from AutoLogika, so a stale pointer never becomes stale data.
The pointer is a convenience for reading; an operation that writes must still name its order explicitly.
"""
import json
import threading
import time

KEY = 'active_order'
TTL_SECONDS = 4 * 3600


def label(order):
    car = ' '.join(str(order.get(k)) for k in ('make', 'model') if order.get(k))[:80] or str(order.get('title') or 'zlecenie')[:80]
    plate = str(order.get('plate') or '')[:20]
    # one line: this text also goes into the conversation instructions as data
    return ' '.join((car + (f' ({plate})' if plate else '')).split())


def valid(value, source, now=None):
    now = time.time() if now is None else now
    return value is not None and value['source'] == source and 0 <= now - value['at'] <= TTL_SECONDS


def load(c, source, now=None):
    """Last stored pointer, or None when absent, expired, unreadable or from another AutoLogika connection."""
    row = c.execute('SELECT value,updated FROM device_config WHERE id=?', (KEY,)).fetchone()
    if row is None:
        return None
    try:
        value = json.loads(row[0])
        if type(value['id']) is not int or value['id'] <= 0:
            return None
        value = {'id': value['id'], 'label': str(value['label']), 'source': value['source'], 'at': row[1]}
    except (ValueError, KeyError, TypeError):
        return None
    return value if valid(value, source, now) else None


def save(c, value):
    c.execute('INSERT INTO device_config VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value,'
              'revision=revision+1,updated=excluded.updated',
              (KEY, json.dumps({k: value[k] for k in ('id', 'label', 'source')}, ensure_ascii=False), value['at']))


def clear(c, value):
    """Remove the stored pointer only while it still names the same order of the same AutoLogika connection.
    Called inside the caller's transaction, so the comparison and the removal are one step."""
    row = c.execute('SELECT value FROM device_config WHERE id=?', (KEY,)).fetchone()
    try:
        stored = json.loads(row[0]) if row else None
        if stored is None or (stored['id'], stored['source']) != (value['id'], value['source']):
            return False
    except (ValueError, KeyError, TypeError):
        pass  # unreadable: safe to drop
    return c.execute('DELETE FROM device_config WHERE id=?', (KEY,)).rowcount > 0


class Pointer:
    """One conversation's current order.

    ``Pointer(load(...))`` takes the previous conversation's order once, at the start. Nothing another conversation
    does later can change it; the same object also feeds the conversation instructions.
    """

    def __init__(self, previous=None):
        self.value = previous
        self.inherited = previous is not None  # until this conversation names a car itself
        # Connection whose order numbers this conversation has seen. A number from an earlier connection means another
        # car in the new one, so after a change only a new search (which returns new numbers) makes numbers usable.
        self.numbers_from = None
        # Commands of one conversation run in parallel. ``turn`` counts the ones that name or clear a car; a slower,
        # earlier command must not bring back the car the owner has just left.
        self.turn = 0
        self._lock = threading.Lock()  # remember() runs in a worker thread

    def begin(self):
        """Called first by a command that names or clears a car, before it waits for anything."""
        with self._lock:
            self.turn += 1
            return self.turn

    def current(self, source, now=None):
        return self.value if valid(self.value, source, now) else None

    def forget(self, turn=None):
        """Returns the dropped order; the caller then removes the saved copy with ``discard``."""
        with self._lock:
            if turn is not None and turn != self.turn:
                return None
            dropped, self.value, self.inherited = self.value, None, False
            return dropped

    def discard(self, c, dropped):
        """Remove the saved copy of a dropped order, so the next conversation does not start with it. Kept when this
        conversation has chosen the same order again, or another conversation saved a different one."""
        with self._lock:
            if not (self.value and (self.value['id'], self.value['source']) == (dropped['id'], dropped['source'])):
                clear(c, dropped)

    def remember(self, c, order, source, now=None, chosen=True, turn=None):
        """Point at an order just read from ``source`` (the caller has checked the connection is still the same).
        ``chosen`` False: the inherited order was only read again, so it stays marked as inherited.
        ``turn`` of an earlier command than the newest one: the order is only described, nothing is changed."""
        value = {'id': order['id'], 'label': label(order), 'source': source, 'at': time.time() if now is None else now}
        closed = order.get('status') == 'WYDANE' or bool(order.get('archived_at'))
        with self._lock:
            if turn is not None and turn != self.turn:
                return None if closed else value
            if closed:
                if self.value and self.value['id'] == order['id']:
                    self.value, self.inherited = None, False
                clear(c, value)
                return None
            self.value = value
            self.inherited = self.inherited and not chosen
            save(c, value)
            return value
