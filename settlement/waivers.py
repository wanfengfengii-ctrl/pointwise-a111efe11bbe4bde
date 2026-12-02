import json
from dataclasses import dataclass

from pricing.day import rider_day_key
from rides.records import RideStore
from service_support import Problem, json_text, nonempty, require_fields, transaction
from settlement.wallet_client import WalletUnavailable, waiver_instruction


SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS waivers (
        waiver_id TEXT PRIMARY KEY,
        rider_id TEXT NOT NULL,
        day TEXT NOT NULL,
        request TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('pending', 'settled')),
        body TEXT
    )''',
    'CREATE INDEX IF NOT EXISTS waivers_by_day ON waivers(rider_id, day)',
)


def waiver_identity(waiver_id, rider_id, day):
    return {'waiver_id': waiver_id, 'rider_id': rider_id, 'day': day}


@dataclass(frozen=True)
class WaiverRecord:
    waiver_id: str
    rider_id: str
    day: str
    request: str
    state: str
    body: dict | None

    @classmethod
    def from_row(cls, row):
        return cls(row['waiver_id'], row['rider_id'], row['day'], row['request'], row['state'],
                   json.loads(row['body']) if row['body'] is not None else None)


def find_waiver(db, waiver_id):
    row = db.execute('SELECT * FROM waivers WHERE waiver_id = ?', (waiver_id,)).fetchone()
    return WaiverRecord.from_row(row) if row else None


def find_day_waiver(db, rider_id, day):
    """Return this rider-day's accepted waiver, pending or settled."""
    row = db.execute(
        'SELECT * FROM waivers WHERE rider_id = ? AND day = ? LIMIT 1', (rider_id, day),
    ).fetchone()
    return WaiverRecord.from_row(row) if row else None


def day_is_frozen(db, rider_id, day):
    return find_day_waiver(db, rider_id, day) is not None


def waiver_request(body):
    require_fields(body, ('waiver_id', 'rider_id', 'day'))
    rider_id, day = rider_day_key(body['rider_id'], body['day'])
    return waiver_identity(nonempty(body['waiver_id'], 'waiver_id'), rider_id, day)


def waiver_view(record):
    if record.state == 'settled':
        return record.body
    return {**waiver_identity(record.waiver_id, record.rider_id, record.day), 'status': 'pending'}


def settled_body(record, receipt):
    return {**waiver_identity(record.waiver_id, record.rider_id, record.day),
            'status': 'settled', 'receipt': receipt.body}


def _status_reply(record):
    return (200 if record.state == 'settled' else 202), waiver_view(record)


def _persist_settlement(database, waiver_id, receipt):
    with transaction(database, write=True) as db:
        current = find_waiver(db, waiver_id)
        if current is not None and current.state == 'pending':
            db.execute("UPDATE waivers SET state = 'settled', body = ? WHERE waiver_id = ?",
                       (json_text(settled_body(current, receipt)), waiver_id))
            current = find_waiver(db, waiver_id)
        return current


def _day_precondition(db, request):
    from settlement.amendments import has_pending_amendment
    rides = RideStore(db).list_day(request['rider_id'], request['day'])
    if not rides:
        raise Problem(422, 'no_day_rides')
    if any(not ride.completed for ride in rides):
        raise Problem(422, 'day_ride_open')
    if has_pending_amendment(db, request['rider_id'], request['day']):
        raise Problem(422, 'day_amendment_pending')
    return rides


def _verify_day_debits(wallet, request, rides):
    """Every completed ride of the rider-day must already carry its wallet debit."""
    for ride in rides:
        try:
            receipt = wallet.read_receipt('D:' + ride.ride_id)
        except WalletUnavailable as exc:
            raise Problem(503, 'wallet_unavailable') from exc
        entry = None if receipt is None else receipt.entry
        if entry is None or (entry.get('kind'), entry.get('rider_id'), entry.get('day'),
                             entry.get('ride_id')) != ('debit', request['rider_id'],
                                                       request['day'], ride.ride_id):
            raise Problem(422, 'ride_not_debited')


def waive(database, wallet, body):
    request = waiver_request(body)
    waiver_id = request['waiver_id']
    with transaction(database) as db:
        record = find_waiver(db, waiver_id)
        if record is None and find_day_waiver(db, request['rider_id'], request['day']) is not None:
            # A different waiver number for the same rider-day is refused outright.
            raise Problem(409, 'day_waiver_exists')
        if record is None:
            rides = _day_precondition(db, request)
        else:
            rides = None
    if record is not None:
        if (record.rider_id, record.day) != (request['rider_id'], request['day']):
            raise Problem(409, 'waiver_conflict')
        if record.state == 'settled':
            return 200, waiver_view(record)
        if record.request != json_text(request):
            raise Problem(409, 'waiver_conflict')
    else:
        _verify_day_debits(wallet, request, rides)
        with transaction(database, write=True) as db:
            # Another acceptance may have landed while the wallet was read.
            if find_waiver(db, waiver_id) is not None:
                raise Problem(409, 'waiver_conflict')
            if find_day_waiver(db, request['rider_id'], request['day']) is not None:
                raise Problem(409, 'day_waiver_exists')
            _day_precondition(db, request)
            db.execute(
                "INSERT INTO waivers VALUES (?, ?, ?, ?, 'pending', NULL)",
                (request['waiver_id'], request['rider_id'], request['day'], json_text(request)),
            )
            record = find_waiver(db, waiver_id)
    try:
        receipt = wallet.waive(waiver_instruction(waiver_id, record.rider_id, record.day))
    except WalletUnavailable:
        # The reply was lost or the wallet cannot answer: only a pending result is reportable.
        return _status_reply(record)
    current = _persist_settlement(database, waiver_id, receipt)
    return _status_reply(current)


def waiver_status(database, wallet, waiver_id):
    waiver_id = nonempty(waiver_id, 'waiver_id')
    with transaction(database) as db:
        record = find_waiver(db, waiver_id)
    if record is None:
        raise Problem(404, 'waiver_not_found')
    if record.state == 'settled':
        return 200, waiver_view(record)
    try:
        receipt = wallet.read_waiver(waiver_id)
    except WalletUnavailable:
        return _status_reply(record)
    if receipt is None:
        return _status_reply(record)
    current = _persist_settlement(database, waiver_id, receipt)
    return _status_reply(current)


def effective_waiver(db, wallet, rider_id, day):
    """Return the fixed group receipt when the day waiver is in force, else None.

    A pending record whose wallet answer was lost counts as in force once the wallet can
    be read back; unreadable wallet evidence leaves the outcome unknown.
    """
    record = find_day_waiver(db, rider_id, day)
    if record is None:
        return None
    if record.state == 'settled':
        return record.body['receipt']
    try:
        receipt = wallet.read_waiver(record.waiver_id)
    except WalletUnavailable as exc:
        raise Problem(503, 'waiver_unresolved') from exc
    return None if receipt is None else receipt.body
