from tests.http_fixture import DAY, HTTPCase, identifier_path


class StatementTests(HTTPCase):
    def test_frozen_statement(self):
        self.complete_ride('Z-first')
        self.complete_ride('A-second')
        before = self.new_statement()
        self.assertEqual(8, before['quote']['total_points'])
        self.assertEqual({'debited_points': 8, 'refunded_points': 0, 'net_points': 8}, before['payment_totals'])
        self.assertEqual([], before['amendments'])
        amendment = self.expect(200, self.driver.main('/amend', self.amend_body(
            ride_id='A-second', predecessor_id='Z-first',
        )))
        after = self.new_statement()
        self.assertNotEqual(before['statement_id'], after['statement_id'])
        self.assertEqual(5, after['quote']['total_points'])
        self.assertEqual({'debited_points': 8, 'refunded_points': 3, 'net_points': 5}, after['payment_totals'])
        self.assertEqual(15, after['wallet_balance'])
        self.assertEqual(['D:Z-first', 'D:A-second', 'R:M1'], [entry['operation_id'] for entry in after['payments']])
        self.assertEqual([4, 4, 3], [entry['points'] for entry in after['payments']])
        self.assertEqual(['debit', 'debit', 'refund'], [entry['kind'] for entry in after['payments']])
        self.assertEqual(amendment['receipt']['ledger_sequences'], [entry['sequence'] for entry in after['payments']])
        self.assertEqual('D:A-second', after['payments'][2]['source_operation_id'])
        self.assertEqual(['D:A-second', 'R:M1'], after['rides'][1]['payment_operations'])
        self.assertIsNone(after['rides'][1]['original']['predecessor_id'])
        self.assertEqual('Z-first', after['rides'][1]['predecessor_id'])
        self.assertEqual(1, after['rides'][1]['fare']['points'])
        self.assertEqual([amendment], after['amendments'])
        self.driver.restart()
        self.assertEqual((200, before), self.driver.main(identifier_path('/statement', before['statement_id'])))
        self.assertEqual((200, after), self.driver.main(identifier_path('/statement', after['statement_id'])))
        self.assertEqual({'error': 'statement_not_found'}, self.expect(404, self.driver.main('/statement/S-999')))

    def test_pending_statement_and_unavailable_ledger(self):
        self.complete_ride('R1')
        self.complete_ride('R2')
        self.driver.hold_payment('R:M1')
        pending = self.assert_pending(self.driver.main('/amend', self.amend_body()))
        snapshot = self.new_statement()
        self.assertEqual(5, snapshot['quote']['total_points'])
        self.assertEqual(8, snapshot['payment_totals']['net_points'])
        self.assertEqual([pending], snapshot['amendments'])
        self.driver.hide_ledger('A', DAY)
        result = self.driver.main('/statement', {'rider_id': 'A', 'day': DAY})
        self.assertEqual({'error': 'wallet_unavailable'}, self.expect(503, result))
        self.expect(404, self.driver.main('/statement/S-2'))
        self.assertEqual((200, snapshot), self.driver.main(identifier_path('/statement', snapshot['statement_id'])))
