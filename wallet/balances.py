from service_support import Problem, nonempty, points_value


SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS wallet_accounts (
        rider_id TEXT PRIMARY KEY,
        balance INTEGER NOT NULL CHECK (balance >= 0)
    )''',
)


def initialize_accounts(db, accounts):
    if not isinstance(accounts, dict):
        raise Problem(400, 'invalid_seed_accounts')
    seeds = {}
    for rider_id, balance in accounts.items():
        rider = nonempty(rider_id, 'rider_id')
        if rider in seeds:
            raise Problem(400, 'duplicate_seed_account')
        seeds[rider] = points_value(balance, 'balance', allow_zero=True)
    db.executemany(
        'INSERT INTO wallet_accounts VALUES (?, ?) ON CONFLICT(rider_id) DO NOTHING', seeds.items(),
    )


def read_balance(db, rider_id):
    row = db.execute('SELECT balance FROM wallet_accounts WHERE rider_id = ?', (rider_id,)).fetchone()
    if row is None:
        raise Problem(404, 'wallet_not_found')
    return row['balance']


def apply_debit(db, rider_id, points):
    current = read_balance(db, rider_id)
    if current < points:
        raise Problem(409, 'insufficient_points')
    balance = current - points
    db.execute('UPDATE wallet_accounts SET balance = ? WHERE rider_id = ?', (balance, rider_id))
    return balance


def apply_refund(db, rider_id, points):
    balance = read_balance(db, rider_id) + points
    db.execute('UPDATE wallet_accounts SET balance = ? WHERE rider_id = ?', (balance, rider_id))
    return balance
