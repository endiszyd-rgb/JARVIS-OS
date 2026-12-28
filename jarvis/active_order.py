"""The AutoLogika order JARVIS and the owner are currently talking about ("to auto", "to zlecenie").

Every conversation has its own pointer (``Pointer``), so two devices never redirect each other. The last pointer is
also stored, only as a starting point for the next conversation, and is then reported as coming from the previous one.
A pointer is an order number, car label and plate, bound to one revision of the AutoLogika connection, with an expiry.
Status, notes and parts are always read again from AutoLogika, so a stale pointer never becomes stale data.
The pointer is a convenience for reading; an operation that writes must still name its order explicitly.
"""
import json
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


def clear(c, order_id=None):
    """Remove the stored pointer; with ``order_id`` only when it still names that order."""
    if order_id is not None:
        row = c.execute('SELECT value FROM device_config WHERE id=?', (KEY,)).fetchone()
        try:
            if row is None or json.loads(row[0])['id'] != order_id:
                return False
        except (ValueError, KeyError, TypeError):
            pass
    return c.execute('DELETE FROM device_config WHERE id=?', (KEY,)).rowcount > 0


class Pointer:
    """One conversation's current order. ``source`` identifies the AutoLogika connection the data was read from."""

    def __init__(self):
        self.value = None
        self.touched = False  # once this conversation named or dropped a car, the stored pointer no longer applies

    def current(self, c, source, now=None):
        """(pointer | None, inherited): inherited means it comes from the previous conversation."""
        if self.touched:
            return (self.value if valid(self.value, source, now) else None), False
        stored = load(c, source, now)
        return stored, stored is not None

    def forget(self):
        self.value, self.touched = None, True

    def remember(self, c, order, source, live_source, now=None):
        """Point at an order read from ``source``. A released order, or a connection changed while the answer was on
        its way (``live_source`` differs), leaves this conversation without a current order."""
        self.touched = True
        if order.get('status') == 'WYDANE' or order.get('archived_at'):
            if self.value is None or self.value['id'] == order['id']:
                self.value = None
            clear(c, order['id'])
            return None
        if source != live_source:
            self.value = None
            return None
        self.value = {'id': order['id'], 'label': label(order), 'source': source, 'at': time.time() if now is None else now}
        save(c, self.value)
        return self.value
