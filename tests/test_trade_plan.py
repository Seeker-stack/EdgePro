import json
import os
import sys
import unittest
from datetime import datetime

import numpy as np
import pandas as pd
import pytz

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.dirname(__file__))
import trade_plan as tp                                      # noqa: E402
from backtest import COST                                    # noqa: E402
from rotation import prepare, simulate                       # noqa: E402
from test_strategy import random_market                      # noqa: E402


class PaperAccount(unittest.TestCase):
    def setUp(self):
        self.panel, self.index = random_market(stocks=60)
        self.panel["volume"] *= 100
        self.start = 330

    def cut(self, n, panel=None):
        return {k: v.iloc[:n] for k, v in (panel or self.panel).items()}, self.index.iloc[:n]

    def play(self, steps, change=None):
        state = tp.advance(None, *self.cut(self.start), "NSE")
        for n in steps:
            panel = change(n) if change else None
            state = json.loads(json.dumps(tp.advance(state, *self.cut(n, panel), "NSE")))
        return state

    def test_daily_updates_match_backtest(self):
        daily, once = self.play(range(self.start + 1, 601)), self.play([600])
        d = prepare(*self.cut(600), tp.MIN_TRADED_VALUE["NSE"])
        dates = d["dates"]
        curve, trades, _ = simulate(d, COST["NSE"], dates[self.start], dates[599])
        self.assertGreater(len(daily["trades"]), 5)
        self.assertEqual(len(daily["curve"]), 600 - self.start + 1)
        for state in (daily, once):
            self.assertAlmostEqual(state["curve"][-2][1], curve.iloc[-2], places=2)
        self.assertEqual(daily["trades"], once["trades"])

    def test_same_day_twice_changes_nothing(self):
        a = self.play([500])
        self.assertEqual(json.loads(json.dumps(tp.advance(a, *self.cut(500), "NSE"))), a)

    def test_split_does_not_change_value(self):
        a = self.play([500])
        name = next(iter(a["held"].values()))["ticker"]
        split = {k: v.copy() for k, v in self.panel.items()}
        for k in ("open", "high", "low", "close"):
            split[k][name] /= 2
        split["volume"][name] *= 2
        plain, adjusted = (tp.advance(a, *self.cut(510, p), "NSE") for p in (self.panel, split))
        self.assertAlmostEqual(plain["curve"][-1][1], adjusted["curve"][-1][1], places=2)

    def test_stock_leaving_the_data_is_sold(self):
        a = self.play([500])
        name = next(iter(a["held"].values()))["ticker"]
        gone = {k: v.drop(columns=name) for k, v in self.panel.items()}
        b = tp.advance(a, *self.cut(540, gone), "NSE")
        self.assertNotIn(name, [p["ticker"] for p in b["held"].values()])
        self.assertIn(name, [t["ticker"] for t in b["trades"]])

    def test_plan_matches_next_trades(self):
        ends = np.flatnonzero(prepare(*self.cut(600), 0)["month_end"])
        n = int(ends[ends > 480][0]) + 1                     # data up to a month-end close
        a = self.play([n])
        b = tp.advance(a, *self.cut(n + 1), "NSE")
        after = {p["ticker"] for p in b["held"].values()}
        self.assertEqual({r["ticker"] for r in a["plan"] if r["action"] != "SELL"}, after)

    def test_unfinished_day_is_dropped(self):
        idx = pd.DatetimeIndex(["2026-12-29", "2026-12-30"])
        s = pd.Series([1.0, 2.0], idx)
        for hour, days in ((15, 1), (17, 2)):
            now = pytz.timezone("Asia/Kolkata").localize(datetime(2026, 12, 30, hour))
            self.assertEqual(len(tp.finished_days({}, s, "NSE", now)[1]), days)

    def test_action_day(self):
        day = pd.Timestamp
        self.assertFalse(tp.is_action_day("2026-12-24", day("2026-12-27")))
        self.assertTrue(tp.is_action_day("2026-12-31", day("2026-12-31")))
        self.assertTrue(tp.is_action_day("2026-12-30", day("2027-01-01")))


if __name__ == "__main__":
    unittest.main()
