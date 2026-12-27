"""
history.py
----------
Saves long price history for every stock scanned, not just those near highs, so
RS can be ranked against the whole market and the rules can be backtested.

Usage:  uv run src\\history.py
"""

import logging
import os
import time

import numpy as np
import pandas as pd
import yfinance as yf

import paths
from fetch_nifty500 import fetch_nifty500
from fetch_tv_tickers import _add_suffix, _dedup, _fetch_scanner

log = logging.getLogger(__name__)

START = "2013-01-01"
BATCH = 40
INDEX_FUND = {"NSE": "NIFTYBEES.NS", "ASX": "STW.AX", "US": "SPY"}  # include dividends
FIELDS = ["open", "high", "low", "close", "volume"]


def history_file(market: str) -> str:
    return os.path.join(paths.DATA_DIR, "history", f"{market}.pkl")


def market_tickers(market: str) -> list[str]:
    if market == "NSE":
        return fetch_nifty500()
    region = {"ASX": "australia", "US": "america"}[market]
    return _add_suffix(_dedup([r["symbol"] for r in _fetch_scanner(region)]), region)


def _download(tickers: list[str]) -> dict:
    raw = yf.download(tickers, start=START, interval="1d", auto_adjust=True,
                      progress=False, threads=4, group_by="column")
    return {f: raw[f.capitalize()].dropna(axis=1, how="all") for f in FIELDS}


def update_history(market: str, extra: list[str] = ()) -> int:
    """Download and save one market plus `extra` tickers. Returns stocks saved."""
    tickers = market_tickers(market)
    if not tickers:
        raise RuntimeError(f"No ticker list for {market}")
    tickers = list(dict.fromkeys([*tickers, *extra]))
    fund = INDEX_FUND[market]
    parts = []
    for n in range(0, len(tickers), BATCH):
        parts.append(_download(tickers[n:n + BATCH]))
        log.info(f"  {market}: {min(n + BATCH, len(tickers))}/{len(tickers)}")
        time.sleep(1)
    index_close = _download([fund])["close"][fund].dropna()
    # the index fund's trading days are the market calendar
    panel = {f: pd.concat([p[f] for p in parts], axis=1).reindex(index_close.index)
             for f in FIELDS}
    names = panel["close"].columns
    if len(names) < 0.8 * len(tickers):
        raise RuntimeError(f"{market}: only {len(names)} of {len(tickers)} stocks downloaded")
    panel = {f: panel[f].reindex(columns=names) for f in FIELDS}
    os.makedirs(os.path.dirname(history_file(market)), exist_ok=True)
    tmp = history_file(market) + ".tmp"
    pd.to_pickle({"panel": panel, "index": index_close}, tmp)
    os.replace(tmp, history_file(market))
    return len(names)


def _drop_spikes(close: pd.DataFrame, factor: float) -> pd.DataFrame:
    """Blank isolated prices that are `factor` times away from their neighbours."""
    ratio = close / close.rolling(7, center=True, min_periods=3).median()
    return close.where((close > 0) & (ratio < factor) & (ratio > 1 / factor))


def clean(panel: dict, index_close: pd.Series) -> tuple[dict, pd.Series]:
    """Remove Yahoo data errors that would create fake trades."""
    close = _drop_spikes(panel["close"], 5)
    # A one-day fall of over 60% is nearly always a missed split or demerger.
    # Earlier prices are on a different scale, so start the stock's history there.
    broken = close.ffill(limit=5).pct_change(fill_method=None) < -0.6
    close = close.where(~broken[::-1].cummax()[::-1].shift(-1, fill_value=False))

    ok = close.notna()
    for f in ("open", "high", "low"):
        ok &= panel[f] > 0
    out = {f: panel[f].where(ok) for f in FIELDS}
    top = np.maximum(out["open"], out["close"])
    bottom = np.minimum(out["open"], out["close"])
    out["high"], out["low"] = np.maximum(out["high"], top), np.minimum(out["low"], bottom)

    index_close = _drop_spikes(index_close.to_frame(), 2).iloc[:, 0].ffill()
    return out, index_close


def load_history(market: str) -> tuple[dict, pd.Series]:
    data = pd.read_pickle(history_file(market))
    return clean(data["panel"], data["index"])


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    paths.ensure_dirs()
    for m in INDEX_FUND:
        log.info(f"{m}: {update_history(m)} stocks saved")
