from dataclasses import dataclass

from pricing.day import rider_day_key
from rides.records import RideStore
from service_support import Problem, nonempty, require_fields


@dataclass(frozen=True)
class BoardingReceipt:
    ride_id: str
    rider_id: str
    day: str
    board_stop: str
    sequence: int


def board(store: RideStore, body):
    require_fields(body, ('ride_id', 'rider_id', 'day', 'board_stop'))
    ride_id = nonempty(body['ride_id'], 'ride_id')
    rider_id, day = rider_day_key(body['rider_id'], body['day'])
    stop = nonempty(body['board_stop'], 'board_stop')
    record = store.get(ride_id)
    if record is None:
        record = store.insert_open(ride_id, rider_id, day, stop)
    elif (record.rider_id, record.day, record.board_stop) != (rider_id, day, stop):
        raise Problem(409, 'boarding_conflict')
    return BoardingReceipt(record.ride_id, record.rider_id, record.day, record.board_stop, record.sequence)
