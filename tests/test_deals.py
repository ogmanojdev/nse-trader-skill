import io
import os
import unittest
from contextlib import redirect_stdout, redirect_stderr

from _load import FIX, load

deals = load("nse-deals", "deals")
FIXD = os.path.join(FIX, "nse-deals")


class Parsing(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(FIXD, "bulk.csv"), encoding="utf-8") as fh:
            self.bulk = deals.parse_deals(fh.read(), "bulk")

    def test_the_exchange_file_parses(self):
        self.assertTrue(self.bulk)
        d = self.bulk[0]
        for k in ("date", "symbol", "client", "side", "quantity", "price", "value_lacs"):
            self.assertIn(k, d)
        self.assertIn(d["side"], ("BUY", "SELL"))

    def test_value_is_quantity_times_price_in_lakh(self):
        for d in self.bulk[:20]:
            if d["quantity"] and d["price"]:
                self.assertAlmostEqual(d["value_lacs"], d["quantity"] * d["price"] / 100000.0,
                                       places=1)

    def test_both_files_load_through_one_entry_point(self):
        got = deals.fetch_deals(FIXD)
        self.assertTrue(got)
        self.assertEqual({d["kind"] for d in got}, {"bulk", "block"})


class Aggregation(unittest.TestCase):
    def test_a_crossed_trade_nets_to_zero_across_the_two_parties(self):
        """Both sides of a bulk deal are published, so the same shares appear twice.

        COHANCE in the captured session: JASUB PROPERTY HOLDINGS LLP bought 60 lakh
        shares and JASTI FAMILY TRUST sold 60 lakh, same day, same value. Read either
        line alone and it looks like conviction; it is a family restructuring.
        """
        raw = [
            {"symbol": "X", "client": "A", "side": "BUY", "quantity": 100,
             "price": 10.0, "value_lacs": 0.01, "kind": "bulk", "date": "2026-11-09"},
            {"symbol": "X", "client": "B", "side": "SELL", "quantity": 100,
             "price": 10.0, "value_lacs": 0.01, "kind": "bulk", "date": "2026-11-09"},
        ]
        agg = deals.aggregate(raw)
        self.assertEqual(len(agg), 2)
        self.assertEqual(sum(a["net_qty"] for a in agg), 0)

    def test_repeat_buying_by_one_client_accumulates(self):
        raw = [{"symbol": "X", "client": "FUND", "side": "BUY", "quantity": 100,
                "price": 10.0, "value_lacs": 0.01, "kind": "bulk", "date": d}
               for d in ("2026-11-05", "2026-11-06", "2026-11-09")]
        agg = deals.aggregate(raw)
        self.assertEqual(len(agg), 1)
        self.assertEqual(agg[0]["net_qty"], 300)
        self.assertEqual(agg[0]["dates"], ["2026-11-05", "2026-11-06", "2026-11-09"])

    def test_a_buy_and_a_sell_by_the_same_client_net_off(self):
        raw = [{"symbol": "X", "client": "A", "side": "BUY", "quantity": 300,
                "price": 10.0, "value_lacs": 0.03, "kind": "bulk", "date": "2026-11-09"},
               {"symbol": "X", "client": "A", "side": "SELL", "quantity": 100,
                "price": 10.0, "value_lacs": 0.01, "kind": "bulk", "date": "2026-11-09"}]
        agg = deals.aggregate(raw)
        self.assertEqual(agg[0]["net_qty"], 200)

    def test_sorted_by_absolute_value_so_sells_are_not_buried(self):
        values = [abs(a["net_value_lacs"]) for a in deals.aggregate(deals.fetch_deals(FIXD))]
        self.assertEqual(values, sorted(values, reverse=True))


class EndToEnd(unittest.TestCase):
    def test_it_runs_offline_and_writes_indian_numbers(self):
        buf, err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            rc = deals.main(["--offline", FIXD, "--no-write", "--show", "4"])
        out = buf.getvalue()
        self.assertEqual(rc, 0, out + err.getvalue())
        self.assertIn("Bulk and block deals", out)
        self.assertIn("lakh", out)

    def test_a_round_trip_is_not_reported_as_a_buy(self):
        """A market maker who buys and sells the same size ends a few shares long
        while taking cash out. Printing the share sign alone called that a buy."""
        raw = [{"symbol": "X", "client": "HFT", "side": "BUY", "quantity": 5323230,
                "price": 702.19, "value_lacs": 37379.19, "kind": "bulk",
                "date": "2026-11-12"},
               {"symbol": "X", "client": "HFT", "side": "SELL", "quantity": 5321168,
                "price": 702.81, "value_lacs": 37397.70, "kind": "bulk",
                "date": "2026-11-12"}]
        agg = deals.aggregate(raw)
        self.assertEqual(agg[0]["net_qty"], 2062)
        self.assertLess(agg[0]["net_value_lacs"], 0)       # cash came out, not in
        rows = deals.deal_lines(agg[0])
        self.assertIn("crossed", rows[0])
        self.assertIn("received", rows[0])
        self.assertNotIn("bought", rows[0])                # the headline must not say buy
        self.assertIn("53,23,230", rows[1])                # the gross size is shown
        self.assertIn("53,21,168", rows[1])

    def test_a_symbol_filter_works(self):
        buf, err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            rc = deals.main(["--offline", FIXD, "--symbols", "COHANCE", "--no-write"])
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        if "0 prints" not in out:
            self.assertIn("COHANCE", out)


