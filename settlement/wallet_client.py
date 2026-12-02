from dataclasses import dataclass
from http.client import HTTPException
from urllib.parse import quote as url_quote, urlencode

from service_support import Problem, request_json


class WalletUnavailable(Exception):
    pass


@dataclass(frozen=True)
class WalletReceiptView:
    body: dict

    @property
    def entry(self):
        return self.body['entry']

    def matches(self, command):
        return all(self.entry.get(key) == value for key, value in command.items())


@dataclass(frozen=True)
class WalletDayLedger:
    rider_id: str
    day: str
    balance: int
    entries: tuple[dict, ...]
    net_points: int

    def contains(self, receipt: WalletReceiptView):
        return receipt.entry in self.entries


@dataclass(frozen=True)
class WaiverReceiptView:
    body: dict

    def matches(self, command):
        return (self.body.get('waiver_id'), self.body.get('rider_id'), self.body.get('day')) == (
            command['waiver_id'], command['rider_id'], command['day'])


def debit_instruction(rider_id, day, ride_id, quote_id, points):
    return {
        'kind': 'debit', 'operation_id': 'D:' + ride_id, 'rider_id': rider_id,
        'day': day, 'ride_id': ride_id, 'quote_id': quote_id, 'points': points,
    }


def waiver_instruction(waiver_id, rider_id, day):
    return {'waiver_id': waiver_id, 'rider_id': rider_id, 'day': day}


class WalletClient:
    def __init__(self, base_url, timeout=2):
        self.base_url = base_url
        self.timeout = timeout

    def _call(self, path, body=None):
        try:
            status, data = request_json(self.base_url, path, body, timeout=self.timeout)
        except (OSError, HTTPException, ValueError) as exc:
            raise WalletUnavailable from exc
        if status >= 500:
            raise WalletUnavailable
        return status, data

    def pay(self, command):
        status, data = self._call('/pay', command)
        if status != 200:
            raise Problem(status, data.get('error', 'wallet_rejected'))
        return WalletReceiptView(data)

    def read_receipt(self, operation_id):
        status, data = self._call('/receipt/' + url_quote(operation_id, safe=''))
        if status == 404 and data.get('error') == 'payment_not_found':
            return None
        if status != 200:
            raise WalletUnavailable
        return WalletReceiptView(data)

    def read_day_ledger(self, rider_id, day):
        status, data = self._call('/ledger?' + urlencode({'rider_id': rider_id, 'day': day}))
        if status != 200:
            raise Problem(status, data.get('error', 'wallet_rejected'))
        if (data['rider_id'], data['day']) != (rider_id, day):
            raise WalletUnavailable
        return WalletDayLedger(rider_id, day, data['balance'], tuple(data['entries']), data['net_points'])

    def read_waiver(self, waiver_id):
        status, data = self._call('/waiver/' + url_quote(waiver_id, safe=''))
        if status == 404 and data.get('error') == 'waiver_not_found':
            return None
        if status != 200:
            raise WalletUnavailable
        return WaiverReceiptView(data)

    def waive(self, command):
        status, data = self._call('/waiver', command)
        if status != 200:
            raise Problem(status, data.get('error', 'wallet_rejected'))
        if not WaiverReceiptView(data).matches(command):
            raise WalletUnavailable
        return WaiverReceiptView(data)
