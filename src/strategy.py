"""
strategy.py
-----------
The trading rules: relative strength picks the stock, ATR controls the risk.
The backtest and the app must both use this file, so what is tested is what is traded.

Panels are DataFrames with one row per date and one column per ticker.
Every value on a row uses only prices up to that row's close.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class Rules:
    # Relative strength
    rs_buy: float = 80          # minimum RS rank (0-100) against the whole market
    rs_exit: float = 50         # sell when the rank falls below this
    rs_line_days: int = 55      # RS line (stock / index) must be near its high ...
    rs_line_gap: float = 0.02   # ... of this many days, within this distance
    # ATR
    atr_days: int = 14
    stop_atr: float = 2.5       # initial stop below entry
    trail_atr: float = 3.0      # trailing stop below the highest close
    max_ext_atr: float = 2.0    # skip if further than this above the 21-day EMA
    max_atr_pct: float = 0.06   # skip if ATR is a larger share of price
    # Trigger and filters
    breakout_days: int = 20     # close above the highest high of the prior N days
    volume_mult: float = 1.5    # on at least this multiple of average volume
    index_days: int = 200       # new buys only with the index above this average
    max_gap: float = 0.03       # skip if the next open is this far above the signal
    # Portfolio
    risk_pct: float = 0.005     # share of the account risked per trade
    max_days: int = 0           # sell after this many trading days (0 = no limit)
    max_positions: int = 8
    max_weight: float = 0.25    # largest position as a share of the account


RS_WEIGHTS = {252: 0.4, 126: 0.2, 63: 0.2, 21: 0.2}


def atr(high, low, close, days: int = 14):
    """Average True Range with Wilder smoothing. Accepts Series or panels."""
    prev = close.shift(1)
    tr = np.maximum(high - low, np.maximum((high - prev).abs(), (low - prev).abs()))
    return tr.ewm(alpha=1 / days, adjust=False, min_periods=days).mean()


def rs_rank(close: pd.DataFrame) -> pd.DataFrame:
    """0-100 rank of weighted 12/6/3/1-month strength among all stocks that day."""
    total = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    for days, weight in RS_WEIGHTS.items():
        total += weight * (close / close.shift(days) - 1).rank(axis=1, pct=True)
    return total.rank(axis=1, pct=True) * 100       # needs a full year of prices


def build_signals(panel: dict, index_close: pd.Series, min_value: float,
                  rules: Rules = Rules()) -> dict:
    """Return the ATR and RS panels, and the days on which each stock is a buy."""
    raw = panel["close"]
    close = raw.ffill(limit=5)
    high, low, volume = panel["high"], panel["low"], panel["volume"]
    index_close = index_close.reindex(close.index).ffill()

    a = atr(high, low, close, rules.atr_days)
    rank = rs_rank(close)
    ema = {n: close.ewm(span=n, adjust=False, min_periods=n).mean() for n in (21, 55, 150)}
    line = close.div(index_close, axis=0)

    entry = (
        (rank >= rules.rs_buy)
        & (line >= line.rolling(rules.rs_line_days).max() * (1 - rules.rs_line_gap))
        & (close > ema[21]) & (ema[21] > ema[55]) & (ema[55] > ema[150])
        & (close > high.shift(1).rolling(rules.breakout_days).max())
        & (volume >= rules.volume_mult * volume.shift(1).rolling(20).mean())
        & (close <= ema[21] + rules.max_ext_atr * a)
        & (a <= rules.max_atr_pct * close)
        & ((close * volume).rolling(20).median() >= min_value)
        & raw.notna()
    )
    market_ok = index_close > index_close.rolling(rules.index_days).mean()
    return {"atr": a, "rs": rank, "entry": entry.mul(market_ok, axis=0).astype(bool),
            "market_ok": market_ok}


def position_size(equity: float, price: float, atr_value: float,
                  rules: Rules = Rules()) -> int:
    """Shares to buy so that a stop-out loses about risk_pct of the account."""
    distance = rules.stop_atr * atr_value
    if not (distance > 0 and price > 0 and equity > 0):
        return 0
    return int(min(equity * rules.risk_pct / distance, equity * rules.max_weight / price))
