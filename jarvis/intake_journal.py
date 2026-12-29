"""CL-104: operations sent to AutoLogika whose result JARVIS does not know yet, kept across a restart.

One row in ``device_config``; only identifiers, a hash and the time, no customer data. It is written before anything is sent, in the
calling thread: between the last check and the entry nothing else may run. An unreadable row raises, so nothing is sent.
"""
import json
import math
import time

from .intake_flow import Sent, Settled

KEY = 'bridge_operations'
FIELDS = {'operation_id', 'plan_sha256', 'generation', 'sent_at'}
SETTLE_SECONDS = 600   # a preview lives 5 minutes: after twice that a delayed request can no longer be saved


class TooEarly(Exception):
    """``seconds``: how long the owner still has to wait before his check means anything."""

    def __init__(self, seconds):
        super().__init__(seconds)
        self.seconds = seconds


class StoredJournal(Settled):
    def __init__(self, db, monotonic=time.monotonic):
        """``db()``: context manager with a connection, committed on success."""
        super().__init__()
        self.db, self.monotonic = db, monotonic
        self.started, self.attempts = monotonic(), {}  # not by the clock: on a Raspberry Pi it may jump

    @staticmethod
    def _read(c):
        row = c.execute('SELECT value FROM device_config WHERE id=?', (KEY,)).fetchone()
        rows = json.loads(row[0]) if row else []
        if not isinstance(rows, list) or not all(isinstance(r, dict) and set(r) == FIELDS and all(isinstance(v, str) for v in r.values()) for r in rows):
            raise ValueError('Unreadable list of operations sent to AutoLogika')
        return rows

    def _change(self, change):
        with self.db() as c:
            c.execute('BEGIN IMMEDIATE')
            rows = self._read(c)
            changed = change(rows)
            if changed == rows:
                return
            if changed:
                c.execute('INSERT INTO device_config VALUES(?,?,1,?) ON CONFLICT(id) DO UPDATE SET value=excluded.value,revision=revision+1,updated=excluded.updated',
                          (KEY, json.dumps(changed), time.time()))
            else:
                c.execute('DELETE FROM device_config WHERE id=?', (KEY,))

    def add(self, sent):
        self.attempts[sent.operation_id] = self.monotonic()
        def change(rows):
            first = next((r['sent_at'] for r in rows if r['operation_id'] == sent.operation_id), time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
            return [r for r in rows if r['operation_id'] != sent.operation_id] + [{**vars(sent), 'sent_at': first}]
        self._change(change)

    def remove(self, operation_id, why='owner', result=None):
        self._change(lambda rows: [r for r in rows if r['operation_id'] != operation_id])
        self.attempts.pop(operation_id, None)
        self._close(operation_id, why, result)

    def open(self):
        with self.db() as c:
            return [Sent(**{k: v for k, v in row.items() if k != 'sent_at'}) for row in self._read(c)]

    def _wait(self, operation_id):
        return max(0, math.ceil(SETTLE_SECONDS - (self.monotonic() - self.attempts.get(operation_id, self.started))))

    def unresolved(self):
        """For the panel: what the owner has to check in AutoLogika."""
        with self.db() as c:
            return [{'id': r['operation_id'], 'sent_at': r['sent_at'], 'wait_seconds': self._wait(r['operation_id'])} for r in self._read(c)]

    def checked(self, operation_id, found):
        """The owner looked in AutoLogika. ``found``: the order is there, so its draft must not be saved again.
        False when nothing waits under this number."""
        known = []
        def change(rows):
            known.extend(r for r in rows if r['operation_id'] == operation_id)
            if known and self._wait(operation_id):  # inside the transaction: a new attempt may have just been made
                raise TooEarly(self._wait(operation_id))
            return [r for r in rows if r['operation_id'] != operation_id]
        self._change(change)
        if known:
            self.attempts.pop(operation_id, None)
            self._close(operation_id, 'found' if found else 'owner', None)
        return bool(known)
