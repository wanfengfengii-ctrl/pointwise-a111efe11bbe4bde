from dataclasses import dataclass

from rides.alighting import AlightingEvidence
from rides.records import RideStore


@dataclass(frozen=True)
class RideHistory:
    position: int
    original: AlightingEvidence
    predecessor_id: str | None

    @property
    def ride_id(self):
        return self.original.ride_id


def completed_history(store: RideStore, rider_id, day):
    return tuple(
        RideHistory(position, AlightingEvidence.from_record(record), record.predecessor_id)
        for position, record in enumerate(store.list_day(rider_id, day), start=1)
        if record.completed
    )
