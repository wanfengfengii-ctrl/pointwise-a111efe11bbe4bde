from dataclasses import dataclass

from pricing.day import rider_day_key
from service_support import Problem, nonempty, points_value, require_fields


SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS wallet_ledger (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        operation_id TEXT NOT NULL UNIQUE,
        kind TEXT NOT NULL CHECK (kind IN ('debit', 'refund')),
        rider_id TEXT NOT NULL REFERENCES wallet_accounts(rider_id),
        day TEXT NOT NULL,
        ride_id TEXT NOT NULL,
        points INTEGER NOT NULL CHECK (points > 0),
        quote_id TEXT NOT NULL,
        source_operation_id TEXT REFERENCES wallet_ledger(operation_id),
        CHECK ((kind = 'debit') = (source_operation_id IS NULL))
    )''',
    'CREATE INDEX IF NOT EXISTS wallet_day_order ON wallet_ledger(rider_id, day, sequence)',
    'CREATE INDEX IF NOT EXISTS wallet_refund_source ON wallet_ledger(source_operation_id)',
    "CREATE UNIQUE INDEX IF NOT EXISTS wallet_original_ride ON wallet_ledger(ride_id) WHERE kind = 'debit'",
)


@dataclass(frozen=True)
class LedgerEntry:
    sequence: int
    operation_id: str
    kind: str
    rider_id: str
    day: str
    ride_id: str
    points: int
    quote_id: str
    source_operation_id: str | None


def payment_fields(body, kind):
    fields = ('operation_id', 'kind', 'rider_id', 'day', 'ride_id', 'points', 'quote_id')
    if kind == 'refund':
        fields += ('source_operation_id',)
    require_fields(body, fields)
    if body['kind'] != kind:
        raise Problem(400, 'invalid_payment_kind')
    rider_id, day = rider_day_key(body['rider_id'], body['day'])
    normalized = {
        'operation_id': nonempty(body['operation_id'], 'operation_id'),
        'kind': kind, 'rider_id': rider_id, 'day': day,
        'ride_id': nonempty(body['ride_id'], 'ride_id'),
        'points': points_value(body['points']),
        'quote_id': nonempty(body['quote_id'], 'quote_id'),
    }
    if kind == 'refund':
        normalized['source_operation_id'] = nonempty(body['source_operation_id'], 'source_operation_id')
    return normalized


def append_entry(db, request):
    db.execute(
        '''INSERT INTO wallet_ledger(operation_id, kind, rider_id, day, ride_id, points, quote_id,
                                     source_operation_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
        (request['operation_id'], request['kind'], request['rider_id'], request['day'],
         request['ride_id'], request['points'], request['quote_id'], request.get('source_operation_id')),
    )
    return read_entry(db, request['operation_id'])


def read_entry(db, operation_id):
    row = db.execute('SELECT * FROM wallet_ledger WHERE operation_id = ?', (operation_id,)).fetchone()
    return LedgerEntry(**dict(row)) if row else None


def read_ride_debit(db, ride_id):
    row = db.execute(
        "SELECT * FROM wallet_ledger WHERE ride_id = ? AND kind = 'debit'", (ride_id,),
    ).fetchone()
    return LedgerEntry(**dict(row)) if row else None


def read_day_entries(db, rider_id, day):
    rows = db.execute(
        'SELECT * FROM wallet_ledger WHERE rider_id = ? AND day = ? ORDER BY sequence', (rider_id, day),
    )
    return tuple(LedgerEntry(**dict(row)) for row in rows)


def refunded_points(db, operation_id):
    return db.execute(
        'SELECT COALESCE(SUM(points), 0) FROM wallet_ledger WHERE source_operation_id = ?',
        (operation_id,),
    ).fetchone()[0]


def net_points(entries):
    return sum(entry.points if entry.kind == 'debit' else -entry.points for entry in entries)
