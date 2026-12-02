from dataclasses import dataclass

from rides.records import RideStore
from rides.transfers import validate_predecessor
from service_support import Problem, nonempty, require_fields


@dataclass(frozen=True)
class AlightingEvidence:
    ride_id: str
    rider_id: str
    day: str
    board_stop: str
    alight_stop: str
    predecessor_id: str | None
    sequence: int

    @classmethod
    def from_record(cls, record):
        return cls(record.ride_id, record.rider_id, record.day, record.board_stop,
                   record.alight_stop, record.original_predecessor_id, record.sequence)


def alight(store: RideStore, body):
    require_fields(body, ('ride_id', 'alight_stop'), ('predecessor_id',))
    ride_id = nonempty(body['ride_id'], 'ride_id')
    stop = nonempty(body['alight_stop'], 'alight_stop')
    predecessor = body.get('predecessor_id')
    if predecessor is not None:
        predecessor = nonempty(predecessor, 'predecessor_id')
    record = store.get(ride_id)
    if record is None:
        raise Problem(404, 'boarding_not_found')
    if record.completed:
        if (record.alight_stop, record.original_predecessor_id) != (stop, predecessor):
            raise Problem(409, 'alighting_conflict')
        return AlightingEvidence.from_record(record)
    if predecessor is not None:
        fact = validate_predecessor(store, record, predecessor)
        predecessor = fact.predecessor_id
    return AlightingEvidence.from_record(store.complete(ride_id, stop, predecessor))
