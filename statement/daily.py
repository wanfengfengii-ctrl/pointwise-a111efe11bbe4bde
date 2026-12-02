from dataclasses import asdict, dataclass

from pricing.day import rider_day_key
from pricing.quotes import FareQuote, QuoteStore, build_quote, build_waived_quote
from rides.history import completed_history
from rides.records import RideStore
from service_support import Problem, transaction
from settlement.status import day_amendment_statuses
from settlement.waivers import effective_waiver
from settlement.wallet_client import WalletUnavailable
from statement.payment_items import StatementPaymentItem, StatementPaymentTotals, build_payment_items
from statement.ride_items import StatementRideItem, build_ride_items
from statement.snapshots import SnapshotStore


@dataclass(frozen=True)
class DailyStatement:
    rider_id: str
    day: str
    quote: FareQuote
    rides: tuple[StatementRideItem, ...]
    payments: tuple[StatementPaymentItem, ...]
    payment_totals: StatementPaymentTotals
    amendments: tuple[dict, ...]
    wallet_balance: int
    waiver: dict | None = None


def _read_sources(db, rider_id, day):
    return (completed_history(RideStore(db), rider_id, day), day_amendment_statuses(db, rider_id, day))


def _waiver_basis(database, wallet, rider_id, day):
    """Return the fixed group receipt in force for the day, or None when none applies."""
    with transaction(database) as db:
        return effective_waiver(db, wallet, rider_id, day)


def _receipt_backed(receipt, ledger):
    """The group receipt's effective refunds must appear in the wallet ledger of the same day."""
    if not isinstance(receipt, dict) or not isinstance(receipt.get('refunds'), list):
        return False
    entries = {entry['operation_id']: entry for entry in ledger.entries}
    for refund in receipt['refunds']:
        if refund.get('operation_id') is None:
            if refund.get('points') != 0:
                return False
            continue
        entry = entries.get(refund['operation_id'])
        if entry is None or entry['kind'] != 'refund' or entry['points'] != refund['points'] \
                or entry['ride_id'] != refund['ride_id'] \
                or entry['source_operation_id'] != refund['source_operation_id']:
            return False
    return True


def issue_daily_statement(database, wallet, rider_id, day):
    rider_id, day = rider_day_key(rider_id, day)
    # The second main read checks that the wallet read occurred against these same facts.
    for attempt in range(3):
        with transaction(database) as db:
            sources = _read_sources(db, rider_id, day)
        try:
            ledger = wallet.read_day_ledger(rider_id, day)
        except WalletUnavailable as exc:
            raise Problem(503, 'wallet_unavailable') from exc
        waiver = _waiver_basis(database, wallet, rider_id, day)
        with transaction(database, write=True) as db:
            if _read_sources(db, rider_id, day) != sources:
                continue
            history, amendments = sources
            payments, totals = build_payment_items(ledger)
            known_rides = {ride.ride_id for ride in history}
            if any(payment.ride_id not in known_rides for payment in payments):
                raise Problem(503, 'unmatched_ledger_entry')
            if waiver is None:
                if any(payment.operation_id.startswith('WR:')
                       for payment in payments):
                    continue
                fare = QuoteStore(db).save(build_quote(rider_id, day, history))
            else:
                if not _receipt_backed(waiver, ledger) or totals.net_points != 0:
                    continue
                fare = QuoteStore(db).save(build_waived_quote(rider_id, day, history, waiver['waiver_id']))
            statement = DailyStatement(rider_id, day, fare, build_ride_items(history, fare, payments),
                                       payments, totals, amendments, ledger.balance, waiver)
            body = asdict(statement)
            if body.get('waiver') is None:
                body.pop('waiver', None)
            return SnapshotStore(db).issue(body)
    raise Problem(503, 'statement_sources_changed')


def read_statement(database, statement_id):
    with transaction(database) as db:
        snapshot = SnapshotStore(db).read(statement_id)
    if snapshot is None:
        raise Problem(404, 'statement_not_found')
    return snapshot
