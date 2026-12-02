from dataclasses import asdict, dataclass

from service_support import Problem
from wallet.balances import apply_refund
from wallet.ledger import append_entry, net_points, payment_fields, read_day_entries, read_entry, refunded_points
from wallet.receipts import PaymentReceipt, match_payment_request, save_payment_receipt


@dataclass(frozen=True)
class RefundRequest:
    operation_id: str
    kind: str
    rider_id: str
    day: str
    ride_id: str
    points: int
    quote_id: str
    source_operation_id: str

    @classmethod
    def from_body(cls, body):
        return cls(**payment_fields(body, 'refund'))


def refund(db, request: RefundRequest):
    command = asdict(request)
    previous = match_payment_request(db, command)
    if previous is not None:
        return previous
    source = read_entry(db, request.source_operation_id)
    scope = (request.rider_id, request.day, request.ride_id)
    if source is None or source.kind != 'debit' or (source.rider_id, source.day, source.ride_id) != scope:
        raise Problem(422, 'invalid_refund_source')
    remaining = source.points - refunded_points(db, source.operation_id)
    if request.points > remaining:
        raise Problem(422, 'refund_exceeds_source')
    balance = apply_refund(db, request.rider_id, request.points)
    entry = append_entry(db, command)
    net = net_points(read_day_entries(db, request.rider_id, request.day))
    return save_payment_receipt(db, command, PaymentReceipt(entry, balance, net))
