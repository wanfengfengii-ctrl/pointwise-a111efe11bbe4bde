from tests.http_fixture import DAY, HTTPCase, day_path, identifier_path


class RideTests(HTTPCase):
    def test_single_ride(self):
        board = self.board_ride('R1')
        self.assertEqual(board, self.board_ride('R1'))
        changed = {'ride_id': 'R1', 'rider_id': 'A', 'day': DAY, 'board_stop': '北站'}
        self.assertEqual({'error': 'boarding_conflict'}, self.expect(409, self.driver.main('/board', changed)))
        finish = {'ride_id': 'R1', 'alight_stop': '河东站'}
        completed = self.expect(200, self.driver.main('/alight', finish))
        self.assertEqual('榆桥站', completed['alighting']['board_stop'])
        self.assertEqual(4, completed['fare']['points'])
        command, receipt = completed['payment_instruction'], completed['payment_receipt']
        self.assertEqual(16, receipt['balance_after'])
        self.assertEqual(4, receipt['net_points_after'])
        self.assertEqual('D:R1', command['operation_id'])
        original_quote = self.expect(200, self.driver.main(identifier_path('/quote', command['quote_id'])))
        self.assertEqual([('R1', 4)], [(line['ride_id'], line['points']) for line in original_quote['lines']])
        self.driver.restart()
        self.assertEqual(board, self.board_ride('R1'))
        self.assertEqual((200, completed), self.driver.main('/alight', finish))
        self.assertEqual((200, receipt), self.driver.wallet('/pay', command))
        self.assertEqual({'error': 'payment_conflict'}, self.expect(409, self.driver.wallet('/pay', {
            **command, 'points': 1,
        })))
        self.assertEqual({'error': 'alighting_conflict'}, self.expect(409, self.driver.main('/alight', {
            **finish, 'alight_stop': '错站',
        })))
        self.assertEqual(16, self.assert_ledger([('R1', 'debit', 4)])['balance'])

    def test_transfer_fare(self):
        self.complete_ride('R1')
        second = self.complete_ride('R2', predecessor='R1')
        fare = self.quote()
        self.assertEqual(5, fare['total_points'])
        self.assertEqual([('R1', 4, 'base_fare'), ('R2', 1, 'confirmed_transfer')],
                         [(line['ride_id'], line['points'], line['reason']) for line in fare['lines']])
        self.assertEqual('R1', second['alighting']['predecessor_id'])
        self.assertEqual(1, second['payment_receipt']['entry']['points'])
        self.assertEqual(15, self.assert_ledger([('R1', 'debit', 4), ('R2', 'debit', 1)])['balance'])

    def test_no_transfer(self):
        self.complete_ride('R1')
        self.complete_ride('R2')
        self.assertEqual(8, self.quote()['total_points'])
        self.assert_ledger([('R1', 'debit', 4), ('R2', 'debit', 4)])

    def test_valid_predecessor(self):
        self.complete_ride('early-day', day='2026-11-11')
        self.board_ride('R1')
        self.board_ride('R2')
        self.complete_ride('later-board')
        finish = {'ride_id': 'R2', 'alight_stop': '河东站'}
        for previous in ('early-day', 'later-board', 'R1', 'missing'):
            with self.subTest(previous=previous):
                self.assertEqual({'error': 'invalid_predecessor'}, self.expect(422, self.driver.main('/alight', {
                    **finish, 'predecessor_id': previous,
                })))
        self.assertEqual(['later-board'], [line['ride_id'] for line in self.quote()['lines']])
        self.assert_ledger([('later-board', 'debit', 4)])
        self.expect(200, self.driver.main('/alight', {'ride_id': 'R1', 'alight_stop': '河东站'}))
        self.expect(200, self.driver.main('/alight', {**finish, 'predecessor_id': 'R1'}))
        self.assertEqual([('R1', 4), ('R2', 1), ('later-board', 4)],
                         [(line['ride_id'], line['points']) for line in self.quote()['lines']])
        self.assert_ledger([('later-board', 'debit', 4), ('R1', 'debit', 4), ('R2', 'debit', 1)])

    def test_missing_board(self):
        response = self.driver.main('/alight', {'ride_id': 'missing', 'alight_stop': '河东站'})
        self.assertEqual({'error': 'boarding_not_found'}, self.expect(404, response))
        self.assertEqual([], self.quote()['lines'])
        self.assertEqual(20, self.assert_ledger([])['balance'])

    def test_empty_and_invalid_days(self):
        self.assertEqual(0, self.quote()['total_points'])
        self.assertEqual([], self.quote()['lines'])
        for day in ('2026-02-29', '20261112', '2026-11-12 '):
            with self.subTest(day=day):
                self.assertEqual({'error': 'invalid_day'}, self.expect(400, self.driver.main(day_path('/quote', day=day))))
                self.expect(400, self.driver.main('/board', {
                    'rider_id': 'A', 'ride_id': 'R1', 'day': day, 'board_stop': '榆桥站',
                }))
        self.expect(404, self.driver.main('/alight', {'ride_id': 'R1', 'alight_stop': '河东站'}))
        self.assert_ledger([])
