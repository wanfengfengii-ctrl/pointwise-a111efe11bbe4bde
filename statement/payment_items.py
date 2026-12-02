from dataclasses import dataclass

from service_support import Problem
from settlement.wallet_client import WalletDayLedger


@dataclass(frozen=True)
class StatementPaymentItem:
    sequence: int
    operation_id: str
    ride_id: str
    kind: str
    points: int
    quote_id: str
    source_operation_id: str | None


@dataclass(frozen=True)
class StatementPaymentTotals:
    debited_points: int
    refunded_points: int
    net_points: int


def build_payment_items(ledger: WalletDayLedger):
    items = tuple(
        StatementPaymentItem(entry['sequence'], entry['operation_id'], entry['ride_id'], entry['kind'],
                             entry['points'], entry['quote_id'], entry['source_operation_id'])
        for entry in sorted(ledger.entries, key=lambda entry: entry['sequence'])
    )
    debits = sum(item.points for item in items if item.kind == 'debit')
    refunds = sum(item.points for item in items if item.kind == 'refund')
    if debits - refunds != ledger.net_points:
        raise Problem(503, 'ledger_total_mismatch')
    return items, StatementPaymentTotals(debits, refunds, debits - refunds)
