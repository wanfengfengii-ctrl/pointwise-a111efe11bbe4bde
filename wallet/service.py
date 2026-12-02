import argparse
import json
from dataclasses import asdict
from pathlib import Path

from pricing.day import rider_day_key
from service_support import JsonHandler, Problem, http_server, install_schema, nonempty, require_fields, transaction
from wallet import balances, ledger, receipts
from wallet.debits import DebitRequest, debit
from wallet.refunds import RefundRequest, refund


def pay(database, body):
    kind = body.get('kind')
    if kind == 'debit':
        request = DebitRequest.from_body(body)
        operation = debit
    elif kind == 'refund':
        request = RefundRequest.from_body(body)
        operation = refund
    else:
        raise Problem(400, 'invalid_payment_kind')
    with transaction(database, write=True) as db:
        return asdict(operation(db, request))


class WalletRequestHandler(JsonHandler):
    def dispatch(self, method, parts, query, body):
        database = self.server.app.database
        if method == 'POST' and parts == ('pay',):
            require_fields(query)
            return 200, pay(database, body)
        if method == 'GET' and len(parts) == 2 and parts[0] == 'receipt':
            require_fields(query)
            operation_id = nonempty(parts[1], 'operation_id')
            with transaction(database) as db:
                receipt = receipts.read_payment_receipt(db, operation_id)
            if receipt is None:
                raise Problem(404, 'payment_not_found')
            return 200, asdict(receipt)
        if method == 'GET' and parts == ('ledger',):
            require_fields(query, ('rider_id', 'day'))
            rider_id, day = rider_day_key(query['rider_id'], query['day'])
            with transaction(database) as db:
                balance = balances.read_balance(db, rider_id)
                entries = ledger.read_day_entries(db, rider_id, day)
            return 200, {
                'rider_id': rider_id, 'day': day, 'balance': balance,
                'entries': [asdict(entry) for entry in entries], 'net_points': ledger.net_points(entries),
            }
        raise Problem(404, 'route_not_found')


def serve_wallet(database, accounts, host='127.0.0.1', port=0):
    with transaction(database, write=True) as db:
        install_schema(db, balances.SCHEMA + ledger.SCHEMA + receipts.SCHEMA)
        balances.initialize_accounts(db, accounts)
    return http_server(WalletRequestHandler, host, port, database=database)


def main():
    parser = argparse.ArgumentParser(description='Run the shuttle points wallet')
    parser.add_argument('--db', required=True)
    parser.add_argument('--seed', type=Path)
    parser.add_argument('--port', type=int, default=8766)
    args = parser.parse_args()
    accounts = {} if args.seed is None else json.loads(args.seed.read_text(encoding='utf-8'))['accounts']
    with serve_wallet(args.db, accounts, port=args.port) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
