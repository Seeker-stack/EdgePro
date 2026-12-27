"""Trade Plan tab: this month's buys, sells and holdings for the paper account."""

import tkinter as tk
from datetime import date
from tkinter import filedialog, messagebox, ttk

import pandas as pd

import paths
import theme
from trade_plan import CAPITAL, is_action_day, load_state

MONEY = {"NSE": "₹", "ASX": "A$"}
PLAN_COLS = [("action", "Action", 70), ("ticker", "Ticker", 120), ("rs", "RS rank", 70),
             ("qty", "Quantity", 80), ("price", "Last price", 90), ("value", "Value", 110),
             ("atr_pct", "ATR %", 65), ("entry", "Bought at", 90), ("gain", "Gain", 75)]
TRADE_COLS = [("ticker", "Ticker", 120), ("entry", "Bought", 90), ("exit", "Sold", 90),
              ("qty", "Quantity", 80), ("buy", "Buy price", 90), ("sell", "Sell price", 90),
              ("ret", "Gain", 75), ("pnl", "Profit", 110)]


class TradePlanTab:
    def build(self, notebook):
        bg = theme.P["body_bg"]
        f = tk.Frame(notebook, bg=bg)
        notebook.add(f, text="  Trade Plan  ")

        top = tk.Frame(f, bg="#ffffff")
        top.pack(fill="x")
        tk.Label(top, text="Monthly RS plan — PAPER TRADING", font=("Segoe UI", 10, "bold"),
                 bg="#ffffff", fg="#2C2C2A").pack(side="left", padx=12, pady=8)
        self.market = tk.StringVar(value="NSE")
        box = ttk.Combobox(top, textvariable=self.market, values=list(CAPITAL), state="readonly", width=8)
        box.pack(side="left", padx=4)
        box.bind("<<ComboboxSelected>>", lambda _: self.refresh())
        tk.Button(top, text="Export CSV", font=("Segoe UI", 9), relief="flat", bg=bg,
                  command=self._export).pack(side="right", padx=12)

        self.status = tk.Label(f, font=("Segoe UI", 10, "bold"), bg=bg, anchor="w", justify="left")
        self.status.pack(fill="x", padx=12, pady=(8, 0))
        self.account = tk.Label(f, font=("Segoe UI", 9), bg=bg, fg="#5F5E5A", anchor="w", justify="left")
        self.account.pack(fill="x", padx=12, pady=(2, 6))
        self.plan = self._table(f, PLAN_COLS, 16, expand=True)
        for tag, colour in (("SELL", "#FFCDD2"), ("BUY", "#C8E6C9")):
            self.plan.tag_configure(tag, background=colour)
        tk.Label(f, text="Closed paper trades", font=("Segoe UI", 9, "bold"), bg=bg,
                 anchor="w").pack(fill="x", padx=12, pady=(6, 0))
        self.trades = self._table(f, TRADE_COLS, 6, expand=False)

    def _table(self, parent, cols, height, expand):
        frame = tk.Frame(parent)
        frame.pack(fill="both", expand=expand, padx=12, pady=4)
        tree = ttk.Treeview(frame, columns=[c[0] for c in cols], show="headings", height=height)
        for key, text, width in cols:
            tree.heading(key, text=text)
            tree.column(key, width=width, anchor="center")
        bar = ttk.Scrollbar(frame, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(fill="both", expand=True)
        return tree

    def refresh(self):
        for tree in (self.plan, self.trades):
            tree.delete(*tree.get_children())
        market = self.market.get()
        try:
            state = load_state(market)
        except (OSError, ValueError) as e:
            self.status.config(text=f"Could not read the plan: {e}", fg="#B91C1C")
            return
        if state is None:
            self.status.config(text="No plan yet. It is created by the next download.", fg="#B45309")
            self.account.config(text="")
            return

        if is_action_day(state["last_date"], pd.Timestamp(date.today())):
            text, colour = "MONTH-END PLAN: trade these at the next market open.", "#15803D"
        else:
            text, colour = "PREVIEW ONLY: the real plan is set at the last close of the month.", "#B45309"
        if not state["market_ok"]:
            text += "\nIndex is below its 200-day average: no new buys."
        self.status.config(text=f"{text}   Prices: {state['last_date']}", fg=colour)

        values = pd.DataFrame(state["curve"], columns=["date", "account", "index"])
        now, capital, cur = values["account"].iloc[-1], state["capital"], MONEY[market]
        fall = (values["account"] / values["account"].cummax() - 1).min() * 100
        self.account.config(text=(
            f"Paper account since {state['start']}:  {cur}{now:,.0f}  ({(now / capital - 1) * 100:+.1f}%)"
            f"   |   Index fund: {(state['bench'] / capital - 1) * 100:+.1f}%"
            f"   |   Worst fall: {fall:.1f}%   |   Cash: {cur}{state['cash']:,.0f}"
            f"   |   Holdings: {len(state['held'])}"))

        blank = lambda v, fmt: "—" if v is None else format(v, fmt)
        for r in state["plan"]:
            gain = f"{(r['price'] / r['entry'] - 1) * 100:+.1f}%" if r["entry"] else "—"
            self.plan.insert("", "end", tags=(r["action"],), values=(
                r["action"], r["ticker"], blank(r["rs"], ".0f"), f"{r['qty']:,.0f}", f"{r['price']:,.2f}",
                f"{cur}{r['value']:,.0f}", blank(r["atr_pct"], ".1f"), blank(r["entry"], ",.2f"), gain))
        for t in reversed(state["trades"]):
            self.trades.insert("", "end", values=(
                t["ticker"], t["entry"], t["exit"], f"{t['qty']:,.0f}", f"{t['buy']:,.2f}",
                f"{t['sell']:,.2f}", f"{t['ret'] * 100:+.1f}%", f"{cur}{t['pnl']:,.0f}"))

    def _export(self):
        rows = [self.plan.item(i)["values"] for i in self.plan.get_children()]
        path = rows and filedialog.asksaveasfilename(
            defaultextension=".csv", initialdir=paths.EXPORT_DIR, filetypes=[("CSV", "*.csv")],
            initialfile=f"TradePlan_{self.market.get()}_{date.today()}.csv")
        if path:
            pd.DataFrame(rows, columns=[c[1] for c in PLAN_COLS]).to_csv(path, index=False, encoding="utf-8-sig")
            messagebox.showinfo("Exported", f"Saved:\n{path}")
