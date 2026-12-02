import json
from dataclasses import asdict, dataclass

from service_support import json_text


SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS amendment_receipts (
        amendment_id TEXT PRIMARY KEY REFERENCES amendments(amendment_id),
        body TEXT NOT NULL
    )''',
)


@dataclass(frozen=True)
class AmendmentReceipt:
    amendment_id: str
    rider_id: str
    day: str
    ride_id: str
    before_quote_id: str
    after_quote_id: str
    expected_points: int
    net_points: int
    debits: list[dict]
    refund: dict | None
    ledger_sequences: list[int]


def issue_amendment_receipt(db, receipt: AmendmentReceipt):
    body = asdict(receipt)
    db.execute('INSERT INTO amendment_receipts VALUES (?, ?)', (receipt.amendment_id, json_text(body)))
    return body


def read_amendment_receipt(db, amendment_id):
    row = db.execute('SELECT body FROM amendment_receipts WHERE amendment_id = ?', (amendment_id,)).fetchone()
    return json.loads(row['body']) if row else None
