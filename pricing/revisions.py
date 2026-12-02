from dataclasses import dataclass

from pricing.quotes import FareQuote, QuoteStore, quote


SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS fare_revisions (
        amendment_id TEXT PRIMARY KEY,
        ride_id TEXT NOT NULL REFERENCES rides(ride_id),
        before_quote_id TEXT NOT NULL REFERENCES fare_quotes(quote_id),
        after_quote_id TEXT NOT NULL REFERENCES fare_quotes(quote_id)
    )''',
)


@dataclass(frozen=True)
class FareRevision:
    amendment_id: str
    ride_id: str
    before: FareQuote
    after: FareQuote

    @property
    def ride_points_change(self):
        return self.after.line(self.ride_id).points - self.before.line(self.ride_id).points


def reprice_transfer(db, amendment_id, ride_id, before):
    after = quote(db, before.rider_id, before.day)
    db.execute(
        'INSERT INTO fare_revisions VALUES (?, ?, ?, ?)',
        (amendment_id, ride_id, before.quote_id, after.quote_id),
    )
    return FareRevision(amendment_id, ride_id, before, after)


def read_revision(db, amendment_id):
    row = db.execute('SELECT * FROM fare_revisions WHERE amendment_id = ?', (amendment_id,)).fetchone()
    if row is None:
        return None
    store = QuoteStore(db)
    return FareRevision(amendment_id, row['ride_id'], store.get(row['before_quote_id']),
                        store.get(row['after_quote_id']))
