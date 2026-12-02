from dataclasses import asdict, dataclass

from pricing.revisions import FareRevision
from service_support import Problem
from settlement.wallet_client import WalletClient, WalletReceiptView, WalletUnavailable


@dataclass(frozen=True)
class RefundInstruction:
    operation_id: str
    rider_id: str
    day: str
    ride_id: str
    points: int
    quote_id: str
    source_operation_id: str

    def command(self):
        return {'kind': 'refund', **asdict(self)}


@dataclass(frozen=True)
class ReconciliationResult:
    debits: tuple[WalletReceiptView, ...]
    refund: WalletReceiptView | None
    net_points: int
    ledger_sequences: tuple[int, ...]


def reconcile_confirmed_debits(wallet: WalletClient, revision: FareRevision, original_commands,
                               saved_plan, save_plan):
    rider_id, day = revision.after.rider_id, revision.after.day
    try:
        debits = []
        for command in original_commands:
            debit = wallet.read_receipt(command['operation_id'])
            if debit is None or not debit.matches(command):
                return None
            debits.append(debit)

        plan = saved_plan
        if plan is None:
            ledger = wallet.read_day_ledger(rider_id, day)
            if any(not ledger.contains(debit) for debit in debits):
                return None
            gap = ledger.net_points - revision.after.total_points
            if gap < 0:
                return None
            refund_order = None
            if gap:
                if gap > -revision.ride_points_change:
                    return None
                source = next(debit for debit in debits if debit.entry['ride_id'] == revision.ride_id)
                refund_order = RefundInstruction(
                    'R:' + revision.amendment_id, rider_id, day, revision.ride_id,
                    gap, revision.after.quote_id, source.entry['operation_id'],
                ).command()
            # Persist even a zero-difference decision before using it in a receipt.
            plan = save_plan({'refund': refund_order})

        refund_order = plan['refund']
        refund = None
        if refund_order is not None:
            refund = wallet.read_receipt(refund_order['operation_id'])
            if refund is None:
                refund = wallet.pay(refund_order)
            if not refund.matches(refund_order):
                return None
        ledger = wallet.read_day_ledger(rider_id, day)
    except (Problem, WalletUnavailable):
        return None

    if ledger.net_points != revision.after.total_points or any(not ledger.contains(debit) for debit in debits):
        return None
    if refund is not None and not ledger.contains(refund):
        return None
    return ReconciliationResult(tuple(debits), refund, ledger.net_points,
                                tuple(entry['sequence'] for entry in ledger.entries))
