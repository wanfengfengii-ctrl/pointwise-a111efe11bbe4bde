import json
from dataclasses import dataclass

from service_support import json_text


SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS statements (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        rider_id TEXT NOT NULL,
        day TEXT NOT NULL,
        body TEXT NOT NULL
    )''',
)


@dataclass(frozen=True)
class StatementSnapshot:
    statement_id: str
    body: dict

    def response(self):
        return {'statement_id': self.statement_id, **self.body}


class SnapshotStore:
    def __init__(self, db):
        self.db = db

    def issue(self, body):
        result = self.db.execute(
            'INSERT INTO statements(rider_id, day, body) VALUES (?, ?, ?)',
            (body['rider_id'], body['day'], json_text(body)),
        )
        return StatementSnapshot('S-' + str(result.lastrowid), body)

    def read(self, statement_id):
        prefix, separator, suffix = statement_id.partition('-')
        if prefix != 'S' or not separator or not suffix.isascii() or not suffix.isdigit() or len(suffix) > 19:
            return None
        sequence = int(suffix)
        if not 0 < sequence <= 2**63 - 1 or str(sequence) != suffix:
            return None
        row = self.db.execute('SELECT body FROM statements WHERE sequence = ?', (sequence,)).fetchone()
        return StatementSnapshot(statement_id, json.loads(row['body'])) if row else None
