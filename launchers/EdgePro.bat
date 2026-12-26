@echo off
:: EdgePro.bat
:: Launch Edge Pro morning session

title Edge Pro — Positional Trading System
cd /d C:\StockData

uv run src\edge_pro.py
