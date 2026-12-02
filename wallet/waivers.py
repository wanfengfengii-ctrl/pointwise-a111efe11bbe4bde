import json

from pricing.day import rider_day_key
from service_support import Problem, json_text, nonempty, require_fields
from wallet.balances import apply_refund
from wallet.ledger import append_entry, read_day_entries, refunded_points


SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS waiver_receipts (
        waiver_id TEXT PRIMARY KEY,
        request TEXT NOT NULL,
        body TEXT NOT NULL
    )''',
)


def waiver_fields(body):
    require_fields(body, ('waiver_id', 'rider_id', 'day'))
    rider_id, day = rider_day_key(body['rider_id'], body['day'])
    return {
        'waiver_id': nonempty(body['waiver_id'], 'waiver_id'),
        'rider_id': rider_id,
        'day': day,
    }


def read_waiver_receipt(db, waiver_id):
    row = db.execute('SELECT body FROM waiver_receipts WHERE waiver_id = ?', (waiver_id,)).fetchone()
    return json.loads(row['body']) if row else None


def match_waiver_request(db, request):
    row = db.execute(
        'SELECT request, body FROM waiver_receipts WHERE waiver_id = ?', (request['waiver_id'],),
    ).fetchone()
    if row is None:
        return None
    if row['request'] != json_text(request):
        raise Problem(409, 'waiver_conflict')
    return json.loads(row['body'])


def _save_waiver_receipt(db, request, receipt):
    db.execute(
        'INSERT INTO waiver_receipts VALUES (?, ?, ?)',
        (request['waiver_id'], json_text(request), json_text(receipt)),
    )
    return receipt


def waive_day(db, request):
    previous = match_waiver_request(db, request)
    if previous is not None:
        return previous
    debits = [
        entry for entry in read_day_entries(db, request['rider_id'], request['day'])
        if entry.kind == 'debit'
    ]
    if not debits:
        raise Problem(422, 'no_day_debits')
    refunds = []
    for debit in debits:
        remaining = debit.points - refunded_points(db, debit.operation_id)
        if remaining:
            refund = append_entry(db, {
                'operation_id': 'WR:' + request['waiver_id'] + ':' + debit.ride_id,
                'kind': 'refund', 'rider_id': request['rider_id'], 'day': request['day'],
                'ride_id': debit.ride_id, 'points': remaining, 'quote_id': debit.quote_id,
                'source_operation_id': debit.operation_id,
            })
            apply_refund(db, request['rider_id'], remaining)
            refunds.append({
                'ride_id': debit.ride_id, 'source_operation_id': debit.operation_id,
                'points': remaining, 'operation_id': refund.operation_id,
            })
        else:
            refunds.append({
                'ride_id': debit.ride_id, 'source_operation_id': debit.operation_id,
                'points': 0, 'operation_id': None,
            })
    receipt = {**request, 'refunds': refunds}
    return _save_waiver_receipt(db, request, receipt)
