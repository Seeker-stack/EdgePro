@echo off
REM Run by the Windows scheduled task "Edge Pro Download".
title Edge Pro - Scheduled Download
cd /d C:\StockData
echo [%date% %time%] Starting Edge Pro download... keep this window open.
uv run src\nightly_download.py
exit /b %ERRORLEVEL%
