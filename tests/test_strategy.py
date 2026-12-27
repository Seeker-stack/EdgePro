"""Run:  uv run python -m unittest discover tests"""
import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from backtest import run                                                    # noqa: E402
from history import clean                                                    # noqa: E402
from rotation import Account, RotationRules, prepare, simulate               # noqa: E402
from strategy import Rules, atr, build_signals, position_size, rs_rank      # noqa: E402


def random_market(days=700, stocks=40, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2020-01-01", periods=days)
    cols = [f"S{i}" for i in range(stocks)]
    drift = np.linspace(-0.0005, 0.002, stocks)
    close = pd.DataFrame(50 * np.exp(np.cumsum(rng.normal(drift, 0.015, (days, stocks)), 0)), idx, cols)
    open_ = close.shift(1).fillna(50) * (1 + rng.normal(0, 0.003, close.shape))
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.01, close.shape))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.01, close.shape))
    vol = pd.DataFrame(rng.lognormal(13, 0.6, close.shape), idx, cols)
    return {"open": open_, "high": high, "low": low, "close": close, "volume": vol}, close.mean(axis=1)


def one_trade(o, h, l, c, rs=None, a=2.0, **kw):
    """One stock with a buy signal on day 0."""
    idx = pd.bdate_range("2024-01-01", periods=len(c))
    f = lambda v: pd.DataFrame({"X": np.array(v, float)}, idx)
    entry = f([1] + [0] * (len(c) - 1)).astype(bool)
    sig = {"atr": f([a] * len(c)), "rs": f(rs or [90] * len(c)), "entry": entry}
    return run({"open": f(o), "high": f(h), "low": f(l), "close": f(c)}, sig,
               kw.pop("cost", 0), "2024-01-01", "2024-12-31", Rules(**kw))


class Strategy(unittest.TestCase):
    def test_atr_counts_gaps(self):
        c = pd.Series([10.0] * 20 + [20.0])
        a = atr(c + 0.5, c - 0.5, c)
        self.assertAlmostEqual(a.iloc[19], 1.0)
        self.assertAlmostEqual(a.iloc[20], (13 * 1.0 + 10.5) / 14)

    def test_position_size(self):
        self.assertEqual(position_size(1_000_000, 500, 12), 166)        # 5000 / 30
        self.assertEqual(position_size(1_000_000, 500, 0.1), 500)       # 25% cap
        self.assertEqual(position_size(1_000_000, 500, float("nan")), 0)

    def test_rs_rank_order(self):
        panel, _ = random_market()
        last = rs_rank(panel["close"]).iloc[-1]
        self.assertEqual(last.max(), 100)
        self.assertGreater(last[-10:].mean(), last[:10].mean())

    def test_no_lookahead(self):
        panel, index = random_market()
        full = build_signals(panel, index, 0)
        self.assertGreater(full["entry"].to_numpy().sum(), 5)
        for cut in (400, 550, 650):
            part = build_signals({k: v.iloc[:cut] for k, v in panel.items()}, index.iloc[:cut], 0)
            for k in ("entry", "rs", "atr"):
                pd.testing.assert_frame_equal(part[k], full[k].iloc[:cut], check_freq=False)

    def test_money_adds_up(self):
        panel, index = random_market()
        curve, t = run(panel, build_signals(panel, index, 0), 0.002, "2020-01-01", "2023-01-01")
        self.assertGreater(len(t), 5)
        self.assertAlmostEqual(curve.iloc[-1], 1_000_000 + t.pnl.sum(), places=2)


class Cleaning(unittest.TestCase):
    def setUp(self):
        self.idx = pd.bdate_range("2024-01-01", periods=30)

    def panel(self, close):
        c = pd.DataFrame({"X": close}, self.idx, dtype=float)
        return {"open": c, "high": c, "low": c, "close": c, "volume": c * 0 + 1e6}

    def test_removes_spikes_and_negatives(self):
        v = [100.0] * 30
        v[10], v[20] = 900, -5
        index = pd.Series(100.0, self.idx)
        index.iloc[12:14] = 10
        p, ix = clean(self.panel(v), index)
        self.assertEqual(list(np.flatnonzero(p["close"]["X"].isna())), [10, 20])
        self.assertTrue((ix == 100).all())

    def test_missed_split_starts_history_afresh(self):
        p, _ = clean(self.panel([100.0] * 15 + [25.0] * 15), pd.Series(100.0, self.idx))
        self.assertEqual(p["close"]["X"].first_valid_index(), self.idx[15])
        self.assertEqual(p["close"]["X"].notna().sum(), 15)


