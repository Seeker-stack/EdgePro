"""
rotation.py
-----------
Monthly RS rotation: hold the strongest stocks, sized by ATR.

At each month's last close, sell holdings whose RS rank fell below rs_keep and
fill the free slots with the highest-ranked liquid stocks, but only buy while the
index is above its long average. Orders fill at the next open.

Usage:  uv run src\\rotation.py      (compares RS picks with random picks)
"""

from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass

import numpy as np
import pandas as pd

from backtest import COST, curve_stats, equal_weight
from strategy import atr, rs_rank


@dataclass(frozen=True)
class RotationRules:
    slots: int = 15
    rs_keep: float = 60         # sell when the RS rank falls below this
    max_weight: float = 0.10    # largest new position as a share of the account
    index_days: int = 200
    stop_atr: float = 0         # trailing stop below the highest close (0 = none)
    index_exit: bool = False    # sell everything at month-end if the index is weak


def prepare(panel: dict, index_close: pd.Series, min_value: float,
            rules: RotationRules = RotationRules()) -> dict:
    """Arrays the simulation needs; each row uses only prices up to that close."""
    close = panel["close"].ffill(limit=5)
    index_close = index_close.reindex(close.index).ffill()
    rank = rs_rank(close)
    a = atr(panel["high"], panel["low"], close)
    atr_pct = (a / close).where(a > 0)
    ok = ((close * panel["volume"]).rolling(20).median() >= min_value) \
        & panel["close"].notna() & rank.notna() & atr_pct.notna()
    month = close.index.to_period("M")
    return {"dates": close.index, "open": panel["open"].to_numpy(float),
            "close": close.to_numpy(float), "low": panel["low"].to_numpy(float),
            "atr": a.to_numpy(float), "rs": rank.to_numpy(float),
            "ok": ok.to_numpy(bool), "names": close.columns,
            # a typical stock gets an equal share; twice the ATR gets half of it
            "weight": atr_pct.where(ok).median(axis=1).to_numpy()[:, None] / atr_pct.to_numpy(float) / rules.slots,
            "market_ok": (index_close > index_close.rolling(rules.index_days).mean()).to_numpy(),
            "month_end": np.append(month[1:] != month[:-1], False)}


class Account:
    """Cash and holdings. The backtest and the paper account both trade through this."""

    def __init__(self, capital: float, cost: float, rules: RotationRules = RotationRules()):
        self.cash, self.cost, self.rules = capital, cost, rules
        self.held = {}          # slot -> position; "j" is the stock's column in the data
        self.trades = []

    def value(self) -> float:
        return self.cash + sum(p["qty"] * p["last"] for p in self.held.values())

    def sell(self, d: dict, slot: int, i: int, price: float, reason: str) -> None:
        p, cost = self.held.pop(slot), self.cost
        self.cash += p["qty"] * price * (1 - cost)
        self.trades.append({
            "ticker": d["names"][p["j"]], "entry": p["entry"], "exit": d["dates"][i],
            "qty": p["qty"], "buy": p["price"], "sell": price, "reason": reason,
            "ret": price * (1 - cost) / (p["price"] * (1 + cost)) - 1,
            "pnl": p["qty"] * (price * (1 - cost) - p["price"] * (1 + cost))})

    def plan(self, d: dict, s: int) -> tuple[list, list]:
        """From the close of day s: (slots to sell, stocks to buy, best first)."""
        rs, rules = d["rs"][s], self.rules
        if rules.index_exit and not d["market_ok"][s]:
            return list(self.held), []
        out = [k for k, p in self.held.items() if not rs[p["j"]] >= rules.rs_keep]
        if not d["market_ok"][s]:
            return out, []
        mine = {p["j"] for p in self.held.values()}
        buys = [j for j in np.flatnonzero(d["ok"][s]) if j not in mine and rs[j] >= rules.rs_keep]
        return out, sorted(buys, key=lambda j: -rs[j])

    def quantity(self, d: dict, s: int, j: int, price: float, equity: float, cash: float) -> int:
        """Shares to buy: ATR-based weight, limited by max_weight and by cash."""
        share = min(d["weight"][s, j], self.rules.max_weight)
        return int(min(equity * share, cash / (1 + self.cost)) / price)

    def day(self, d: dict, i: int, copy: dict | None = None, rng=None) -> tuple[list, list] | None:
        """Trade day i. Returns (slots sold, slots bought) after a month-end, else None."""
        o, s, done = d["open"][i], i - 1, None
        if d["month_end"][s]:
            if copy is None:
                out, buys = self.plan(d, s)
                fill = None
            else:
                out, fill = copy.get(i, ([], []))
                out = [k for k in out if k in self.held]
            for k in out:
                p = self.held[k]
                self.sell(d, k, i, p["last"] if np.isnan(o[p["j"]]) else o[p["j"]], "rank")
            if copy is not None:
                mine = {p["j"] for p in self.held.values()}
                buys = [j for j in rng.permutation(np.flatnonzero(d["ok"][s])) if j not in mine]
            free = [k for k in range(self.rules.slots) if k not in self.held and (fill is None or k in fill)]
            equity, bought = self.value(), []
            for k, j in zip(free, [j for j in buys if not np.isnan(o[j])]):
                qty = self.quantity(d, s, j, o[j], equity, self.cash)
                if qty < 1:
                    continue
                self.cash -= qty * o[j] * (1 + self.cost)
                self.held[k] = {"j": j, "entry": d["dates"][i], "qty": qty, "price": o[j], "last": o[j],
                                "top": o[j], "stop": o[j] - self.rules.stop_atr * d["atr"][s, j]
                                if self.rules.stop_atr else 0.0}
                bought.append(k)
            done = (out, bought)

        for k in list(self.held):
            p = self.held[k]
            price = d["close"][i, p["j"]]
            if np.isnan(price):
                continue
            if self.rules.stop_atr:
                if d["low"][i, p["j"]] <= p["stop"]:
                    new = p["entry"] == d["dates"][i]
                    self.sell(d, k, i, p["stop"] if new else min(o[p["j"]], p["stop"]), "stop")
                    continue
                p["top"] = max(p["top"], price)
                p["stop"] = max(p["stop"], p["top"] - self.rules.stop_atr * d["atr"][i, p["j"]])
            p["last"] = price
        return done


