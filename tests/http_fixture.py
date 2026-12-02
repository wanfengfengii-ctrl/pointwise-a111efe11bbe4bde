import json
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import quote, urlencode

from service_support import JsonHandler, http_server, request_json
from settlement.service import serve_main
from wallet.service import serve_wallet


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def example(name):
    return json.loads((EXAMPLES / name).read_text(encoding='utf-8'))


DAY = example('fixtures.json')['day']


class Relay(JsonHandler):
    def dispatch(self, method, parts, query, body):
        app = self.server.app
        key = None
        if method == 'POST' and parts == ('pay',):
            key = ('pay', body.get('operation_id'))
        elif method == 'POST' and parts == ('waiver',):
            key = ('waiver', body.get('waiver_id'))
        elif method == 'GET' and len(parts) == 2 and parts[0] == 'receipt':
            key = ('receipt', parts[1])
        elif method == 'GET' and len(parts) == 2 and parts[0] == 'waiver':
            key = ('waiver', parts[1])
        elif method == 'GET' and parts == ('ledger',):
            key = ('ledger', query.get('rider_id'), query.get('day'))
        with app.control.lock:
            action = app.control.rules.pop(key, None)
            if action == 'hold':
                app.control.held[key[1]] = body
        if action in ('hold', 'unavailable'):
            return 503, {'error': 'relay_unavailable'}
        response = request_json(app.wallet_url, self.path, body)
        if action == 'drop_reply':
            with app.control.lock:
                app.control.dropped[key[1]] = response
            self.close_connection = True
            return None
        return response


class RelayControl:
    def __init__(self):
        self.lock = threading.Lock()
        self.rules = {}
        self.held = {}
        self.dropped = {}

    def set_rule(self, key, action):
        with self.lock:
            self.rules[key] = action


class Driver:
    def __init__(self, accounts=None):
        self.accounts = example('fixtures.json')['accounts'] if accounts is None else accounts
        self.control = RelayControl()

    def __enter__(self):
        self.temp = tempfile.TemporaryDirectory(prefix='shuttle-')
        self.root = Path(self.temp.name)
        self.servers = ExitStack()
        try:
            self._open()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *exc):
        try:
            self.servers.close()
        finally:
            self.temp.cleanup()

    def _start(self, server):
        self.servers.callback(server.server_close)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        thread.start()
        self.servers.callback(thread.join)
        self.servers.callback(server.shutdown)
        return 'http://127.0.0.1:' + str(server.server_port)

    def _open(self):
        self.wallet_url = self._start(serve_wallet(self.root / 'wallet.sqlite3', self.accounts))
        relay = self._start(http_server(Relay, '127.0.0.1', 0, wallet_url=self.wallet_url, control=self.control))
        self.main_url = self._start(serve_main(self.root / 'main.sqlite3', relay))

    def restart(self, accounts=None):
        self.servers.close()
        if accounts is not None:
            self.accounts = accounts
        self._open()

    def main(self, path, body=None):
        return request_json(self.main_url, path, body)

    def wallet(self, path, body=None):
        return request_json(self.wallet_url, path, body)

    def hold_payment(self, operation_id):
        self.control.set_rule(('pay', operation_id), 'hold')

    def drop_payment_reply(self, operation_id):
        self.control.set_rule(('pay', operation_id), 'drop_reply')

    def hide_receipt(self, operation_id):
        self.control.set_rule(('receipt', operation_id), 'unavailable')

    def hide_ledger(self, rider_id, day):
        self.control.set_rule(('ledger', rider_id, day), 'unavailable')

    def hold_waiver(self, waiver_id):
        self.control.set_rule(('waiver', waiver_id), 'hold')

    def drop_waiver_reply(self, waiver_id):
        self.control.set_rule(('waiver', waiver_id), 'drop_reply')

    def hide_waiver(self, waiver_id):
        self.control.set_rule(('waiver', waiver_id), 'unavailable')

    def release_waiver(self, waiver_id):
        with self.control.lock:
            body = self.control.held.pop(waiver_id)
        return self.wallet('/waiver', body)

    def release_payment(self, operation_id):
        with self.control.lock:
            body = self.control.held.pop(operation_id)
        return self.wallet('/pay', body)

    def dropped_reply(self, operation_id):
        with self.control.lock:
            return self.control.dropped[operation_id]


def day_path(path, rider_id='A', day=DAY):
    return path + '?' + urlencode({'rider_id': rider_id, 'day': day})


def identifier_path(path, identifier):
    return path + '/' + quote(identifier, safe='')


class HTTPCase(unittest.TestCase):
    def setUp(self):
        self.driver = self.enterContext(Driver())

    def expect(self, code, response):
        actual, body = response
        self.assertEqual(code, actual, body)
        return body

    def board_ride(self, ride_id, rider_id='A', day=DAY):
        return self.expect(200, self.driver.main('/board', {
            'ride_id': ride_id, 'rider_id': rider_id, 'day': day, 'board_stop': '榆桥站',
        }))

    def complete_ride(self, ride_id, rider_id='A', day=DAY, predecessor=None, code=200):
        self.board_ride(ride_id, rider_id, day)
        body = {'ride_id': ride_id, 'alight_stop': '河东站'}
        if predecessor is not None:
            body['predecessor_id'] = predecessor
        return self.expect(code, self.driver.main('/alight', body))

    def quote(self, rider_id='A', day=DAY):
        return self.expect(200, self.driver.main(day_path('/quote', rider_id, day)))

    def ledger(self, rider_id='A', day=DAY):
        return self.expect(200, self.driver.wallet(day_path('/ledger', rider_id, day)))

    def new_statement(self, rider_id='A', day=DAY):
        return self.expect(201, self.driver.main('/statement', {'rider_id': rider_id, 'day': day}))

    def amend_body(self, amendment_id='M1', ride_id='R2', predecessor_id='R1'):
        return {'amendment_id': amendment_id, 'rider_id': 'A', 'day': DAY,
                'ride_id': ride_id, 'predecessor_id': predecessor_id}

    def assert_pending(self, response):
        pending = self.expect(202, response)
        self.assertEqual('pending', pending['status'])
        self.assertNotIn('receipt', pending)
        return pending

    def assert_ledger(self, expected, rider_id='A'):
        view = self.ledger(rider_id)
        signed = [(entry['ride_id'], entry['kind'], entry['points']) for entry in view['entries']]
        self.assertEqual(expected, signed)
        self.assertEqual(sum(points if kind == 'debit' else -points for _, kind, points in expected),
                         view['net_points'])
        sequences = [entry['sequence'] for entry in view['entries']]
        self.assertEqual(sorted(set(sequences)), sequences)
        return view
