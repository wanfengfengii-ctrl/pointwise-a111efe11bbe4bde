from dataclasses import dataclass

from rides.records import RideRecord, RideStore
from service_support import Problem


@dataclass(frozen=True)
class TransferFact:
    ride_id: str
    predecessor_id: str
    rider_id: str
    day: str


def validate_predecessor(store: RideStore, ride: RideRecord, predecessor_id):
    previous = store.get(predecessor_id)
    if (previous is None or not previous.completed or previous.sequence >= ride.sequence
            or previous.rider_id != ride.rider_id or previous.day != ride.day):
        raise Problem(422, 'invalid_predecessor')
    return TransferFact(ride.ride_id, previous.ride_id, ride.rider_id, ride.day)


def confirm_transfer(store: RideStore, ride: RideRecord, predecessor_id):
    if not ride.completed:
        raise Problem(422, 'ride_not_completed')
    fact = validate_predecessor(store, ride, predecessor_id)
    if ride.predecessor_id is not None and ride.predecessor_id != fact.predecessor_id:
        raise Problem(409, 'transfer_already_confirmed')
    store.record_transfer(ride.ride_id, fact.predecessor_id)
    return fact