def simulate(d: dict, cost: float, start: str, end: str, rules: RotationRules = RotationRules(),
             copy: dict | None = None, rng=None, capital: float = 1_000_000):
    """
    Return (daily account value, trades, schedule). With `copy` (the schedule of
    an earlier run) the same slots trade on the same days, but stocks are random.
    """
    first = max(d["dates"].searchsorted(start), 1)
    last = d["dates"].searchsorted(end, side="right")
    account, curve, schedule = Account(capital, cost, rules), [], {}
    for i in range(first, last):
        done = account.day(d, i, copy, rng)
        if done:
            schedule[i] = done
        curve.append(account.value())
    for k in list(account.held):
        account.sell(d, k, last - 1, account.held[k]["last"], "end of test")
    curve[-1] = account.cash
    trades = pd.DataFrame(account.trades)
    if len(trades):
        trades["days"] = d["dates"].get_indexer(trades.exit) - d["dates"].get_indexer(trades.entry)
    return pd.Series(curve, index=d["dates"][first:last]), trades, schedule


PERIODS = [("2014-07-01", "2020-12-31"), ("2021-01-01", "2026-12-31")]
RANDOM_RUNS = 100


def compare(job) -> list[dict]:
    from history import load_history
    from universe import MIN_TRADED_VALUE
    market, (start, end) = job
    panel, index_close = load_history(market)
    d = prepare(panel, index_close, MIN_TRADED_VALUE[market])
    curve, trades, schedule = simulate(d, COST[market], start, end)
    rng = np.random.default_rng(7)
    rand = pd.DataFrame([curve_stats(simulate(d, COST[market], start, end, copy=schedule, rng=rng)[0])
                         for _ in range(RANDOM_RUNS)])
    rs = curve_stats(curve)
    base = {"Market": market, "Period": f"{start[:4]}-{end[2:4]}"}
    return [{**base, "What": "RS rotation", **rs, "Trades": len(trades), "Win%": (trades.ret > 0).mean() * 100,
             "Days": trades.days.mean(), "Beats random% (CAGR)": (rand["CAGR%"] < rs["CAGR%"]).mean() * 100,
             "(Sharpe)": (rand["Sharpe"] < rs["Sharpe"]).mean() * 100},
            {**base, "What": "Random median", **rand.median().to_dict()},
            {**base, "What": "Index fund", **curve_stats(index_close.loc[start:end])},
            {**base, "What": "All liquid stocks", **curve_stats(equal_weight(panel, MIN_TRADED_VALUE[market], start, end))}]


def main():
    jobs = [(m, p) for m in COST for p in PERIODS]
    with ProcessPoolExecutor(len(jobs)) as pool:
        rows = [r for part in pool.map(compare, jobs) for r in part]
    print(pd.DataFrame(rows).round(2).to_string(index=False, na_rep=""))


if __name__ == "__main__":
    main()
