import json

from tests.http_fixture import Driver, example, identifier_path


def expect(expected_code, response):
    code, body = response
    if code != expected_code:
        raise AssertionError((expected_code, code, body))
    return body


def main():
    fixtures = example('fixtures.json')
    scenario = example('day_walkthrough.json')
    rider_day = {'rider_id': scenario['rider_id'], 'day': fixtures['day']}
    with Driver(fixtures['accounts']) as driver:
        originals = []
        for ride in scenario['rides']:
            expect(200, driver.main('/board', {
                **rider_day, 'ride_id': ride['ride_id'], 'board_stop': ride['board_stop'],
            }))
            completed = expect(200, driver.main('/alight', {
                'ride_id': ride['ride_id'], 'alight_stop': ride['alight_stop'],
            }))
            originals.append(completed['payment_receipt'])
        before = expect(201, driver.main('/statement', rider_day))
        request = {**rider_day, **scenario['amendment']}
        amendment = expect(200, driver.main('/amend', request))
        after = expect(201, driver.main('/statement', rider_day))
        driver.restart()
        old = expect(200, driver.main(identifier_path('/statement', before['statement_id'])))
        same = expect(200, driver.main('/amend', request))
        original = expect(200, driver.main(identifier_path('/status/payment', 'D:R2')))['receipt']

    expected = {'before_points': 8, 'after_points': 5, 'refund_points': 3, 'net_points': 5}
    actual = {
        'before_points': amendment['before_points'], 'after_points': amendment['expected_points'],
        'refund_points': amendment['receipt']['refund']['entry']['points'],
        'net_points': amendment['receipt']['net_points'],
    }
    downstream_expected = {
        'payments': [['R1', 'debit', 4], ['R2', 'debit', 4], ['R2', 'refund', 3]],
        'balance': 15, 'net_points': 5, 'old_statement_points': 8,
        'refunded_debit_id': 'D:R2', 'same_statement': True, 'same_first_receipt': True,
        'same_original_debit': True,
    }
    downstream_actual = {
        'payments': [[row['ride_id'], row['kind'], row['points']] for row in after['payments']],
        'balance': after['wallet_balance'], 'net_points': after['payment_totals']['net_points'],
        'old_statement_points': old['quote']['total_points'],
        'refunded_debit_id': after['payments'][-1]['source_operation_id'], 'same_statement': old == before,
        'same_first_receipt': same == amendment, 'same_original_debit': original == originals[1],
    }
    if actual != expected or downstream_actual != downstream_expected:
        raise AssertionError((expected, actual, downstream_expected, downstream_actual))
    evidence = {
        'case_id': 'v4', 'input': {**scenario, **rider_day, 'opening_points': fixtures['accounts']['A']},
        'expected': expected, 'actual': actual, 'downstream_expected': downstream_expected,
        'downstream_actual': downstream_actual,
        'code_paths': ['pricing/tariff.py', 'pricing/revisions.py', 'settlement/reconciliation.py',
                       'wallet/refunds.py', 'statement/daily.py'],
        'oracle': '手算原应收为 4 加 4，新应收为 4 加 1。实退 8 减 5，余额为 20 减 8 加 3。',
    }
    print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    main()
