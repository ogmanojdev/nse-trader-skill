import unittest
from decimal import Decimal

from _load import common

ch = common("charges")


class Legs(unittest.TestCase):
    def test_stt_is_sell_side_only_for_intraday(self):
        buy = ch.leg_cost("buy", 100, 1324.40)
        sell = ch.leg_cost("sell", 100, 1324.40)
        self.assertEqual(buy["stt"], Decimal("0.00"))
        self.assertGreater(sell["stt"], Decimal("0"))
        # and stamp duty is buy side only, which is why the legs are not symmetric
        self.assertGreater(buy["stamp"], Decimal("0"))
        self.assertEqual(sell["stamp"], Decimal("0.00"))
        self.assertNotEqual(buy["total"], sell["total"])

    def test_the_exchange_bill_matches_the_circular_per_crore(self):
        """NSE/FA/73061 (27 Feb 2026, from 1 Mar 2026) moved the April-2023 IPFT
        top-up into the transaction charge without changing what a member pays.
        txn and ipft are therefore one bill in two lines, and the test that catches
        a half-applied revision is the TOTAL, in rupees per crore of turnover:
        307 for cash, 183 for futures, 3553 for a crore of options premium.
        Raising txn to 0.00307 while leaving ipft at 0.0001 double-counts 10 per
        crore and passes every other test in this file.
        """
        for product, per_crore in (("equity_intraday", "307"), ("equity_delivery", "307"),
                                   ("futures", "183"), ("options", "3553")):
            rates = ch.load_rates(None, product)
            for side in ("buy", "sell"):
                bill = (Decimal(rates["txn"][side]) + Decimal(rates["ipft"][side]))
                self.assertEqual(bill * Decimal("10000000") / Decimal("100"),
                                 Decimal(per_crore),
                                 "%s %s leg is not %s rupees per crore"
                                 % (product, side, per_crore))

    def test_delivery_pays_more_stt_and_a_dp_charge(self):
        intra = ch.leg_cost("sell", 100, 1324.40, "equity_intraday")
        deliv = ch.leg_cost("sell", 100, 1324.40, "equity_delivery")
        self.assertGreater(deliv["stt"], intra["stt"] * 3)
        self.assertGreater(deliv["dp"], Decimal("0"))
        self.assertEqual(intra["dp"], Decimal("0.00"))

    def test_brokerage_is_capped_and_charged_per_order(self):
        one = ch.leg_cost("buy", 100, 1324.40, orders=1)
        three = ch.leg_cost("buy", 100, 1324.40, orders=3)
        self.assertEqual(one["brokerage"], Decimal("20.00"))     # the cap, not 0.03%
        self.assertEqual(three["brokerage"], Decimal("60.00"))
        small = ch.leg_cost("buy", 1, 100.0)
        self.assertLess(small["brokerage"], Decimal("20.00"))    # under the cap, so the pct

    def test_a_bad_side_is_refused(self):
        with self.assertRaises(ch.ChargeError):
            ch.leg_cost("hold", 10, 100.0)
        with self.assertRaises(ch.ChargeError):
            ch.leg_cost("buy", 0, 100.0)


class RewardRisk(unittest.TestCase):
    def test_a_1R_trade_is_not_1R_after_costs(self):
        # The whole reason this module exists. 100 shares at 1324.40, 5.90 stop,
        # 1:1 target: gross 1.00, net 0.72.
        rr = ch.net_reward_risk(1324.40, 1318.50, 1330.30, 100)
        self.assertEqual(rr["gross_rr"], Decimal("1.00"))
        self.assertEqual(rr["net_rr"], Decimal("0.72"))
        self.assertLess(rr["net_reward"], rr["gross_reward"])
        self.assertGreater(rr["net_risk"], rr["gross_risk"])

    def test_costs_bite_less_as_the_target_widens(self):
        near = ch.net_reward_risk(1324.40, 1318.50, 1330.30, 100)   # 1R
        far = ch.net_reward_risk(1324.40, 1318.50, 1348.00, 100)    # about 4R
        self.assertLess(near["net_rr"] / near["gross_rr"], far["net_rr"] / far["gross_rr"])

    def test_breakeven_is_a_real_hurdle(self):
        be = ch.breakeven_move(1324.40, 100)
        self.assertGreater(be, Decimal("0.5"))
        self.assertLess(be, Decimal("2.0"))

    def test_a_stop_on_the_wrong_side_is_refused(self):
        with self.assertRaises(ch.ChargeError):
            ch.net_reward_risk(100.0, 110.0, 120.0, 10)             # long, stop above
        with self.assertRaises(ch.ChargeError):
            ch.net_reward_risk(100.0, 110.0, 120.0, 10, short=True)  # short, target above

    def test_a_short_moves_stt_to_the_entry(self):
        rr = ch.net_reward_risk(1324.40, 1330.30, 1318.50, 100, short=True)
        self.assertEqual(rr["gross_rr"], Decimal("1.00"))
        self.assertLess(rr["net_rr"], Decimal("1.00"))


