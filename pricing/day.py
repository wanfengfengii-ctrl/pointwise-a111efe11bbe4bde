from dataclasses import dataclass
from datetime import date

from service_support import Problem, nonempty


@dataclass(frozen=True)
class BillingDay:
    value: date

    def __str__(self):
        return self.value.isoformat()


def parse_billing_day(value):
    if not isinstance(value, str):
        raise Problem(400, 'invalid_day')
    try:
        day = date.fromisoformat(value)
    except ValueError as exc:
        raise Problem(400, 'invalid_day') from exc
    if day.isoformat() != value:
        raise Problem(400, 'invalid_day')
    return BillingDay(day)


def rider_day_key(rider_id, day):
    return nonempty(rider_id, 'rider_id'), str(parse_billing_day(day))
