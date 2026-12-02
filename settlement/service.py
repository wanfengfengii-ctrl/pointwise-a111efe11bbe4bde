import argparse
from dataclasses import asdict

from pricing import quotes, revisions
from pricing.quotes import QuoteStore, quote
from rides import records
from rides.alighting import alight
from rides.boarding import board
from rides.records import RideStore
from service_support import JsonHandler, Problem, http_server, install_schema, nonempty, require_fields, transaction
from settlement import amendments, receipts
from settlement.amendments import amend, has_pending_amendment
from settlement.status import status
from settlement.wallet_client import WalletClient, WalletUnavailable, debit_instruction
from statement import snapshots
from statement.daily import issue_daily_statement, read_statement


def handle_alight(database, wallet, body):
    require_fields(body, ('ride_id', 'alight_stop'), ('predecessor_id',))
    ride_id = nonempty(body['ride_id'], 'ride_id')
    with transaction(database, write=True) as db:
        rides = RideStore(db)
        ride = rides.get(ride_id)
        if ride is not None and not ride.completed and has_pending_amendment(db, ride.rider_id, ride.day):
            raise Problem(409, 'day_amendment_pending')
        evidence = alight(rides, body)
        fares = QuoteStore(db)
        original = fares.original_ride_line(ride_id)
        if original is None:
            fare = quote(db, evidence.rider_id, evidence.day)
            fares.bind_original(ride_id, fare)
            original = fare.quote_id, fare.line(ride_id)
        quote_id, line = original
        command = debit_instruction(evidence.rider_id, evidence.day, ride_id, quote_id, line.points)
    response = {'alighting': asdict(evidence), 'fare': asdict(line), 'payment_instruction': command}
    try:
        receipt = wallet.pay(command)
    except WalletUnavailable:
        return 202, {**response, 'payment_status': 'pending', 'payment_error': 'wallet_unavailable'}
    except Problem as error:
        return 202, {**response, 'payment_status': 'pending', 'payment_error': error.code}
    return 200, {**response, 'payment_status': 'posted', 'payment_receipt': receipt.body}


def _status_reply(view):
    return (202 if view['status'] == 'pending' else 200), view


class MainRequestHandler(JsonHandler):
    def dispatch(self, method, parts, query, body):
        database, wallet = self.server.app.database, self.server.app.wallet
        if method == 'POST':
            require_fields(query)
            if parts == ('board',):
                with transaction(database, write=True) as db:
                    return 200, asdict(board(RideStore(db), body))
            if parts == ('alight',):
                return handle_alight(database, wallet, body)
            if parts == ('amend',):
                return _status_reply(amend(database, wallet, body))
            if parts == ('statement',):
                require_fields(body, ('rider_id', 'day'))
                return 201, issue_daily_statement(database, wallet, body['rider_id'], body['day']).response()
        else:
            if parts == ('quote',):
                require_fields(query, ('rider_id', 'day'))
                with transaction(database, write=True) as db:
                    return 200, asdict(quote(db, query['rider_id'], query['day']))
            require_fields(query)
            if len(parts) == 2 and parts[0] == 'quote':
                with transaction(database) as db:
                    fare = QuoteStore(db).get(nonempty(parts[1], 'quote_id'))
                if fare is None:
                    raise Problem(404, 'quote_not_found')
                return 200, asdict(fare)
            if len(parts) == 3 and parts[0] == 'status':
                return _status_reply(status(database, wallet, parts[1], nonempty(parts[2], 'identifier')))
            if len(parts) == 2 and parts[0] == 'statement':
                return 200, read_statement(database, nonempty(parts[1], 'statement_id')).response()
        raise Problem(404, 'route_not_found')


def serve_main(database, wallet_url, host='127.0.0.1', port=0):
    with transaction(database, write=True) as db:
        install_schema(db, records.SCHEMA + quotes.SCHEMA + revisions.SCHEMA + amendments.SCHEMA
                       + receipts.SCHEMA + snapshots.SCHEMA)
    return http_server(MainRequestHandler, host, port, database=database, wallet=WalletClient(wallet_url))


def main():
    parser = argparse.ArgumentParser(description='Run the shuttle ride and settlement service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--wallet-url', required=True)
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    with serve_main(args.db, args.wallet_url, port=args.port) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