if __name__ == "__main__":
    unittest.main()


class DealHistory(unittest.TestCase):
    """The latest-session file and the history CSV are not the same file.

    bulk.csv carries one session. History comes from an API path whose JSON form
    caps at 70 rows sorted by symbol and says nothing about it, so the fixture here
    is the CSV form of a real day: 12 November 2026, 134 disclosed bulk deals, which
    is 64 more than the JSON form will admit to.
    """

    def setUp(self):
        with open(os.path.join(FIXD, "bulk-history.csv"), encoding="utf-8") as fh:
            self.text = fh.read()
        self.rows = deals.parse_deals(self.text, "bulk")

    def test_the_fixture_still_carries_the_byte_order_mark(self):
        # Without this the BOM test below proves nothing.
        self.assertEqual(self.text[:1], "﻿")

    def test_the_date_survives_the_byte_order_mark(self):
        """The BOM defeats the quoting on the first field, so Date becomes
        '\\ufeff"Date "' and every row dates to None. nsedata.rows_of strips it."""
        self.assertTrue(self.rows)
        self.assertTrue(all(r["date"] == "2026-11-12" for r in self.rows),
                        "a history row lost its date to the BOM")

    def test_the_spaced_side_header_is_read(self):
        """This file says 'Buy / Sell' where bulk.csv says 'Buy/Sell'. Reading only
        the one spelling left side empty, and the old fallback called that a SELL,
        so every buy in a historical range was reported as a sale."""
        sides = {r["side"] for r in self.rows}
        self.assertEqual(sides, {"BUY", "SELL"}, "history parsed to a single side")

    def test_an_unrecognised_side_is_not_quietly_a_sell(self):
        one = deals.parse_deals(
            '"Date ","Symbol ","Client Name ","Buy / Sell ","Quantity Traded ",'
            '"Trade Price / Wght. Avg. Price "\n'
            '"12-NOV-2026","X","SOMEONE","","1","2"\n', "bulk")
        self.assertEqual(one[0]["side"], None)

    def test_the_graviton_cross_reads_back_exactly_as_disclosed(self):
        """The trade the Sixty-Two Paise article is about, and the one the JSON form
        of this endpoint drops: the day's rows stop at JARO, and Kalyan starts with K."""
        k = [r for r in self.rows if r["symbol"] == "KALYANKJIL"]
        self.assertEqual(len(k), 2)
        buy = next(r for r in k if r["side"] == "BUY")
        sell = next(r for r in k if r["side"] == "SELL")
        self.assertEqual(buy["quantity"], 5323230)
        self.assertEqual(sell["quantity"], 5321168)
        self.assertAlmostEqual(buy["price"], 702.19, places=2)
        self.assertAlmostEqual(sell["price"], 702.81, places=2)
        self.assertAlmostEqual(sell["price"] - buy["price"], 0.62, places=2)
        self.assertIn("GRAVITON", buy["client"])

    def test_symbols_after_jaro_are_present_at_all(self):
        """The point of the CSV form. If this drops below about 70 the JSON cap has
        crept back in."""
        self.assertGreater(len(self.rows), 70)
        late = [r for r in self.rows if r["symbol"] > "JARO"]
        self.assertTrue(late, "nothing after JARO: the 70 row cap is back")

    def test_history_loads_through_the_offline_path(self):
        got = deals.fetch_deals_history("2026-11-12", "2026-11-12", FIXD)
        self.assertTrue(got)
        self.assertTrue(any(r["symbol"] == "KALYANKJIL" for r in got))


class HistoryPath(unittest.TestCase):
    def test_it_asks_for_csv_and_never_json(self):
        import datetime
        p = deals.nsedata.deals_history_path("bulk", datetime.date(2026, 11, 12),
                                             datetime.date(2026, 11, 12))
        self.assertIn("csv=true", p)
        self.assertIn("optionType=bulk_deals", p)
        self.assertIn("from=12-11-2026", p)
        self.assertIn("to=12-11-2026", p)

    def test_it_takes_a_string_already_in_the_exchange_format(self):
        p = deals.nsedata.deals_history_path("block", "01-11-2026", "30-11-2026")
        self.assertIn("optionType=block_deals", p)
        self.assertIn("from=01-11-2026&to=30-11-2026", p)

    def test_it_refuses_a_kind_the_exchange_does_not_publish(self):
        with self.assertRaises(deals.nsedata.DataError):
            deals.nsedata.deals_history_path("short", "01-11-2026", "01-11-2026")

    def test_a_backwards_range_is_refused_before_the_network(self):
        a = type("A", (), {"start": "2026-11-12", "end": "2026-11-01", "offline": FIXD,
                           "symbols": None, "min_value": 0.0, "show": 5, "raw": False,
                           "out": "x.json", "no_write": True, "json": False})()
        with self.assertRaises(deals.DealError):
            deals.cmd_deals(a)
