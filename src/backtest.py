"""
backtest.py
-----------
Replays strategy.py day by day on saved history (see history.py).

Signals come from the close; orders fill at the next open. A stop fills at the
stop price, or at the open if the price gapped below it. Costs apply both ways.

Usage:  uv run src\\backtest.py
"""

import numpy as np
import pandas as pd

from strategy import Rules, build_signals, position_size

COST = {"NSE": 0.0025, "ASX": 0.0020, "US": 0.0010}     # fees + slippage, per side
STALE_DAYS = 10         # close a position after this many days without a price


def run(panel: dict, sig: dict, cost: float, start: str, end: str,
        rules: Rules = Rules(), capital: float = 1_000_000) -> tuple[pd.Series, pd.DataFrame]:
    """Return (daily account value, trades)."""
    dates, names = panel["close"].index, panel["close"].columns
    o, l, c = (panel[k].to_numpy(float) for k in ("open", "low", "close"))
    a, rs = sig["atr"].to_numpy(float), sig["rs"].to_numpy(float)
    entry = sig["entry"].to_numpy(bool)
    first, last = dates.searchsorted(start), dates.searchsorted(end, side="right")

    cash, held, trades, curve = capital, {}, [], []

    def sell(j, price, i, reason):
        nonlocal cash
        p = held.pop(j)
        cash += p["qty"] * price * (1 - cost)
        pnl = p["qty"] * (price * (1 - cost) - p["price"] * (1 + cost))
        trades.append({"ticker": names[j], "entry": dates[p["i"]], "exit": dates[i],
                       "buy": p["price"], "sell": price, "qty": p["qty"], "pnl": pnl,
                       "r": pnl / p["risk"], "days": i - p["i"], "reason": reason})

    for i in range(max(first, 1), last):
        # 1. Exits decided at yesterday's close
        for j in list(held):
            p = held[j]
            if np.isnan(o[i, j]):
                p["missing"] += 1
                if p["missing"] >= STALE_DAYS:
                    sell(j, p["last"], i, "no data")
            elif rs[i - 1, j] < rules.rs_exit:
                sell(j, o[i, j], i, "weak RS")
            elif rules.max_days and i - p["i"] >= rules.max_days:
                sell(j, o[i, j], i, "time")

        # 2. Entries from yesterday's signals, strongest first
        equity = cash + sum(p["qty"] * p["last"] for p in held.values())
        picks = [j for j in np.flatnonzero(entry[i - 1]) if j not in held]
        for j in sorted(picks, key=lambda j: -rs[i - 1, j]):
            if len(held) >= rules.max_positions:
                break
            price = o[i, j]
            if np.isnan(price) or price > c[i - 1, j] * (1 + rules.max_gap):
                continue
            qty = min(position_size(equity, price, a[i - 1, j], rules),
                      int(cash / (price * (1 + cost))))
            if qty < 1:
                continue
            cash -= qty * price * (1 + cost)
            distance = rules.stop_atr * a[i - 1, j]
            held[j] = {"i": i, "qty": qty, "price": price, "stop": price - distance,
                       "risk": qty * distance, "top": price, "last": price, "missing": 0}

        # 3. Stops during the day, then trail them from the close
        for j in list(held):
            p = held[j]
            if np.isnan(c[i, j]):
                continue
            p["missing"] = 0
            if l[i, j] <= p["stop"]:
                fill = p["stop"] if p["i"] == i else min(o[i, j], p["stop"])
                sell(j, fill, i, "stop")
                continue
            p["last"], p["top"] = c[i, j], max(p["top"], c[i, j])
            if not np.isnan(a[i, j]):
                p["stop"] = max(p["stop"], p["top"] - rules.trail_atr * a[i, j])

        curve.append(cash + sum(p["qty"] * p["last"] for p in held.values()))

    for j in list(held):
        sell(j, held[j]["last"], last - 1, "end of test")
    if curve:
        curve[-1] = cash
    return pd.Series(curve, index=dates[max(first, 1):last]), pd.DataFrame(trades)


def curve_stats(curve: pd.Series) -> dict:
    years = (curve.index[-1] - curve.index[0]).days / 365.25
    daily = curve.pct_change().dropna()
    return {"CAGR%": ((curve.iloc[-1] / curve.iloc[0]) ** (1 / years) - 1) * 100,
            "MaxDD%": (curve / curve.cummax() - 1).min() * 100,
            "Sharpe": daily.mean() / daily.std() * 252 ** 0.5 if daily.std() else 0.0}


def trade_stats(t: pd.DataFrame) -> dict:
    if t.empty:
        return {"Trades": 0}
    won, lost = t.pnl[t.pnl > 0].sum(), -t.pnl[t.pnl <= 0].sum()
    return {"Trades": len(t), "Win%": (t.pnl > 0).mean() * 100, "AvgR": t.r.mean(),
            "PF": won / lost if lost else np.inf, "Days": t.days.mean()}


def equal_weight(panel: dict, min_value: float, start: str, end: str) -> pd.Series:
    """Holding every liquid stock in the same list: shows how much is stock-list bias."""
    close = panel["close"].ffill(limit=5)
    liquid = (close * panel["volume"]).rolling(20).median().shift(1) >= min_value
    r = close.pct_change(fill_method=None).where(liquid).loc[start:end]
    return (1 + r.mean(axis=1).fillna(0)).cumprod()


def main():
    from history import load_history
    from universe import MIN_TRADED_VALUE

    periods = [("2014-07-01", "2020-12-31"), ("2021-01-01", "2026-12-31")]
    rows = []
    for market in COST:
        panel, index_close = load_history(market)
        sig = build_signals(panel, index_close, MIN_TRADED_VALUE[market])
        for start, end in periods:
            curve, trades = run(panel, sig, COST[market], start, end)
            label = f"{start[:4]}-{end[:4]}"
            rows += [{"Market": market, "Period": label, "What": "Strategy",
                      **curve_stats(curve), **trade_stats(trades)},
                     {"Market": market, "Period": label, "What": "Index fund",
                      **curve_stats(index_close.loc[start:end].dropna())},
                     {"Market": market, "Period": label, "What": "All stocks equally",
                      **curve_stats(equal_weight(panel, MIN_TRADED_VALUE[market], start, end))}]
    print(pd.DataFrame(rows).round(2).to_string(index=False, na_rep=""))


if __name__ == "__main__":
    main()