class Rotation(unittest.TestCase):
    def setUp(self):
        panel, index = random_market(stocks=60)
        self.panel, self.index = panel, index
        self.d = prepare(panel, index, 0)
        self.args = (self.d, 0.002, "2021-03-01", "2022-08-01")

    def test_money_and_slots(self):
        curve, t, _ = simulate(*self.args)
        self.assertGreater(len(t), 15)
        self.assertAlmostEqual(curve.iloc[-1], 1_000_000 + t.pnl.sum(), places=2)
        for day in curve.index:
            self.assertLessEqual(((t.entry <= day) & (t.exit > day)).sum(), 15)

    def test_random_copy_has_same_timing(self):
        _, a, plan = simulate(*self.args)
        _, b, _ = simulate(*self.args, copy=plan, rng=np.random.default_rng(1))
        key = ["entry", "exit"]
        pd.testing.assert_frame_equal(a[key].sort_values(key, ignore_index=True),
                                      b[key].sort_values(key, ignore_index=True))
        self.assertNotEqual(sorted(a.ticker), sorted(b.ticker))

    def test_no_lookahead(self):
        cut = 600
        part = prepare({k: v.iloc[:cut] for k, v in self.panel.items()}, self.index.iloc[:cut], 0)
        for k in ("rs", "weight", "ok", "market_ok"):
            np.testing.assert_array_equal(part[k], self.d[k][:cut])

    def test_trailing_stop_fill(self):
        idx = pd.bdate_range("2024-01-01", periods=4)
        f = lambda v: np.array(v, float)[:, None]
        d = {"dates": idx, "names": pd.Index(["X"]), "open": f([100, 100, 105, 103]),
             "low": f([99, 99, 104, 90]), "close": f([100, 100, 110, 95]), "atr": f([2] * 4),
             "rs": f([90] * 4), "ok": f([1] * 4).astype(bool), "weight": f([0.1] * 4),
             "market_ok": np.ones(4, bool), "month_end": np.array([True, False, False, False])}
        account = Account(100_000, 0, RotationRules(stop_atr=4))
        for i in (1, 2, 3):
            account.day(d, i)
        # stop starts at 92, rises to 110 - 8 = 102, and day 3 trades through it
        self.assertEqual([(t["sell"], t["reason"], t["qty"]) for t in account.trades], [(102, "stop", 100)])

    def test_index_exit_sells_everything(self):
        self.d["market_ok"] = np.ones(len(self.d["dates"]), bool)
        cut = self.d["dates"].searchsorted("2022-01-15")
        self.d["market_ok"][cut:] = False
        _, t, _ = simulate(*self.args, RotationRules(index_exit=True))
        self.assertLess(t.exit.max(), pd.Timestamp("2022-02-10"))

    def test_buys_strongest_at_month_end(self):
        _, t, _ = simulate(*self.args)
        first = t[t.entry == t.entry.min()]
        s = self.d["dates"].get_loc(first.entry.iloc[0]) - 1
        self.assertTrue(self.d["month_end"][s])
        top = set(self.d["names"][np.argsort(-self.d["rs"][s])[:15]])
        self.assertEqual(set(first.ticker), top)


class Fills(unittest.TestCase):
    # entry at day 1 open = 100, ATR 2, so the first stop is 95
    def test_buys_next_open_and_stops_at_stop(self):
        _, t = one_trade([99, 100, 100], [99, 101, 101], [99, 99, 94], [99, 100, 96])
        self.assertEqual((t.buy[0], t.sell[0], t.reason[0], t.qty[0]), (100, 95, "stop", 1000))
        self.assertAlmostEqual(t.r[0], -1)

    def test_gap_below_stop_fills_at_open(self):
        _, t = one_trade([99, 100, 90], [99, 101, 91], [99, 99, 88], [99, 100, 89])
        self.assertEqual(t.sell[0], 90)
        self.assertAlmostEqual(t.r[0], -2)

    def test_trailing_stop(self):
        # close of 110 lifts the stop to 104, which day 3 hits
        _, t = one_trade([99, 100, 105, 108], [99, 101, 111, 109], [99, 99, 104, 103], [99, 100, 110, 104])
        self.assertEqual(t.sell[0], 104)

    def test_weak_rs_sells_next_open(self):
        _, t = one_trade([99, 100, 101, 102], [103] * 4, [99] * 4, [99, 100, 101, 102], rs=[90, 90, 40, 40])
        self.assertEqual((t.sell[0], t.reason[0]), (102, "weak RS"))

    def test_time_exit(self):
        _, t = one_trade([99, 100, 101, 102], [103] * 4, [99] * 4, [99, 100, 101, 102], max_days=2)
        self.assertEqual((t.sell[0], t.reason[0], t.days[0]), (102, "time", 2))

    def test_skips_large_gap_up(self):
        _, t = one_trade([99, 103, 103], [104] * 3, [99] * 3, [99, 103, 103])
        self.assertTrue(t.empty)

    def test_costs(self):
        curve, t = one_trade([99, 100, 100], [101] * 3, [99] * 3, [99, 100, 100], cost=0.001)
        self.assertAlmostEqual(t.pnl[0], -200)


if __name__ == "__main__":
    unittest.main()
