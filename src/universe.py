"""
universe.py
-----------
Decides which loaded stocks are fit to rank and screen.
Excluded stocks keep their CSVs on disk; they are only hidden in the app.
"""

import json

import pandas as pd

import paths

MAX_LAG_DAYS = 7            # calendar days behind the newest bar in the same market
VALUE_WINDOW = 20           # sessions used for the median daily traded value
MIN_TRADED_VALUE = {        # median Close x Volume per day, in local currency
    "NSE": 10_000_000,      # INR 1 crore
    "ASX": 500_000,         # AUD
    "US":  1_000_000,       # USD
}

FUND_TYPES = {"ETF", "MUTUALFUND"}      # Yahoo quoteType values


def load_quote_types() -> dict:
    """Return {ticker: Yahoo quoteType}, as cached by the nightly download."""
    try:
        with open(paths.QUOTE_TYPES, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def traded_value(df: pd.DataFrame) -> float:
    """Median daily Close x Volume over the last VALUE_WINDOW sessions."""
    return float((df["CLOSE"] * df["VOLUME"]).tail(VALUE_WINDOW).median())


def split_universe(stocks: dict, quote_types: dict) -> tuple[dict, list[str], list[str], list[str]]:
    """Return (active stocks, outdated, funds, thinly traded)."""
    newest = {}
    for ticker, df in stocks.items():
        mkt, last = paths.ticker_market(ticker), df["Date"].iloc[-1]
        newest[mkt] = max(newest.get(mkt, last), last)

    active, outdated, funds, thin = {}, [], [], []
    for ticker, df in stocks.items():
        mkt = paths.ticker_market(ticker)
        if (newest[mkt] - df["Date"].iloc[-1]).days > MAX_LAG_DAYS:
            outdated.append(ticker)
        elif quote_types.get(ticker) in FUND_TYPES:
            funds.append(ticker)
        elif not traded_value(df) >= MIN_TRADED_VALUE[mkt]:     # also catches NaN
            thin.append(ticker)
        else:
            active[ticker] = df
    return active, sorted(outdated), sorted(funds), sorted(thin)
