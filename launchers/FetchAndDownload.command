#!/bin/bash
cd ~/StockData

echo "============================================"
echo " Selecting tickers and downloading OHLCV data"
echo "============================================"
uv run src/nightly_download.py

echo ""
echo "============================================"
echo " All done."
echo "============================================"
