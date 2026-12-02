from dataclasses import dataclass


SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS rides (
        sequence INTEGER PRIMARY KEY AUTOINCREMENT,
        ride_id TEXT NOT NULL UNIQUE,
        rider_id TEXT NOT NULL,
        day TEXT NOT NULL,
        board_stop TEXT NOT NULL,
        alight_stop TEXT,
        original_predecessor_id TEXT REFERENCES rides(ride_id),
        predecessor_id TEXT REFERENCES rides(ride_id)
    )''',
    'CREATE INDEX IF NOT EXISTS rides_by_day ON rides(rider_id, day, sequence)',
)


@dataclass(frozen=True)
class RideRecord:
    sequence: int
    ride_id: str
    rider_id: str
    day: str
    board_stop: str
    alight_stop: str | None
    original_predecessor_id: str | None
    predecessor_id: str | None

    @property
    def completed(self):
        return self.alight_stop is not None


class RideStore:
    def __init__(self, db):
        self.db = db

    def get(self, ride_id):
        row = self.db.execute('SELECT * FROM rides WHERE ride_id = ?', (ride_id,)).fetchone()
        return RideRecord(**dict(row)) if row is not None else None

    def insert_open(self, ride_id, rider_id, day, board_stop):
        self.db.execute(
            'INSERT INTO rides(ride_id, rider_id, day, board_stop) VALUES (?, ?, ?, ?)',
            (ride_id, rider_id, day, board_stop),
        )
        return self.get(ride_id)

    def complete(self, ride_id, alight_stop, predecessor_id):
        self.db.execute(
            '''UPDATE rides SET alight_stop = ?, original_predecessor_id = ?, predecessor_id = ?
               WHERE ride_id = ? AND alight_stop IS NULL''',
            (alight_stop, predecessor_id, predecessor_id, ride_id),
        )
        return self.get(ride_id)

    def record_transfer(self, ride_id, predecessor_id):
        self.db.execute(
            'UPDATE rides SET predecessor_id = ? WHERE ride_id = ? AND alight_stop IS NOT NULL',
            (predecessor_id, ride_id),
        )

    def list_day(self, rider_id, day):
        rows = self.db.execute(
            'SELECT * FROM rides WHERE rider_id = ? AND day = ? ORDER BY sequence',
            (rider_id, day),
        )
        return tuple(RideRecord(**dict(row)) for row in rows)
