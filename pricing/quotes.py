import hashlib
import json
from dataclasses import asdict, dataclass

from pricing.day import parse_billing_day, rider_day_key
from pricing.tariff import charge_for_ride, tariff_for_day
from rides.history import completed_history
from rides.records import RideStore
from service_support import json_text


SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS fare_quotes (
        quote_id TEXT PRIMARY KEY,
        body TEXT NOT NULL
    )''',
    '''CREATE TABLE IF NOT EXISTS original_ride_fares (
        ride_id TEXT PRIMARY KEY REFERENCES rides(ride_id),
        quote_id TEXT NOT NULL REFERENCES fare_quotes(quote_id)
    )''',
)


@dataclass(frozen=True)
class FareLine:
    ride_id: str
    position: int
    predecessor_id: str | None
    points: int
    reason: str


@dataclass(frozen=True)
class FareQuote:
    quote_id: str
    rider_id: str
    day: str
    tariff_code: str
    lines: tuple[FareLine, ...]
    total_points: int
    waiver_id: str | None = None

    @classmethod
    def from_body(cls, body):
        return cls(**{**body, 'lines': tuple(FareLine(**line) for line in body['lines'])})

    def line(self, ride_id):
        return next(line for line in self.lines if line.ride_id == ride_id)


def fare_body(fare: FareQuote):
    """Serialize a quote, leaving out the waiver marker when no waiver applies."""
    body = asdict(fare)
    body['lines'] = [asdict(line) for line in fare.lines]
    if body.get('waiver_id') is None:
        body.pop('waiver_id', None)
    return body


class QuoteStore:
    def __init__(self, db):
        self.db = db

    def save(self, fare: FareQuote):
        self.db.execute(
            'INSERT INTO fare_quotes VALUES (?, ?) ON CONFLICT(quote_id) DO NOTHING',
            (fare.quote_id, json_text(fare_body(fare))),
        )
        return fare

    def get(self, quote_id):
        row = self.db.execute('SELECT body FROM fare_quotes WHERE quote_id = ?', (quote_id,)).fetchone()
        return FareQuote.from_body(json.loads(row['body'])) if row else None

    def bind_original(self, ride_id, fare):
        self.db.execute('INSERT INTO original_ride_fares VALUES (?, ?)', (ride_id, fare.quote_id))

    def original_ride_line(self, ride_id):
        row = self.db.execute(
            'SELECT quote_id FROM original_ride_fares WHERE ride_id = ?', (ride_id,),
        ).fetchone()
        if row is None:
            return None
        fare = self.get(row['quote_id'])
        return fare.quote_id, fare.line(ride_id)


def build_quote(rider_id, day, history):
    tariff = tariff_for_day(parse_billing_day(day))
    lines = []
    for item in history:
        points, reason = charge_for_ride(tariff, item.position, item.predecessor_id)
        lines.append(FareLine(item.ride_id, item.position, item.predecessor_id, points, reason))
    identity = {
        'rider_id': rider_id, 'day': day, 'tariff_code': tariff.code,
        'lines': [asdict(line) for line in lines],
    }
    digest = hashlib.sha256(json_text(identity).encode('utf-8')).hexdigest()
    return FareQuote('Q-' + digest, rider_id, day, tariff.code, tuple(lines), sum(line.points for line in lines))


def build_waived_quote(rider_id, day, history, waiver_id):
    """The zero-collection quote in force once a day waiver has taken effect."""
    tariff = tariff_for_day(parse_billing_day(day))
    lines = tuple(
        FareLine(item.ride_id, item.position, item.predecessor_id, 0, 'waived')
        for item in history
    )
    identity = {
        'rider_id': rider_id, 'day': day, 'tariff_code': tariff.code,
        'lines': [asdict(line) for line in lines], 'waiver_id': waiver_id,
    }
    digest = hashlib.sha256(json_text(identity).encode('utf-8')).hexdigest()
    return FareQuote('WQ-' + digest, rider_id, day, tariff.code, lines, 0, waiver_id)


def quote(db, rider_id, day):
    rider_id, day = rider_day_key(rider_id, day)
    history = completed_history(RideStore(db), rider_id, day)
    return QuoteStore(db).save(build_quote(rider_id, day, history))
