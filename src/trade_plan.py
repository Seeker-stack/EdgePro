"""
trade_plan.py
-------------
Monthly trade plan and paper account for the RS rotation (see rotation.py).

The nightly download calls update_all(). Each market has its own paper account in
data/paper/. Past trades are never recalculated, so the record stays honest even
when stock lists or adjusted prices change later. No real orders are placed.
"""

import json
import logging
import os
from datetime import datetime

import numpy as np
import pandas as pd
import pytz

import paths
from backtest import COST
from history import load_history, update_history
from rotation import Account, prepare
from universe import MIN_TRADED_VALUE

log = logging.getLogger(__name__)

CAPITAL = {"NSE": 1_000_000, "ASX": 100_000}        # paper money, local currency
CLOSED = {"NSE": ("Asia/Kolkata", 16), "ASX": ("Australia/Sydney", 17)}


def paper_file(market: str) -> str:
    return os.path.join(paths.DATA_DIR, "paper", f"{market}.json")


def load_state(market: str) -> dict | None:
    if not os.path.exists(paper_file(market)):
        return None
    with open(paper_file(market), encoding="utf-8") as f:
        return json.load(f)


def _save_state(market: str, state: dict) -> None:
    os.makedirs(os.path.dirname(paper_file(market)), exist_ok=True)
    tmp = paper_file(market) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, paper_file(market))


def finished_days(panel: dict, index_close: pd.Series, market: str, now: datetime):
    """Drop today's row while the market is still trading."""
    zone, hour = CLOSED[market]
    local = now.astimezone(pytz.timezone(zone))
    today = pd.Timestamp(local.date())
    last = today if local.hour >= hour else today - pd.Timedelta(days=1)
    return {k: v.loc[:last] for k, v in panel.items()}, index_close.loc[:last]


def _day(value) -> str:
    return pd.Timestamp(value).strftime("%Y-%m-%d")


def _open_account(state: dict, d: dict, market: str) -> Account:
    account = Account(state["cash"], COST[market])
    seen = d["dates"].searchsorted(state["last_date"], side="right") - 1
    for slot, p in state["held"].items():
        p = dict(p, j=d["names"].get_loc(p["ticker"]), entry=pd.Timestamp(p["entry"]))
        # Yahoo rescales old prices after splits and dividends; follow the new scale
        factor = d["close"][seen, p["j"]] / p["last"]
        if np.isfinite(factor) and abs(factor - 1) > 1e-4:
            p["qty"] /= factor
            for k in ("price", "last", "top"):
                p[k] *= factor
        account.held[int(slot)] = p
    return account


def _plan_rows(account: Account, d: dict) -> list[dict]:
    """What the rules would do if the latest close were the month-end."""
    s = len(d["dates"]) - 1
    sells, buys = account.plan(d, s)
    cash, equity, rows = account.cash, account.value(), []

    def row(action, j, qty, price, entry=None):
        rs, weight = d["rs"][s, j], d["atr"][s, j] / d["close"][s, j] * 100
        rows.append({"action": action, "ticker": str(d["names"][j]),
                     "rs": None if np.isnan(rs) else round(float(rs), 1),
                     "qty": round(float(qty), 2), "price": float(price), "value": float(qty * price),
                     "atr_pct": None if np.isnan(weight) else round(float(weight), 1),
                     "entry": entry})

    for slot, p in account.held.items():
        row("SELL" if slot in sells else "KEEP", p["j"], p["qty"], p["last"], p["price"])
        if slot in sells:
            cash += p["qty"] * p["last"] * (1 - account.cost)
    free = account.rules.slots - len(account.held) + len(sells)
    for j in buys[:free]:
        price = d["close"][s, j]
        qty = account.quantity(d, s, j, price, equity, cash)
        if qty > 0:
            cash -= qty * price * (1 + account.cost)
            row("BUY", j, qty, price)
    return sorted(rows, key=lambda r: (["SELL", "BUY", "KEEP"].index(r["action"]), -(r["rs"] or 0)))


def advance(state: dict | None, panel: dict, index_close: pd.Series, market: str) -> dict:
    """Trade every new day through the paper account and refresh the plan."""
    held = [p["ticker"] for p in state["held"].values()] if state else []
    names = panel["close"].columns.union(held, sort=False)      # keep delisted holdings
    panel = {k: v.reindex(columns=names) for k, v in panel.items()}
    d = prepare(panel, index_close, MIN_TRADED_VALUE[market])
    index = index_close.reindex(d["dates"]).ffill().to_numpy()
    today = _day(d["dates"][-1])
    if state is None:
        state = {"start": today, "capital": CAPITAL[market], "cash": CAPITAL[market], "held": {},
                 "trades": [], "last_date": today, "bench": CAPITAL[market],
                 "curve": [[today, CAPITAL[market], CAPITAL[market]]]}

    account, bench = _open_account(state, d, market), state["bench"]
    curve = list(state["curve"])
    for i in range(d["dates"].searchsorted(state["last_date"], side="right"), len(d["dates"])):
        account.day(d, i)
        bench *= index[i] / index[i - 1]
        curve.append([_day(d["dates"][i]), account.value(), bench])

    new = [{**t, "ticker": str(t["ticker"]), "entry": _day(t["entry"]), "exit": _day(t["exit"]),
            **{k: float(t[k]) for k in ("qty", "buy", "sell", "ret", "pnl")}} for t in account.trades]
    return {**state, "cash": float(account.cash), "bench": float(bench), "last_date": max(today, state["last_date"]),
            "held": {str(k): {"ticker": str(d["names"][p["j"]]), "entry": _day(p["entry"]),
                              **{x: float(p[x]) for x in ("qty", "price", "last", "top", "stop")}}
                     for k, p in account.held.items()},
            "trades": state["trades"] + new, "curve": curve,
            "market_ok": bool(d["market_ok"][-1]), "plan": _plan_rows(account, d)}


def is_action_day(last_date: str, today: pd.Timestamp) -> bool:
    """True when last_date was the last trading day of its month."""
    last = pd.Timestamp(last_date)
    month = last.to_period("M")
    return (last + pd.offsets.BDay(1)).to_period("M") != month or today.to_period("M") > month


def update_all(download: bool = True) -> None:
    for market in CAPITAL:
        try:
            state = load_state(market)
            if download:
                update_history(market, [p["ticker"] for p in state["held"].values()] if state else [])
            panel, index_close = finished_days(*load_history(market), market, datetime.now(pytz.utc))
            state = advance(state, panel, index_close, market)
            _save_state(market, state)
            log.info(f"  Trade plan {market}: {state['last_date']}, {len(state['held'])} held")
        except Exception as e:
            log.warning(f"Trade plan {market} not updated: {e}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    update_all()