class Money(unittest.TestCase):
    def test_indian_digit_grouping(self):
        self.assertEqual(ch.indian_group(100), "100")
        self.assertEqual(ch.indian_group(1000), "1,000")
        self.assertEqual(ch.indian_group(100000), "1,00,000")
        self.assertEqual(ch.indian_group(12345678), "1,23,45,678")

    def test_inr(self):
        self.assertEqual(ch.inr(1234.5), "₹1,234.50")
        self.assertEqual(ch.inr(12345678.5), "₹1,23,45,678.50")
        self.assertEqual(ch.inr(-500), "-₹500.00")

    def test_config_overrides_merge_over_the_defaults(self):
        import json
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            with open(p, "w") as fh:
                json.dump({"charges": {"equity_intraday":
                                       {"brokerage": {"flat": "0", "pct": "0", "cap": None}}}}, fh)
            rates = ch.load_rates(p, "equity_intraday")
            self.assertEqual(ch.leg_cost("buy", 100, 1000.0, rates=rates)["brokerage"],
                             Decimal("0.00"))
            # an untouched rate still comes from the defaults
            self.assertEqual(rates["stt"]["sell"], "0.025")


if __name__ == "__main__":
    unittest.main()


class AgainstTheBrokersContractNote(unittest.TestCase):
    """Measured against Zerodha's own virtual contract note on 2026-12-25.

    charges.py's docstring says to verify it against a real contract note before
    trusting a number to the rupee. Kite CLI shipped `kite margins charges`, which
    returns exactly that, so this is the verification. The order is the real
    Graviton cross in KALYANKJIL on 12 November 2026: 53,23,230 bought at 702.19
    against 53,21,168 sold at 702.81, which is 748 crore of turnover.

    The figures below are what the broker returned, kept to the decimals it gave.
    Two defects in this model turned up and are fixed: no delivery STT on the
    unsquared residual, and stamp duty not rounded to the rupee.
    """

    BUY_QTY, BUY_PX = 5323230, Decimal("702.19")
    SELL_QTY, SELL_PX = 5321168, Decimal("702.81")
    KITE_BUY = Decimal("253430.1091696222")
    KITE_SELL = Decimal("1074855.9602102845")

    def setUp(self):
        self.day = ch.day_cost(self.BUY_QTY, self.BUY_PX, self.SELL_QTY, self.SELL_PX)

    def test_the_whole_bill_agrees_within_two_paise(self):
        """The remainder is float64 in the broker's JSON against Decimal here, on a
        748 crore turnover. If this ever widens, a rate moved."""
        gap = abs(self.day["total"] - (self.KITE_BUY + self.KITE_SELL))
        self.assertLess(gap, Decimal("0.02"), "drifted from the contract note by %s" % gap)

    def test_each_leg_agrees_within_two_paise(self):
        self.assertLess(abs(self.day["buy"]["total"] - self.KITE_BUY), Decimal("0.02"))
        self.assertLess(abs(self.day["sell"]["total"] - self.KITE_SELL), Decimal("0.02"))

    def test_the_sell_leg_carries_the_whole_stt(self):
        # 0.025% of the sell turnover, the broker's 934942.52052
        self.assertEqual(self.day["sell"]["stt"], Decimal("934942.52"))

    def test_the_unsquared_residual_pays_delivery_stt_on_the_buy(self):
        """2,062 shares bought and not sold are a delivery, not an intraday trade,
        so they pay 0.1% on the buy. The broker charged 1447.91578 and this is
        2062 * 702.19 * 0.1%, which is where the old model read zero."""
        self.assertEqual(self.day["residual_qty"], 2062)
        self.assertEqual(self.day["residual_stt"], Decimal("1447.92"))
        self.assertEqual(ch.residual_stt(2062, Decimal("702.19")), Decimal("1447.92"))

    def test_delivery_stt_on_a_residual_is_four_times_the_intraday_sell_rate(self):
        # The point worth remembering: failing to square off costs more, not less.
        intraday = ch.leg_cost("SELL", 1000, Decimal("700"))["stt"]
        delivery = ch.residual_stt(1000, Decimal("700"))
        self.assertEqual(delivery, intraday * 4)

    def test_stamp_duty_is_rounded_to_the_nearest_rupee(self):
        """The broker carries a flat 112138 where the exact figure is 112137.566211.
        Stamp duty is a rupee-rounded levy, not a paisa one."""
        buy = ch.leg_cost("BUY", self.BUY_QTY, self.BUY_PX)
        self.assertEqual(buy["stamp"], Decimal("112138"))
        self.assertEqual(buy["stamp"] % 1, 0)

    def test_a_squared_off_day_still_agrees_with_round_trip(self):
        # day_cost must not change the answer for the case round_trip already handled.
        day = ch.day_cost(1000, Decimal("700"), 1000, Decimal("710"))
        rt = ch.round_trip(Decimal("700"), Decimal("710"), 1000)
        self.assertEqual(day["residual_qty"], 0)
        self.assertEqual(day["residual_stt"], Decimal("0.00"))
        self.assertEqual(day["total"], rt["total"])

    def test_a_residual_short_is_reported_and_not_invented(self):
        """Selling more than you bought goes to the exchange auction, whose cost is a
        per-settlement penalty and not a rate. Report it, do not guess it."""
        day = ch.day_cost(900, Decimal("700"), 1000, Decimal("700"))
        self.assertEqual(day["residual_qty"], -100)
        self.assertEqual(day["residual_stt"], Decimal("0.00"))
