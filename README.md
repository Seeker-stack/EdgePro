# Edge Pro - Positional Trading System

Edge Pro is a Windows desktop app for finding, ranking and sizing multi-week positional trades on NSE (India), ASX (Australia) and US stocks.

It has two parts:

- **The download** picks stocks automatically, fetches their prices and saves them as CSV files.
- **The app** reads those files and shows rankings, screens, charts and a position sizer.

## Table of Contents

- [Quick Start](#quick-start)
- [Setup](#setup)
- [Daily Use](#daily-use)
- [How Stocks Are Selected](#how-stocks-are-selected)
- [Project Structure](#project-structure)
- [Folder Structure](#folder-structure)
- [App Tabs](#app-tabs)
- [How Scores Are Calculated](#how-scores-are-calculated)
- [Trade Plan (Paper Trading)](#trade-plan-paper-trading)
- [Configuration](#configuration)
- [Troubleshooting](#troubleshooting)
- [Known Limitations](#known-limitations)

---

## Quick Start

| When | What to do | What it does |
|------|------------|--------------|
| Once | Follow [Setup](#setup) | Installs packages and schedules the download |
| Tuesday to Saturday, 08:30 Sydney time | Nothing | The scheduled task downloads new data (about 25-30 minutes) |
| When you want to trade | Double-click `EdgePro.bat` | Opens the app |
| Any time | Double-click `FetchAndDownload.bat` | Runs the download by hand |

---

## Setup

**You need:** Windows 10 or 11, Python 3.14 or newer, and the [uv](https://docs.astral.sh/uv/) package manager.

1. **Get the code into `C:\StockData`.** The launchers expect this location.

   ```powershell
   git clone https://github.com/Seeker-stack/EdgePro.git C:\StockData
   ```

2. **Install uv**, if you don't have it. Then open a new terminal.

   ```powershell
   powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

3. **Install the packages.**

   ```powershell
   cd C:\StockData
   uv sync
   ```

4. **Run the first download.** This creates the data folders. Keep the window open until it says `Nightly download complete`.

   ```powershell
   uv run src\nightly_download.py
   ```

5. **Open the app.**

   ```powershell
   uv run src\edge_pro.py
   ```

6. **Schedule the download** (optional). Run this once in PowerShell:

   ```powershell
   $action   = New-ScheduledTaskAction -Execute 'C:\StockData\.venv\Scripts\pythonw.exe' -Argument 'src\nightly_download.py --scheduled' -WorkingDirectory 'C:\StockData'
   $trigger  = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Tuesday,Wednesday,Thursday,Friday,Saturday -At '08:30'
   $trigger.Repetition = (New-ScheduledTaskTrigger -Once -At '08:30' -RepetitionInterval (New-TimeSpan -Minutes 30) -RepetitionDuration (New-TimeSpan -Hours 4)).Repetition
   $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RunOnlyIfNetworkAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 2)
   Register-ScheduledTask -TaskName 'Edge Pro Download' -Action $action -Trigger $trigger -Settings $settings
   ```

   The task uses the PC's local time. 08:30 suits Sydney, because the NSE, ASX and US sessions have all closed by then. In another time zone, choose a time after the US close and before your market opens.

> **Don't run `reorganize.py`.** It was a one-time tool for moving an older version into this layout. On a current copy it would move the README and launchers out of the main folder.

---

## Daily Use

1. The scheduled task runs at 08:30 and usually finishes by about 09:00. It has no window; progress is in the newest file in `logs\`. You need to be signed in to Windows. If the PC was off, the task runs at the next opportunity.
2. Open `EdgePro.bat`. If the app is already open, click **Refresh** on the Dashboard.
3. Check the header. It shows the last download date, and how many stocks are hidden and why. It turns amber when any stock has outdated prices.

To pause, change or remove the schedule, open Windows **Task Scheduler** and find **Edge Pro Download**.

---

## How Stocks Are Selected

Selection is automatic. There is no list to maintain.

| Market | Starts from | Source |
|--------|-------------|--------|
| NSE | Current Nifty 500 members | NSE website |
| US | 500 largest companies | TradingView scanner |
| ASX | 300 largest companies | TradingView scanner |
| Any | Optional extras in `Tickers.txt` | You |

```
 NSE website      TradingView scanner      Tickers.txt (optional)
      |                    |                        |
      |          liquid and near highs only         |
      +--------------------+------------------------+
                           |
                 Yahoo Finance prices
                           |
         Within 10% of all-time high, OR within 5% of 52-week high?
                 |                          |
                yes                         no
                 |                          |
        save data/<market>/           delete any old CSV
                 |
        App hides: outdated prices, ETFs and funds, low trading value
                 |
        Rankings, screens and charts
```

**When something fails:**

- If NSE or TradingView is unavailable, the last saved list is used.
- If one stock's download fails, its last CSV is kept, but the app hides it once it is more than 7 days behind its market.
- If a run is interrupted, for example by closing the laptop lid, the scheduled task tries again every 30 minutes until 12:30. It resumes where it stopped if that was within the last 6 hours. Old files are only deleted at the end of a complete run.

**Extra tickers:** add one per line to `Tickers.txt`, using Yahoo symbols such as `RELIANCE.NS`, `BHP.AX` or `AAPL`. They must still pass the same filters.

---

## Project Structure

How the code fits together:

```
 DOWNLOAD                                    APP
 src/nightly_download.py                     src/edge_pro.py
   |- fetch_nifty500.py      NSE list          |- universe.py            hides unfit stocks
   |- fetch_tv_tickers.py    US and ASX lists  |- rs_rankings_module.py  RS Rankings tab
   |- tradingview_client.py  indicators        |- volume_module.py       volume scores
   |                                           |- tradingview_client.py  TV Screener tab
   |                                           |- theme.py               colours and header
   v                                           ^
 data/   screeners/   cache/   logs/  ---------+

 src/paths.py defines every file and folder location used by both.
```

| File in `src/` | Role |
|----------------|------|
| `edge_pro.py` | The app. **Start here to run it.** |
| `nightly_download.py` | The download. **Start here to update data.** |
| `fetch_nifty500.py` | Gets the current Nifty 500 members from NSE |
| `fetch_tv_tickers.py` | Picks large, liquid US and ASX stocks near their highs |
| `tradingview_client.py` | Calculates RSI, MACD, Bollinger Bands, ATR and averages from Yahoo prices |
| `universe.py` | Decides which stocks are fit to rank and screen |
| `rs_rankings_module.py` | Relative strength scores, momentum and sector rankings |
| `volume_module.py` | Volume Conviction Score, breakouts, OBV and money flow |
| `trade_plan.py`, `trade_plan_tab.py` | Monthly plan and paper account, and the tab that shows them |
| `rotation.py` | The monthly RS rules and their backtest |
| `history.py` | Prices since 2013 for every stock scanned |
| `strategy.py`, `backtest.py` | RS and ATR calculations, plus the earlier breakout rules, which did not beat random picks |
| `theme.py` | Colours, fonts and the header with market clocks |
| `paths.py` | Every file and folder location |
| `fetch_ath_tickers.py` | Old ticker scraper, no longer used |
| `main.py` | Unused placeholder |

**Download steps:**

1. Build the ticker list from NSE, TradingView and `Tickers.txt`.
2. Download each stock's full price history, apply the filter, add indicators and save the last 400 days.
3. Download 15 benchmarks: major indices, the US dollar, Bitcoin and commodities.
4. Save extra indicators for up to 20 NSE, 10 ASX and 10 US stocks.
5. Delete CSVs for stocks that no longer qualify, then write a summary.

---

## Folder Structure

```
C:\StockData\
|
|-- EdgePro.bat               Opens the app
|-- FetchAndDownload.bat      Runs the download by hand
|-- Tickers.txt               Optional extra tickers
|-- README.md                 This file
|-- pyproject.toml            Package list
|-- uv.lock                   Exact package versions
|-- reorganize.py             Old one-time migration tool (don't run)
|
|-- src\                      All Python code (see Project Structure)
|
|-- tests\                    Automated tests
|
|-- launchers\
|   `-- ...                   Other copies of the launchers
|
|-- docs\                     Older setup notes; this README replaces them
|
|   Created on your PC and not stored in Git:
|
|-- data\
|   |-- nse\                  One CSV per stock, e.g. MCX.NS.csv
|   |-- asx\                  e.g. ANZ.AX.csv
|   |-- us\                   e.g. AAPL.csv
|   |-- benchmarks\           e.g. NSEI.csv, GSPC.csv, AXJO.csv
|   |-- history\              Long price history for the trade plan and backtests
|   `-- paper\                Paper trading accounts
|
|-- screeners\                TradingView_NSE.csv, _ASX.csv and _US.csv
|
|-- cache\
|   |-- last_run_summary.txt  Result of the last download
|   |-- nifty500_tickers.txt  Last Nifty 500 list
|   |-- tv_asx_tickers.txt    Last ASX selection
|   |-- tv_us_tickers.txt     Last US selection
|   |-- quote_types.json      Security types, used to hide ETFs and funds
|   |-- run_progress.txt      Only while a download is unfinished
|   `-- sector_cache.json     Sector for each stock
|
|-- logs\                     nightly_YYYYMMDD.log, one per day
|-- exports\                  CSV files you export from the app
`-- archive\                  Old files kept for reference
```

---

## App Tabs

| Tab | What it shows |
|-----|---------------|
| Dashboard | Watchlist, 120-day price chart with EMA 21/55/150, and a 55-day line against the benchmark |
| Screener | Stocks matching a template: Minervini Stage 2, VCP Setup, CAN SLIM, Near ATH + Momentum, or All |
| RS Analyser | One stock against its benchmark, a market comparison matrix, and commodities |
| Risk Sizer | Share quantity from capital, risk %, entry, stop and target. Also shows data health and hidden stocks |
| Nightly | Summary of the last download, and a button to run it now |
| TV Screener | Indicators on demand for symbols you type in. Uses Yahoo data |
| RS Rankings | Relative strength over 1, 3, 6 and 12 months, momentum, money flow and sector rankings |
| Price-Vol | Volume Conviction Score with price, OBV and money flow charts |
| Trade Plan | Monthly buy, sell and keep list for NSE and ASX, with a paper trading account |

The app works from saved files. It only goes online for the TV Screener tab and to look up missing sectors in the background.

---

## How Scores Are Calculated

**RS Rankings.** Each stock's return is ranked from 0 to 100 against the other stocks shown for its market.

- Composite = 40% of the 12-month rank + 20% each of the 6, 3 and 1-month ranks. A newer stock without enough history uses only the periods it has.
- Momentum = composite now minus composite 21 trading days ago.

**Volume Conviction Score (0-100).**

| Component | Maximum points |
|-----------|----------------|
| Volume well above its 20-day average | 30 |
| On-balance volume (OBV) at or near its 52-week high | 25 |
| More accumulation days than distribution days | 20 |
| Volume drying up near the 21-day EMA | 15 |
| Rising 20-day money flow | 10 |

**Benchmarks.** NSE stocks are compared with the Nifty 50 (major banks with Bank Nifty), ASX stocks with the ASX 200, and US stocks with the S&P 500.

---

## Trade Plan (Paper Trading)

The Trade Plan tab follows one strategy with paper money. It never places real orders.

1. At the last close of each month, rank every liquid stock in the Nifty 500 or ASX 300 by RS.
2. Sell holdings whose rank has fallen below 60.
3. Fill up to 15 slots with the highest-ranked stocks, but only while the index is above its 200-day average.
4. Size each position by ATR: a stock that moves twice as much gets half the money, up to 10% of the account.
5. Trade at the next open.

Between month-ends the tab shows a preview. Paper accounts are in `data\paper\`; back up this folder to keep your record.

Backtests: `uv run src\rotation.py` compares the strategy with random picks, an index fund and holding every stock. Run `uv run src\history.py` first. The results look better than real life, because the history contains only companies that are still large today. Falls of 30-40% are normal for this strategy, and it has no stop-loss.

Tests: `uv run python -m unittest discover tests`

---

## Configuration

Settings are at the top of each file.

| File | Setting | Default | Meaning |
|------|---------|---------|---------|
| `nightly_download.py` | `ATH_PCT` | `0.10` | Maximum distance below the all-time high |
| | `HIGH_52W_PCT` | `0.05` | Maximum distance below the 52-week high |
| | `KEEP_ROWS` | `400` | Days saved per stock. Scores need at least 274 |
| | `SKIP_IF_FRESH` | `6` | Reuse files saved within this many hours |
| | `DELAY_SECONDS` | `1.4` | Pause between stocks, to avoid being blocked by Yahoo |
| | `BENCHMARKS` | 15 items | Benchmarks to download |
| `fetch_tv_tickers.py` | `SCAN_LIMIT` | US 500, ASX 300 | Largest companies to scan |
| | `ATH_PCT`, `HIGH_52W_PCT` | as above | Keep the same as `nightly_download.py` |
| `universe.py` | `MIN_TRADED_VALUE` | NSE ₹1 crore, ASX A$500k, US $1M | Minimum value traded per day |
| | `MAX_LAG_DAYS` | `7` | Hide stocks this many days behind their market |
| `rs_rankings_module.py` | `PERIODS`, `WEIGHTS` | see above | Periods and weights in the composite score |

---

## Troubleshooting

| Problem | What to do |
|---------|------------|
| The app shows no stocks | Run `FetchAndDownload.bat` and wait for `Nightly download complete` |
| Prices look old | Check the date in the header, then the newest file in `logs\` |
| The download stopped partway | Closing the lid or shutting down stops it. The task retries every 30 minutes until 12:30, or run it again yourself |
| A stock is missing | It may not be near its high. Otherwise look under Risk Sizer > Data health for hidden stocks |
| `possibly delisted` in the log | Yahoo has no data for that symbol. The rest of the run is not affected |
| The scheduled task didn't run | Check that the PC was on and you were signed in, then look at **Edge Pro Download** in Task Scheduler |
| `uv` is not recognised | Open a new terminal, or install uv again (Setup, step 2) |

---

## Known Limitations

- **RS scores compare only stocks that passed the filter.** A score of 90 means strong among stocks already near their highs, not among the whole market.
- **The Dashboard and Screener RS score can be extreme** when the benchmark has barely moved. RS Rankings uses a more reliable method.
- **Est R:R in the Screener is always 2:1**, because the target and stop come from the same volatility figure.
- **Risk Sizer shows ₹ for every market.** Enter capital and prices in the same currency.
- **Yahoo Finance and the TradingView scanner are unofficial data sources.** They can change or stop working without notice.
- **Only the Trade Plan strategy has been backtested, and only on today's large companies.** Treat signals as ideas to research, not as financial advice.

---

## License

Private use only.
