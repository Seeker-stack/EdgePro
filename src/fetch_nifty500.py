"""
fetch_nifty500.py
-----------------
Gets the current Nifty 500 members from NSE as Yahoo tickers (.NS).
Falls back to the last good copy in cache/ when NSE cannot be reached.
"""

import csv
import io
import logging
import os

import requests

import paths

log = logging.getLogger(__name__)

URLS = [
    "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
    "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
]
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
MIN_SYMBOLS = 450       # fewer than this means a broken or partial file


def _parse(text: str) -> list[str]:
    symbols = [(row.get("Symbol") or "").strip().upper()
               for row in csv.DictReader(io.StringIO(text))]
    # NSE adds temporary DUMMY symbols during demergers; Yahoo has no data for them
    tickers = [f"{s}.NS" for s in dict.fromkeys(symbols)
               if s and not s.startswith("DUMMY")]
    if len(tickers) < MIN_SYMBOLS:
        raise ValueError(f"only {len(tickers)} symbols found")
    return tickers


def fetch_nifty500() -> list[str]:
    """Return Nifty 500 tickers, or [] if there is no live or saved list."""
    for url in URLS:
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            resp.raise_for_status()
            tickers = _parse(resp.text)
        except (requests.RequestException, ValueError) as e:
            log.warning(f"Nifty 500 list failed from {url}: {e}")
            continue
        with open(paths.NIFTY500_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(tickers))
        return tickers

    if os.path.exists(paths.NIFTY500_FILE):
        with open(paths.NIFTY500_FILE, encoding="utf-8") as f:
            tickers = f.read().split()
        log.warning(f"Using the saved Nifty 500 list ({len(tickers)} tickers)")
        return tickers
    return []
