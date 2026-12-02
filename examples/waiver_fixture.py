"""HTTP sample inputs and an interceptable wallet relay."""

import json

from examples.replay import expect
from service_support import http_server
from settlement.service import serve_main
from tests.http_fixture import Driver, Relay, day_path, example, identifier_path
from wallet.service import serve_wallet


class InterceptRelay(Relay):
    def dispatch(self, method, parts, query, body):
        def forward():
            return super(InterceptRelay, self).dispatch(method, parts, query, body)

        hook = self.server.app.driver.around_wallet
        reply = forward() if hook is None else hook(method, parts, query, body, forward)
        if reply is None:
            self.close_connection = True
        return reply


class RelayDriver(Driver):
    def __init__(self, accounts=None):
        super().__init__(accounts)
        self.around_wallet = None

    def _open(self):
        self.wallet_url = self._start(serve_wallet(self.root / "wallet.sqlite3", self.accounts))
        relay = self._start(http_server(InterceptRelay, "127.0.0.1", 0, wallet_url=self.wallet_url,
                                        control=self.control, driver=self))
        self.main_url = self._start(serve_main(self.root / "main.sqlite3", relay))


def seed_rides(driver):
    fixture = example("fixtures.json")
    sample = example("day_walkthrough.json")
    scope = {"rider_id": sample["rider_id"], "day": fixture["day"]}
    debits = []
    for ride in sample["rides"]:
        expect(200, driver.main("/board", {**scope, "ride_id": ride["ride_id"],
                                          "board_stop": ride["board_stop"]}))
        completed = expect(200, driver.main("/alight", {"ride_id": ride["ride_id"],
                                                        "alight_stop": ride["alight_stop"]}))
        debits.append(completed["payment_receipt"]["entry"])
    return scope, {**scope, **sample["amendment"]}, debits


def ordinary_refund(driver, source, operation_id, points):
    scope = {name: source[name] for name in ("rider_id", "day", "ride_id", "quote_id")}
    command = {**scope, "kind": "refund", "operation_id": operation_id, "points": points,
               "source_operation_id": source["operation_id"]}
    return expect(200, driver.wallet("/pay", command))


def check(actual, expected):
    if actual != expected:
        raise AssertionError({"expected": expected, "actual": actual})


def main():
    with RelayDriver() as driver:
        scope, amendment, debits = seed_rides(driver)
        ledger_path = day_path("/ledger", **scope)
        observed = []

        def drop_amendment_reply(method, parts, query, body, forward):
            if method != "POST" or parts != ("pay",) or body["operation_id"] != "R:M1":
                return forward()
            before = expect(200, driver.wallet(ledger_path))
            receipt = expect(200, forward())
            after = expect(200, driver.wallet(ledger_path))
            observed.append((before["net_points"], after["net_points"], receipt))
            return None

        driver.around_wallet = drop_amendment_reply
        pending = expect(202, driver.main("/amend", amendment))
        check("receipt" in pending, False)
        check(len(observed), 1)
        before, after, original = observed[0]
        check((before, after), (8, 5))
        driver.around_wallet = None
        driver.restart()
        recovered = expect(200, driver.main("/amend", amendment))
        check(recovered["receipt"]["refund"], original)
        old = expect(201, driver.main("/statement", scope))
        check((old["quote"]["total_points"], old["payment_totals"]["net_points"]), (5, 5))
        check([item["points"] for item in debits], [4, 4])
        ordinary = ordinary_refund(driver, debits[0], "ordinary:R1", 1)
        check(ordinary["entry"]["source_operation_id"], debits[0]["operation_id"])
        ledger = expect(200, driver.wallet(ledger_path))
        check((ledger["net_points"], ledger["balance"]), (4, 16))
        check(expect(200, driver.main(identifier_path("/statement", old["statement_id"]))), old)
        print(json.dumps({"day": scope, "original_debits": [item["operation_id"] for item in debits],
                          "amendment_refund": original["entry"], "old_statement": old["statement_id"],
                          "pre_extra_refund_net": after, "post_extra_refund_net": ledger["net_points"]},
                         ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
