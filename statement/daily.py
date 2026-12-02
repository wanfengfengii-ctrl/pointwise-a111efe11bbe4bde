from dataclasses import asdict, dataclass

from pricing.day import rider_day_key
from pricing.quotes import FareQuote, QuoteStore, build_quote
from rides.history import completed_history
from rides.records import RideStore
from service_support import Problem, transaction
from settlement.status import day_amendment_statuses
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


def _read_sources(db, rider_id, day):
    return (completed_history(RideStore(db), rider_id, day), day_amendment_statuses(db, rider_id, day))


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
        with transaction(database, write=True) as db:
            if _read_sources(db, rider_id, day) != sources:
                continue
            history, amendments = sources
            payments, totals = build_payment_items(ledger)
            known_rides = {ride.ride_id for ride in history}
            if any(payment.ride_id not in known_rides for payment in payments):
                raise Problem(503, 'unmatched_ledger_entry')
            fare = QuoteStore(db).save(build_quote(rider_id, day, history))
            statement = DailyStatement(rider_id, day, fare, build_ride_items(history, fare, payments),
                                       payments, totals, amendments, ledger.balance)
            return SnapshotStore(db).issue(asdict(statement))
    raise Problem(503, 'statement_sources_changed')


def read_statement(database, statement_id):
    with transaction(database) as db:
        snapshot = SnapshotStore(db).read(statement_id)
    if snapshot is None:
        raise Problem(404, 'statement_not_found')
    return snapshot
