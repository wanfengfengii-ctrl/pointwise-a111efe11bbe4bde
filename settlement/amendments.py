import json
from dataclasses import asdict, dataclass

from pricing.day import rider_day_key
from pricing.quotes import QuoteStore, quote
from pricing.revisions import read_revision, reprice_transfer
from rides.records import RideStore
from rides.transfers import confirm_transfer
from service_support import Problem, json_text, nonempty, require_fields, transaction
from settlement.receipts import AmendmentReceipt, issue_amendment_receipt, read_amendment_receipt
from settlement.reconciliation import reconcile_confirmed_debits
from settlement.wallet_client import debit_instruction


SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS amendments (
        amendment_id TEXT PRIMARY KEY,
        rider_id TEXT NOT NULL,
        day TEXT NOT NULL,
        request TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('pending', 'settled')),
        refund_plan TEXT
    )''',
    'CREATE INDEX IF NOT EXISTS amendments_by_day ON amendments(rider_id, day)',
    "CREATE UNIQUE INDEX IF NOT EXISTS pending_amendment_by_day ON amendments(rider_id, day) WHERE state = 'pending'",
)


@dataclass(frozen=True)
class AmendmentRequest:
    amendment_id: str
    rider_id: str
    day: str
    ride_id: str
    predecessor_id: str

    @classmethod
    def from_body(cls, body):
        require_fields(body, ('amendment_id', 'rider_id', 'day', 'ride_id', 'predecessor_id'))
        rider_id, day = rider_day_key(body['rider_id'], body['day'])
        return cls(nonempty(body['amendment_id'], 'amendment_id'), rider_id, day,
                   nonempty(body['ride_id'], 'ride_id'), nonempty(body['predecessor_id'], 'predecessor_id'))


@dataclass(frozen=True)
class AmendmentRecord:
    request: AmendmentRequest
    state: str
    refund_plan: dict | None

    @classmethod
    def from_row(cls, row):
        plan = row['refund_plan']
        return cls(AmendmentRequest(**json.loads(row['request'])), row['state'],
                   json.loads(plan) if plan is not None else None)


def find_amendment(db, amendment_id):
    row = db.execute('SELECT * FROM amendments WHERE amendment_id = ?', (amendment_id,)).fetchone()
    return AmendmentRecord.from_row(row) if row else None


def find_day_amendments(db, rider_id, day):
    rows = db.execute(
        'SELECT * FROM amendments WHERE rider_id = ? AND day = ? ORDER BY rowid', (rider_id, day),
    )
    return tuple(AmendmentRecord.from_row(row) for row in rows)


def has_pending_amendment(db, rider_id, day):
    return db.execute(
        "SELECT 1 FROM amendments WHERE rider_id = ? AND day = ? AND state = 'pending'", (rider_id, day),
    ).fetchone() is not None


def amendment_view(db, record):
    request = record.request
    revision = read_revision(db, request.amendment_id)
    view = {
        **asdict(request), 'status': record.state,
        'before_quote_id': revision.before.quote_id, 'after_quote_id': revision.after.quote_id,
        'before_points': revision.before.total_points, 'expected_points': revision.after.total_points,
    }
    if record.state == 'settled':
        view['receipt'] = read_amendment_receipt(db, request.amendment_id)
    return view


def _register_amendment(db, request):
    rides = RideStore(db)
    ride = rides.get(request.ride_id)
    if ride is None or (ride.rider_id, ride.day) != (request.rider_id, request.day):
        raise Problem(404, 'ride_not_found')
    if has_pending_amendment(db, request.rider_id, request.day):
        raise Problem(409, 'day_amendment_pending')
    before = quote(db, request.rider_id, request.day)
    confirm_transfer(rides, ride, request.predecessor_id)
    reprice_transfer(db, request.amendment_id, request.ride_id, before)
    db.execute(
        "INSERT INTO amendments VALUES (?, ?, ?, ?, 'pending', NULL)",
        (request.amendment_id, request.rider_id, request.day, json_text(asdict(request))),
    )
    return AmendmentRecord(request, 'pending', None)


def _original_commands(db, revision):
    store = QuoteStore(db)
    commands = []
    for line in revision.before.lines:
        quote_id, initial = store.original_ride_line(line.ride_id)
        commands.append(debit_instruction(revision.before.rider_id, revision.before.day,
                                          initial.ride_id, quote_id, initial.points))
    return commands


def amend(database, wallet, body):
    request = AmendmentRequest.from_body(body)
    amendment_id = request.amendment_id
    with transaction(database, write=True) as db:
        record = find_amendment(db, amendment_id)
        if record is None:
            record = _register_amendment(db, request)
        elif record.request != request:
            raise Problem(409, 'amendment_conflict')
        if record.state == 'settled':
            return amendment_view(db, record)
        revision = read_revision(db, amendment_id)
        commands = _original_commands(db, revision)

    def save_plan(plan):
        with transaction(database, write=True) as db:
            db.execute(
                'UPDATE amendments SET refund_plan = ? WHERE amendment_id = ? AND refund_plan IS NULL',
                (json_text(plan), amendment_id),
            )
            return find_amendment(db, amendment_id).refund_plan

    result = reconcile_confirmed_debits(wallet, revision, commands, record.refund_plan, save_plan)
    with transaction(database, write=True) as db:
        current = find_amendment(db, amendment_id)
        if current.state == 'pending' and result is not None:
            issue_amendment_receipt(db, AmendmentReceipt(
                amendment_id, request.rider_id, request.day, request.ride_id,
                revision.before.quote_id, revision.after.quote_id, revision.after.total_points,
                result.net_points, [debit.body for debit in result.debits],
                result.refund.body if result.refund is not None else None, list(result.ledger_sequences),
            ))
            db.execute("UPDATE amendments SET state = 'settled' WHERE amendment_id = ?", (amendment_id,))
            current = find_amendment(db, amendment_id)
        return amendment_view(db, current)
