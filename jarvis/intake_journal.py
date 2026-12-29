"""CL-104: operations sent to AutoLogika whose result JARVIS does not know yet, kept across a restart.

One row in ``device_config``; only identifiers and a hash, no customer data. It is written before anything is sent, in the
calling thread: between the last check and the entry nothing else may run. An unreadable row raises, so nothing is sent.
"""
import json
import time

from .intake_flow import Sent, Settled

KEY = 'bridge_operations'
FIELDS = {'operation_id', 'plan_sha256', 'generation'}


class StoredJournal(Settled):
    def __init__(self, db):
        """``db()``: context manager with a connection, committed on success."""
        super().__init__()
        self.db = db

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
        self._change(lambda rows: [r for r in rows if r['operation_id'] != sent.operation_id] + [vars(sent)])

    def remove(self, operation_id, why='owner', result=None):
        self._change(lambda rows: [r for r in rows if r['operation_id'] != operation_id])
        self._close(operation_id, why, result)

    def open(self):
        with self.db() as c:
            return [Sent(**row) for row in self._read(c)]
