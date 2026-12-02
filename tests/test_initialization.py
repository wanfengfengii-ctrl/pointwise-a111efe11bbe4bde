from tests.http_fixture import HTTPCase, identifier_path


class InitializationTests(HTTPCase):
    def test_repeated_seed_keeps_accounts_and_ledger(self):
        first = self.complete_ride('R1')
        second = self.complete_ride('B1', 'B')
        before_a, before_b = self.ledger(), self.ledger('B')
        self.assertEqual(16, before_a['balance'])
        self.assertEqual(8, before_b['balance'])
        for seed in ({'A': 99, 'B': 1, 'C': 7}, {'A': 0, 'B': 99, 'C': 2}):
            with self.subTest(seed=seed):
                self.driver.restart(seed)
                self.assertEqual(before_a, self.ledger())
                self.assertEqual(before_b, self.ledger('B'))
                self.assertEqual(7, self.ledger('C')['balance'])
                self.assertEqual([], self.ledger('C')['entries'])
                for payment in (first, second):
                    path = identifier_path('/receipt', payment['payment_instruction']['operation_id'])
                    self.assertEqual((200, payment['payment_receipt']), self.driver.wallet(path))
