from service_support import Problem, transaction
from settlement.amendments import amendment_view, find_amendment, find_day_amendments
from settlement.wallet_client import WalletUnavailable


def status(database, wallet, kind, identifier):
    if kind == 'amendment':
        with transaction(database) as db:
            record = find_amendment(db, identifier)
            if record is None:
                raise Problem(404, 'amendment_not_found')
            return amendment_view(db, record)
    if kind == 'payment':
        try:
            receipt = wallet.read_receipt(identifier)
        except WalletUnavailable:
            return {'operation_id': identifier, 'status': 'pending'}
        if receipt is None:
            raise Problem(404, 'payment_not_found')
        return {'operation_id': identifier, 'status': 'posted', 'receipt': receipt.body}
    raise Problem(404, 'route_not_found')


def day_amendment_statuses(db, rider_id, day):
    return tuple(amendment_view(db, record) for record in find_day_amendments(db, rider_id, day))
