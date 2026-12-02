from dataclasses import dataclass

from pricing.quotes import FareLine, FareQuote
from rides.alighting import AlightingEvidence


@dataclass(frozen=True)
class StatementRideItem:
    ride_id: str
    original: AlightingEvidence
    predecessor_id: str | None
    fare: FareLine
    payment_operations: tuple[str, ...]


def build_ride_items(history, fare: FareQuote, payments):
    operations_by_ride = {}
    for payment in payments:
        operations_by_ride.setdefault(payment.ride_id, []).append(payment.operation_id)
    fare_by_ride = {line.ride_id: line for line in fare.lines}
    return tuple(
        StatementRideItem(ride.ride_id, ride.original, ride.predecessor_id,
                          fare_by_ride[ride.ride_id], tuple(operations_by_ride.get(ride.ride_id, ())))
        for ride in history
    )
