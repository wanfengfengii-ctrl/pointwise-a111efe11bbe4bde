from tests.http_fixture import DAY, HTTPCase, day_path, identifier_path


W1 = {'waiver_id': 'W1', 'rider_id': 'A', 'day': DAY}


class WaiverTests(HTTPCase):
    def seed_two_debits(self):
        self.complete_ride('R1')
        self.complete_ride('R2')

    def amend(self, amendment_id='M1'):
        return self.expect(200, self.driver.main('/amend', self.amend_body(amendment_id)))

    def waiver(self, body=W1):
        return self.driver.main('/waiver', body)

    def status(self, waiver_id='W1'):
        return self.driver.main(identifier_path('/status/waiver', waiver_id))

    def assert_settled(self, body):
        self.assertEqual('settled', body['status'])
        receipt = body['receipt']
        self.assertEqual((body['waiver_id'], body['rider_id'], body['day']),
                         (receipt['waiver_id'], receipt['rider_id'], receipt['day']))

    def assert_waiver_quote(self, rider_id='A', day=DAY):
        fare = self.quote(rider_id, day)
        self.assertEqual(0, fare['total_points'])
        self.assertEqual('W1', fare['waiver_id'])
        self.assertEqual(0, sum(line['points'] for line in fare['lines']))
        return fare

    def test_waiver_after_amendment(self):
        self.seed_two_debits()
        amendment = self.amend()
        self.assertEqual(5, amendment['receipt']['net_points'])
        before = self.quote()
        self.assertEqual(5, before['total_points'])
        self.driver.hold_waiver('W1')
        pending = self.assert_pending(self.waiver())
        self.assertEqual((202, pending), self.status())
        # Still the old tariff while the wallet has not confirmed the waiver.
        self.assertEqual(before, self.quote())
        self.assert_ledger([('R1', 'debit', 4), ('R2', 'debit', 4), ('R2', 'refund', 3)])
        self.driver.release_waiver('W1')
        settled = self.expect(200, self.waiver())
        self.assert_settled(settled)
        refunds = settled['receipt']['refunds']
        self.assertEqual([('R1', 4, 'D:R1'), ('R2', 1, 'D:R2')],
                         [(item['ride_id'], item['points'], item['source_operation_id']) for item in refunds])
        self.assertEqual(0, self.ledger()['net_points'])
        self.assertEqual(20, self.ledger()['balance'])
        waiver_quote = self.assert_waiver_quote()
        self.assertEqual(quote_body(self, waiver_quote['quote_id']), waiver_quote)
        statement = self.expect(201, self.driver.main('/statement', {'rider_id': 'A', 'day': DAY}))
        self.assertEqual(0, statement['quote']['total_points'])
        self.assertEqual(0, statement['payment_totals']['net_points'])
        self.assertEqual(settled['receipt'], statement['waiver'])

    def test_precondition_requires_completed_and_debited(self):
        self.complete_ride('R1')
        self.board_ride('R2')
        self.assertEqual({'error': 'day_ride_open'}, self.expect(422, self.waiver()))
        self.assert_ledger([('R1', 'debit', 4)])
        self.assertEqual(4, self.quote()['total_points'])
        # No waiver number was consumed by the failed attempt.
        self.expect(404, self.status())
        self.expect(200, self.driver.main('/alight', {'ride_id': 'R2', 'alight_stop': '社区中心'}))
        empty_day = {'waiver_id': 'W2', 'rider_id': 'A', 'day': '2026-11-13'}
        self.assertEqual({'error': 'no_day_rides'}, self.expect(422, self.waiver(empty_day)))

    def test_wallet_waiver_direct_replay_and_zero_group(self):
        self.seed_two_debits()
        self.expect(200, self.waiver())
        # The wallet's own group endpoint replays the same fixed receipt.
        self.assertEqual((200, self.expect(200, self.waiver())), self.driver.main('/waiver', W1))
        self.assertEqual({'error': 'waiver_conflict'}, self.expect(409, self.driver.wallet('/waiver', {
            **W1, 'rider_id': 'B',
        })))
        receipt = self.expect(200, self.driver.wallet('/waiver', W1))
        self.assertEqual('W1', receipt['waiver_id'])

    def test_pending_amendment_blocks(self):
        self.seed_two_debits()
        self.driver.hold_payment('R:M1')
        self.assert_pending(self.driver.main('/amend', self.amend_body()))
        self.assertEqual({'error': 'day_amendment_pending'}, self.expect(422, self.waiver()))
        self.expect(404, self.status())

    def test_conflicts_and_day_scope(self):
        self.seed_two_debits()
        self.expect(200, self.waiver())
        self.assertEqual({'error': 'waiver_conflict'},
                         self.expect(409, self.waiver({**W1, 'rider_id': 'B'})))
        self.assertEqual({'error': 'day_waiver_exists'},
                         self.expect(409, self.waiver({**W1, 'waiver_id': 'W2'})))
        # Replaying the exact same request (same number, same parameters) returns the receipt.
        self.assertEqual((200, self.expect(200, self.waiver())), self.driver.main('/waiver', W1))
        # A different rider-day is unaffected.
        other = self.complete_ride('B1', 'B')
        self.assertEqual(8, other['payment_receipt']['balance_after'])
        self.assertEqual(4, self.quote('B', DAY)['total_points'])

    def test_changed_retry_after_pending(self):
        self.seed_two_debits()
        self.driver.hold_waiver('W1')
        pending = self.assert_pending(self.waiver())
        prior = self.ledger()
        self.assertEqual({'error': 'waiver_conflict'},
                         self.expect(409, self.waiver({**W1, 'day': '2026-11-13'})))
        self.assertEqual({'error': 'day_waiver_exists'},
                         self.expect(409, self.waiver({**W1, 'waiver_id': 'W2'})))
        self.assertEqual((202, pending), self.status())
        self.assertEqual(prior, self.ledger())

    def test_day_frozen_after_waiver(self):
        self.seed_two_debits()
        self.amend()
        self.expect(200, self.waiver())
        self.assertEqual({'error': 'day_waived'}, self.expect(409, self.driver.main('/board', {
            'ride_id': 'R3', 'rider_id': 'A', 'day': DAY, 'board_stop': '榆桥站',
        })))
        # Replaying an original ride receipt and the settled amendment still succeeds.
        self.expect(200, self.driver.main('/board', {
            'ride_id': 'R1', 'rider_id': 'A', 'day': DAY, 'board_stop': '榆桥站',
        }))
        self.assertEqual({'error': 'day_waived'},
                         self.expect(409, self.driver.main('/amend', self.amend_body('M2'))))
        self.assertEqual((200, self.amend()), self.driver.main('/amend', self.amend_body('M1')))

    def test_new_ride_waiting_before_waiver_is_kept(self):
        # An open ride blocks acceptance, so the waiver cannot freeze an unfinished day.
        self.complete_ride('R1')
        self.board_ride('R2')
        self.expect(422, self.waiver())
        self.assertEqual(['R1'], [line['ride_id'] for line in self.quote()['lines']])

    def test_zero_refunds_when_day_already_refunded(self):
        first = self.complete_ride('R1')
        self.complete_ride('R2')
        for ride_id, points in (('R1', 4), ('R2', 4)):
            command = {'kind': 'refund', 'operation_id': 'ordinary:' + ride_id, 'rider_id': 'A', 'day': DAY,
                       'ride_id': ride_id, 'points': points,
                       'quote_id': self.quote()['quote_id'], 'source_operation_id': 'D:' + ride_id}
            self.expect(200, self.driver.wallet('/pay', command))
        prior = self.ledger()
        self.assertEqual(0, prior['net_points'])
        settled = self.expect(200, self.waiver())
        refunds = settled['receipt']['refunds']
        self.assertEqual([0, 0], [item['points'] for item in refunds])
        for item in refunds:
            self.assertIsNone(item['operation_id'])
        self.assertEqual(prior['entries'], self.ledger()['entries'])
        self.assertEqual(20, self.ledger()['balance'])
        statement = self.expect(201, self.driver.main('/statement', {'rider_id': 'A', 'day': DAY}))
        self.assertEqual(0, statement['quote']['total_points'])
        self.assertEqual(settled['receipt'], statement['waiver'])

    def test_dropped_reply_then_quote_and_statement(self):
        self.seed_two_debits()
        self.amend()
        self.driver.drop_waiver_reply('W1')
        pending = self.assert_pending(self.waiver())
        # Reading the outcome back through the status route sees the settled receipt.
        self.assertEqual(200, self.status()[0])
        self.assert_settled(self.status()[1])
        # The lost reply landed in the wallet: the quote must already be zero.
        self.assertEqual(0, self.ledger()['net_points'])
        fare = self.assert_waiver_quote()
        statement = self.expect(201, self.driver.main('/statement', {'rider_id': 'A', 'day': DAY}))
        self.assertEqual(0, statement['payment_totals']['net_points'])
        self.assertEqual(
            [('R1', 'refund', 4), ('R2', 'refund', 1)],
            [(entry['ride_id'], entry['kind'], entry['points']) for entry in self.ledger()['entries'][-2:]],
        )
        self.driver.restart()
        self.assertEqual((200, self.expect(200, self.waiver())), self.driver.main('/status/waiver/W1'))
        self.assert_settled(self.expect(200, self.waiver()))
        # Old statement re-reads unchanged; issued waived quote re-reads unchanged.
        self.assertEqual(statement, self.expect(200, self.driver.main(identifier_path(
            '/statement', statement['statement_id']))))
        self.assertEqual(fare, self.expect(200, self.driver.main(identifier_path('/quote', fare['quote_id']))))


