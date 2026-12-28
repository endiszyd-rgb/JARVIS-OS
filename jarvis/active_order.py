"""The AutoLogika order JARVIS and the owner are currently talking about ("to auto", "to zlecenie").

Only a pointer is kept (order number, car label, plate) with the AutoLogika address it belongs to and an expiry.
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


def load(c, source, now=None):
    """Current pointer, or None when absent, expired, unreadable or from another AutoLogika address."""
    now = time.time() if now is None else now
    row = c.execute('SELECT value,updated FROM device_config WHERE id=?', (KEY,)).fetchone()
    if row is None or not 0 <= now - row[1] <= TTL_SECONDS:
        return None
    try:
        value = json.loads(row[0])
        if type(value['id']) is not int or value['id'] <= 0 or value['source'] != source:
            return None
        return {'id': value['id'], 'label': str(value['label'])}
    except (ValueError, KeyError, TypeError):
        return None


def save(c, order, source, now=None):
    now = time.time() if now is None else now
    value = json.dumps({'id': order['id'], 'label': label(order), 'source': source}, ensure_ascii=False)
    c.execute('INSERT INTO device_config VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value,'
              'revision=revision+1,updated=excluded.updated', (KEY, value, now))
    return {'id': order['id'], 'label': label(order)}


def clear(c):
    return c.execute('DELETE FROM device_config WHERE id=?', (KEY,)).rowcount > 0
