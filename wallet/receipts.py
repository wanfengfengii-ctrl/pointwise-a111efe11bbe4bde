import json
from dataclasses import asdict, dataclass

from service_support import Problem, json_text
from wallet.ledger import LedgerEntry


SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS wallet_receipts (
        operation_id TEXT PRIMARY KEY REFERENCES wallet_ledger(operation_id),
        request TEXT NOT NULL,
        body TEXT NOT NULL
    )''',
)


@dataclass(frozen=True)
class PaymentReceipt:
    entry: LedgerEntry
    balance_after: int
    net_points_after: int

    @classmethod
    def from_body(cls, body):
        return cls(LedgerEntry(**body['entry']), body['balance_after'], body['net_points_after'])


def read_payment_receipt(db, operation_id):
    row = db.execute('SELECT body FROM wallet_receipts WHERE operation_id = ?', (operation_id,)).fetchone()
    return PaymentReceipt.from_body(json.loads(row['body'])) if row else None


def match_payment_request(db, request):
    row = db.execute(
        'SELECT request, body FROM wallet_receipts WHERE operation_id = ?', (request['operation_id'],),
    ).fetchone()
    if row is None:
        return None
    if row['request'] != json_text(request):
        raise Problem(409, 'payment_conflict')
    return PaymentReceipt.from_body(json.loads(row['body']))


def save_payment_receipt(db, request, receipt: PaymentReceipt):
    db.execute(
        'INSERT INTO wallet_receipts VALUES (?, ?, ?)',
        (request['operation_id'], json_text(request), json_text(asdict(receipt))),
    )
    return receipt
