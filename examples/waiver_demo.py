"""End-to-end waiver demo: seed the walkthrough day, waive it, and show real funds and statements."""

import json

from examples.replay import expect
from examples.waiver_fixture import RelayDriver, ordinary_refund, seed_rides
from tests.http_fixture import day_path, identifier_path


WAIVER = {'waiver_id': 'W1', 'rider_id': 'A', 'day': '2026-11-12'}


def main():
    with RelayDriver() as driver:
        scope, amendment, debits = seed_rides(driver)
        expect(200, driver.main('/amend', amendment))
        old_statement = expect(201, driver.main('/statement', scope))
        ledger_path = day_path('/ledger', **scope)

        # Ordinary refund of one point on R1 before the waiver takes effect.
        ordinary = ordinary_refund(driver, debits[0], 'ordinary:R1', 1)
        before = expect(200, driver.wallet(ledger_path))
        pre_waiver_quote = expect(200, driver.main(day_path('/quote', **scope)))

        observed = {}

        def drop_waiver_reply(method, parts, query, body, forward):
            if method != 'POST' or parts != ('waiver',) or body.get('waiver_id') != 'W1':
                return forward()
            after = expect(200, forward())
            observed['wallet'] = expect(200, driver.wallet(ledger_path))
            observed['reply'] = after
            return None

        driver.around_wallet = drop_waiver_reply
        pending = expect(202, driver.main('/waiver', WAIVER))
        driver.around_wallet = None
        assert 'receipt' not in pending
        assert (before['net_points'], observed['wallet']['net_points']) == (4, 0)
        assert observed['wallet']['balance'] == before['balance'] + ordinary['entry']['points'] + 3
        # With the lost reply already settled in the wallet, the quote and new statement show zero.
        waived_quote = expect(200, driver.main(day_path('/quote', **scope)))
        new_statement = expect(201, driver.main('/statement', scope))
        assert waived_quote['total_points'] == 0
        assert new_statement['quote']['total_points'] == 0
        assert new_statement['payment_totals']['net_points'] == 0
        waiving = [item for item in new_statement['payments']
                   if item['operation_id'].startswith('WR:')]
        assert [(item['ride_id'], item['points']) for item in waiving] == [('R1', 3), ('R2', 1)]

        # Restart and replay the same waiver number: same group receipt, old artifacts unchanged.
        driver.restart()
        settled = expect(200, driver.main('/waiver', WAIVER))
        assert expect(200, driver.main(identifier_path('/status/waiver', 'W1'))) == settled
        assert expect(200, driver.main(identifier_path('/statement', old_statement['statement_id']))) == old_statement

        # Every original debit's remaining points are fully refunded, zero added to no entry.
        refunds = settled['receipt']['refunds']
        check = [(item['ride_id'], item['source_operation_id'], item['points']) for item in refunds]
        assert check == [('R1', 'D:R1', 3), ('R2', 'D:R2', 1)], check
        ledger = expect(200, driver.wallet(ledger_path))
        assert (ledger['net_points'], ledger['balance']) == (0, 20)

        print(json.dumps({
            'day': scope,
            'pre_waiver_ordinary_refund': ordinary['entry'],
            'pre_waiver_net': before['net_points'],
            'pre_waiver_quote_points': pre_waiver_quote['total_points'],
            'pending_after_lost_reply': pending['status'],
            'waiver_reply': settled['receipt'],
            'waived_quote_id': waived_quote['quote_id'],
            'new_statement_points': new_statement['payment_totals'],
            'waiver_ledger_balance': ledger['balance'],
            'waiver_ledger_net': ledger['net_points'],
            'old_statement_points': old_statement['quote']['total_points'],
        }, ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    main()