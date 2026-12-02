from dataclasses import asdict, dataclass

from service_support import Problem
from wallet.balances import apply_debit
from wallet.ledger import append_entry, net_points, payment_fields, read_day_entries, read_ride_debit
from wallet.receipts import PaymentReceipt, match_payment_request, save_payment_receipt


@dataclass(frozen=True)
class DebitRequest:
    operation_id: str
    kind: str
    rider_id: str
    day: str
    ride_id: str
    points: int
    quote_id: str

    @classmethod
    def from_body(cls, body):
        return cls(**payment_fields(body, 'debit'))


def debit(db, request: DebitRequest):
    command = asdict(request)
    previous = match_payment_request(db, command)
    if previous is not None:
        return previous
    if read_ride_debit(db, request.ride_id) is not None:
        raise Problem(409, 'ride_already_debited')
    balance = apply_debit(db, request.rider_id, request.points)
    entry = append_entry(db, command)
    net = net_points(read_day_entries(db, request.rider_id, request.day))
    return save_payment_receipt(db, command, PaymentReceipt(entry, balance, net))
