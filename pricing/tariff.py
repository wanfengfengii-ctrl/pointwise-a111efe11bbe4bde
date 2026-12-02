from dataclasses import dataclass

from pricing.day import BillingDay


BASE_FARE_POINTS = 4
TRANSFER_FARE_POINTS = 1


@dataclass(frozen=True)
class Tariff:
    day: BillingDay
    code: str
    base_points: int
    transfer_points: int


def tariff_for_day(day: BillingDay):
    return Tariff(day, 'shuttle-v1', BASE_FARE_POINTS, TRANSFER_FARE_POINTS)


def charge_for_ride(tariff: Tariff, position, predecessor_id):
    if position == 2 and predecessor_id is not None:
        return tariff.transfer_points, 'confirmed_transfer'
    return tariff.base_points, 'base_fare'