def quote_body(case, quote_id):
    return case.expect(200, case.driver.main(identifier_path('/quote', quote_id)))


class WaiverUnreadableTests(HTTPCase):
    def seed_two_debits(self):
        self.complete_ride('R1')
        self.complete_ride('R2')

    def test_unresolved_wallet_blocks_quote_and_statement(self):
        self.seed_two_debits()
        self.driver.hold_waiver('W1')
        self.assert_pending(self.driver.main('/waiver', W1))
        # The wallet cannot be read: current quote and freshly signed statement are held back.
        self.driver.hide_waiver('W1')
        self.assertEqual({'error': 'waiver_unresolved'}, self.expect(
            503, self.driver.main(day_path('/quote'))))
        self.driver.hide_waiver('W1')
        self.assertEqual({'error': 'waiver_unresolved'}, self.expect(
            503, self.driver.main('/statement', {'rider_id': 'A', 'day': DAY})))
        # Reading the outcome directly still says pending without a receipt.
        self.driver.hide_waiver('W1')
        pending = self.assert_pending(self.driver.main(identifier_path('/status/waiver', 'W1')))
        self.assertEqual('pending', pending['status'])

    def test_signed_artifacts_survive_unresolved_wallet(self):
        self.seed_two_debits()
        old_quote = self.quote()
        old_statement = self.new_statement()
        self.driver.hold_waiver('W1')
        self.assert_pending(self.driver.main('/waiver', W1))
        self.driver.hide_waiver('W1')
        self.assertEqual(old_quote, self.expect(200, self.driver.main(
            identifier_path('/quote', old_quote['quote_id']))))
        self.assertEqual(old_statement, self.expect(200, self.driver.main(
            identifier_path('/statement', old_statement['statement_id']))))

    def test_partial_ordinary_refund_before_waiver(self):
        # WAIVER.md walkthrough: refund R1 by 1 point first, then the waiver refunds 3 and 1.
        first = self.complete_ride('R1')
        self.complete_ride('R2')
        self.expect(200, self.driver.main('/amend', self.amend_body()))
        ordinary = {'kind': 'refund', 'operation_id': 'ordinary:R1', 'rider_id': 'A', 'day': DAY,
                    'ride_id': 'R1', 'points': 1, 'quote_id': first['payment_instruction']['quote_id'],
                    'source_operation_id': 'D:R1'}
        self.expect(200, self.driver.wallet('/pay', ordinary))
        settled = self.expect(200, self.driver.main('/waiver', W1))
        refunds = settled['receipt']['refunds']
        self.assertEqual([('R1', 3, 'D:R1'), ('R2', 1, 'D:R2')],
                         [(item['ride_id'], item['points'], item['source_operation_id'])
                          for item in refunds])
        self.assertEqual(0, self.ledger()['net_points'])
        self.assertEqual(20, self.ledger()['balance'])
        self.assertEqual(0, self.quote()['total_points'])