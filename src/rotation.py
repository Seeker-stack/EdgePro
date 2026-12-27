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


def prepare(panel: dict, index_close: pd.Series, min_value: float,
            rules: RotationRules = RotationRules()) -> dict:
    """Arrays the simulation needs; each row uses only prices up to that close."""
    close = panel["close"].ffill(limit=5)
    index_close = index_close.reindex(close.index).ffill()
    rank = rs_rank(close)
    atr_pct = atr(panel["high"], panel["low"], close) / close
    ok = ((close * panel["volume"]).rolling(20).median() >= min_value) \
        & panel["close"].notna() & rank.notna() & (atr_pct > 0)
    month = close.index.to_period("M")
    return {"dates": close.index, "open": panel["open"].to_numpy(float),
            "close": close.to_numpy(float), "rs": rank.to_numpy(float),
            "ok": ok.to_numpy(bool), "names": close.columns,
            # a typical stock gets an equal share; twice the ATR gets half of it
            "weight": atr_pct.where(ok).median(axis=1).to_numpy()[:, None] / atr_pct.to_numpy(float) / rules.slots,
            "market_ok": (index_close > index_close.rolling(rules.index_days).mean()).to_numpy(),
            "month_end": np.append(month[1:] != month[:-1], False)}


def simulate(d: dict, cost: float, start: str, end: str, rules: RotationRules = RotationRules(),
             copy: dict | None = None, rng=None, capital: float = 1_000_000):
    """
    Return (daily account value, trades, schedule). With `copy` (the schedule of
    an earlier run) the same slots trade on the same days, but stocks are random.
    """
    o, c = d["open"], d["close"]
    first = max(d["dates"].searchsorted(start), 1)
    last = d["dates"].searchsorted(end, side="right")
    cash, held, curve, trades, schedule = capital, {}, [], [], {}

    def sell(slot, i, price):
        nonlocal cash
        p = held.pop(slot)
        cash += p["qty"] * price * (1 - cost)
        trades.append({"ticker": d["names"][p["j"]], "entry": d["dates"][p["i"]],
                       "exit": d["dates"][i], "days": i - p["i"],
                       "ret": price * (1 - cost) / (p["price"] * (1 + cost)) - 1,
                       "pnl": p["qty"] * (price * (1 - cost) - p["price"] * (1 + cost))})

    for i in range(first, last):
        s = i - 1                                   # decisions use yesterday's close
        if d["month_end"][s]:
            if copy is None:
                out = [k for k, p in held.items() if not d["rs"][s, p["j"]] >= rules.rs_keep]
            else:
                out = [k for k in copy.get(i, ([], []))[0] if k in held]
            for k in out:
                price = o[i, held[k]["j"]]
                sell(k, i, held[k]["last"] if np.isnan(price) else price)

            free = [k for k in range(rules.slots) if k not in held]
            mine = {p["j"] for p in held.values()}
            can_buy = [j for j in np.flatnonzero(d["ok"][s] & ~np.isnan(o[i])) if j not in mine]
            if copy is None:
                can_buy = [j for j in can_buy if d["rs"][s, j] >= rules.rs_keep] if d["market_ok"][s] else []
                can_buy.sort(key=lambda j: -d["rs"][s, j])
            else:
                free = [k for k in copy.get(i, ([], []))[1] if k in free]
                can_buy = list(rng.permutation(can_buy))
            equity = cash + sum(p["qty"] * p["last"] for p in held.values())
            bought = []
            for k, j in zip(free, can_buy):
                value = min(equity * min(d["weight"][s, j], rules.max_weight), cash / (1 + cost))
                qty = int(value / o[i, j])
                if qty < 1:
                    continue
                cash -= qty * o[i, j] * (1 + cost)
                held[k] = {"j": j, "i": i, "qty": qty, "price": o[i, j], "last": o[i, j]}
                bought.append(k)
            schedule[i] = (out, bought)
        for p in held.values():
            if not np.isnan(c[i, p["j"]]):
                p["last"] = c[i, p["j"]]
        curve.append(cash + sum(p["qty"] * p["last"] for p in held.values()))
    for k in list(held):
        sell(k, last - 1, held[k]["last"])
    curve[-1] = cash
    return pd.Series(curve, index=d["dates"][first:last]), pd.DataFrame(trades), schedule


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
